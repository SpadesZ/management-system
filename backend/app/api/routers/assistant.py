# File Path: backend/app/api/routers/assistant.py
# Timestamp: 2026-12-22T12:00:00+08:00
# Version: v0.3

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import asc, desc, func, select

from app.api.deps import CurrentUserDep, DBSessionDep, get_pagination_query
from app.core.audit import write_audit_log
from app.models.entities import AssistantConversation, AssistantMessage, User
from app.schemas.assistant import (
    AssistantChatRequest,
    AssistantChatResponse,
    AssistantConversationRead,
    AssistantMessageRead,
)
from app.schemas.common import PaginationMeta, PaginationQuery
from app.core.security import security_manager
from app.services.scope_filter import APPROVAL_OUT_OF_SCOPE_DETAIL, ApprovalOutOfScope
from app.services.assistant import (
    AssistantConfigError,
    AssistantInputError,
    AssistantProviderError,
    append_assistant_message,
    assert_approval_context_in_scope,
    build_blocked_answer,
    build_context_bundle,
    build_suggested_actions,
    detect_risk_level,
    get_or_create_assistant_conversation,
    generate_assistant_answer,
    hash_message,
    normalize_session_id,
    route_tasks,
)

router = APIRouter(prefix="/assistant", tags=["assistant"])


@router.post("/chat", response_model=AssistantChatResponse)
async def assistant_chat(payload: AssistantChatRequest, db: DBSessionDep, current_user: CurrentUserDep) -> AssistantChatResponse:
    trace_id = security_manager.generate_trace_id()
    session_id = normalize_session_id(payload.session_id, trace_id)

    # Approval scope first (MS-BE-011; MS-D128): missing, another tenant's and out-of-scope request ids all get
    # the same answer as /approval-requests, before a conversation, message or audit row is written.
    try:
        assert_approval_context_in_scope(db, current_user, payload.context_type, payload.context_id)
    except ApprovalOutOfScope as exc:
        if exc.admin:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Request not found") from None
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=APPROVAL_OUT_OF_SCOPE_DETAIL) from None

    conversation = get_or_create_assistant_conversation(
        db,
        current_user,
        session_id=session_id,
        context_type=payload.context_type,
        context_id=payload.context_id,
    )

    risk_level, blocked_reason = detect_risk_level(payload.message)
    task_ids = route_tasks(payload.message, payload.context_type)
    primary_task_id = task_ids[0]

    append_assistant_message(
        db,
        conversation=conversation,
        role="USER",
        content=payload.message,
        message_hash_value=hash_message(payload.message),
        task_ids=task_ids,
        sources=[],
        risk_level=risk_level,
        trace_id=trace_id,
        metadata_json={
            "context_type": payload.context_type,
            "context_id": payload.context_id,
        },
    )

    context_bundle = {}
    sources = []
    llm_error: str | None = None

    if risk_level == "BLOCKED":
        answer = build_blocked_answer(blocked_reason)
    else:
        try:
            context_bundle, sources = build_context_bundle(
                db,
                current_user,
                payload.context_type,
                payload.context_id,
            )
        except AssistantInputError as exc:
            llm_error = str(exc)
            risk_level = "MEDIUM"

        if llm_error is not None:
            answer = f"目前無法取得完整上下文：{llm_error}"
        else:
            try:
                answer = await generate_assistant_answer(
                    db,
                    primary_task_id,
                    task_ids,
                    payload.message,
                    context_bundle,
                )
            except AssistantConfigError as exc:
                llm_error = str(exc)
                risk_level = "MEDIUM"
                answer = f"目前無法完成此任務：{llm_error}"
            except AssistantProviderError as exc:
                llm_error = str(exc)
                risk_level = "HIGH"
                answer = f"模型服務暫時無法回應：{llm_error}"

    suggested_actions = build_suggested_actions(task_ids, risk_level, llm_error)

    response = AssistantChatResponse(
        answer=answer,
        primary_task_id=primary_task_id,
        task_ids=task_ids,
        sources=sources,
        risk_level=risk_level,  # type: ignore[arg-type]
        suggested_actions=suggested_actions,
        trace_id=trace_id,
        conversation_id=conversation.id,
    )

    append_assistant_message(
        db,
        conversation=conversation,
        role="ASSISTANT",
        content=response.answer,
        message_hash_value=hash_message(response.answer),
        task_ids=response.task_ids,
        sources=response.sources,
        risk_level=response.risk_level,
        trace_id=trace_id,
        metadata_json={
            "primary_task_id": response.primary_task_id,
            "llm_error": llm_error or "",
        },
    )

    write_audit_log(
        db,
        actor_user_id=current_user.id,
        action="ASSISTANT_CHAT",
        resource_type="assistant_chat",
        resource_id=trace_id,
        source="API",
        ip_address=None,
        before_json=None,
        after_json={
            "primary_task_id": response.primary_task_id,
            "task_ids": response.task_ids,
            "risk_level": response.risk_level,
        },
        metadata_json={
            "session_id": session_id,
            "conversation_id": conversation.id,
            "trace_id": trace_id,
            "context_type": payload.context_type,
            "context_id": payload.context_id,
            "primary_task_id": response.primary_task_id,
            "task_ids": response.task_ids,
            "sources": [item.model_dump(mode="json") for item in response.sources],
            "risk_level": response.risk_level,
            "suggested_actions": [item.model_dump(mode="json") for item in response.suggested_actions],
            "message_hash": hash_message(payload.message),
            # The answer itself stays in the owner's conversation only; the audit row keeps its length, because an
            # answer can quote approval content (reason) that audit readers are not scoped to (MS-D133). No hash
            # either: a templated answer around a short reason could be guessed back from it.
            "answer_chars": len(response.answer),
            "llm_error": llm_error or "",
        },
    )
    db.commit()
    return response


# Ask FinOps conversations are personal (SAI-MS v1.2.0-rc.3 EP-R1: scope "本人"; acceptance item 10 of plan
# section 25.9 M1). Every role, ADMIN included, lists and reads only its own conversations: a conversation can hold
# approval content asked by someone in that request's approval scope (MS-D128), which another user's role does not
# give them (audit Y N-1, MS-D131). A missing conversation, another user's and another tenant's (RLS) get the same
# 404, so the id gives no oracle (audit Y N-6, MS-D132).
CONVERSATION_NOT_FOUND = "Conversation not found"


def _own_conversations(current_user: User):
    return select(AssistantConversation).where(AssistantConversation.user_id == current_user.id)


@router.get("/conversations", response_model=dict)
def list_assistant_conversations(
    db: DBSessionDep,
    current_user: CurrentUserDep,
    pagination: PaginationQuery = Depends(get_pagination_query),
) -> dict:
    stmt = _own_conversations(current_user)

    if pagination.start_at is not None:
        stmt = stmt.where(AssistantConversation.last_message_at >= pagination.start_at)
    if pagination.end_at is not None:
        stmt = stmt.where(AssistantConversation.last_message_at <= pagination.end_at)

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0

    if pagination.sort_by == "last_message_at":
        order_column = AssistantConversation.last_message_at
    else:
        order_column = AssistantConversation.id

    ordering = asc(order_column) if pagination.sort_order == "asc" else desc(order_column)

    rows = db.scalars(
        stmt.order_by(ordering)
        .offset((pagination.page - 1) * pagination.page_size)
        .limit(pagination.page_size)
    ).all()

    return {
        "items": [AssistantConversationRead.model_validate(row).model_dump(mode="json") for row in rows],
        "meta": PaginationMeta(page=pagination.page, page_size=pagination.page_size, total=int(total)).model_dump(),
    }


@router.get("/conversations/{conversation_id}/messages", response_model=dict)
def list_assistant_messages(
    conversation_id: int,
    db: DBSessionDep,
    current_user: CurrentUserDep,
    pagination: PaginationQuery = Depends(get_pagination_query),
) -> dict:
    conversation = db.scalar(_own_conversations(current_user).where(AssistantConversation.id == conversation_id))
    if conversation is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=CONVERSATION_NOT_FOUND)

    stmt = select(AssistantMessage).where(AssistantMessage.conversation_id == conversation.id)
    if pagination.start_at is not None:
        stmt = stmt.where(AssistantMessage.created_at >= pagination.start_at)
    if pagination.end_at is not None:
        stmt = stmt.where(AssistantMessage.created_at <= pagination.end_at)

    total = db.scalar(select(func.count()).select_from(stmt.subquery())) or 0

    if pagination.sort_by == "created_at":
        order_column = AssistantMessage.created_at
    else:
        order_column = AssistantMessage.id

    ordering = asc(order_column) if pagination.sort_order == "asc" else desc(order_column)

    rows = db.scalars(
        stmt.order_by(ordering)
        .offset((pagination.page - 1) * pagination.page_size)
        .limit(pagination.page_size)
    ).all()

    return {
        "items": [AssistantMessageRead.model_validate(row).model_dump(mode="json") for row in rows],
        "meta": PaginationMeta(page=pagination.page, page_size=pagination.page_size, total=int(total)).model_dump(),
    }
