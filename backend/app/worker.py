# File Path: backend/app/worker.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.7
#
# M1 S4 (SAI-MS v1.2.0-rc.3 P6.10, ms_worker): the worker connects as ms_worker (WORKER_DATABASE_URL) and finds the
# tenants with work through worker_active_tenants() (tenant ids only; it cannot read table tenants). Each tenant is
# processed in its own transactions under SET LOCAL app.tenant_id = that tenant (tenant_context), so row-level
# security shows it only that tenant's jobs and data. A job is run only when its own tenant_id is the transaction's
# tenant; any other job (no tenant, or another tenant's) is not run and is dead-lettered: status FAILED with a
# DEAD_LETTER message and an audit row.

# Validate settings first (see app/main.py): a refused production start prints only the explanation.
from app.core.config import load_settings_or_exit

load_settings_or_exit(process="worker")  # a runtime process (MS-D131): never the migrator's credentials

import logging  # noqa: E402
import uuid  # noqa: E402
from datetime import UTC, datetime, timedelta  # noqa: E402

from sqlalchemy import select, text  # noqa: E402

from app.core.audit import write_audit_log  # noqa: E402
from app.db.runtime_roles import start_runtime  # noqa: E402
from app.db.seed import AccountSafetyError  # noqa: E402
from app.db.session import WorkerSessionLocal, worker_engine  # noqa: E402
from app.db.tenancy import tenant_context  # noqa: E402
from app.models.entities import AggregationJob, ExportJob  # noqa: E402
from app.models.enums import JobStatus  # noqa: E402
from app.services.assistant import cleanup_expired_assistant_messages  # noqa: E402
from app.services.export_service import process_export_job  # noqa: E402
from app.services.resource_limits import rebuild_resource_limit_states  # noqa: E402
from app.services.summary import rebuild_daily_summary  # noqa: E402

logger = logging.getLogger(__name__)

DEAD_LETTER_PREFIX = "DEAD_LETTER"

# Per tenant: when the periodic rebuilds last ran.
_last_limit_rebuild_at: dict[uuid.UUID, datetime] = {}
_last_assistant_retention_cleanup_at: dict[uuid.UUID, datetime] = {}


def active_tenants() -> list[uuid.UUID]:
    """Tenant ids with work, from the SECURITY DEFINER function (no tenant is set for this read)."""
    with worker_engine.connect() as conn:
        rows = conn.execute(text("SELECT public.worker_active_tenants()")).scalars().all()
        conn.rollback()
    return [row if isinstance(row, uuid.UUID) else uuid.UUID(str(row)) for row in rows]


def job_may_run(db, job, tenant_id: uuid.UUID) -> bool:
    """P6.10: a job runs only under its own tenant. Anything else is dead-lettered and not run."""
    job_tenant = job.tenant_id
    if job_tenant is not None and not isinstance(job_tenant, uuid.UUID):
        job_tenant = uuid.UUID(str(job_tenant))
    if job_tenant == tenant_id:
        return True
    reason = "the job has no tenant_id" if job_tenant is None else "the job belongs to another tenant"
    job.status = JobStatus.FAILED.value
    job.error_message = f"{DEAD_LETTER_PREFIX}: not run ({reason}; the worker transaction's tenant is {tenant_id})"
    job.finished_at = datetime.now(UTC)
    write_audit_log(
        db,
        actor_user_id=None,
        action="WORKER_JOB_DEAD_LETTER",
        resource_type=job.__tablename__,
        resource_id=str(job.id),
        source="WORKER",
        ip_address=None,
        before_json=None,
        after_json=None,
        metadata_json={"reason": reason},
    )
    db.flush()
    logger.error("worker: %s %s dead-lettered: %s", job.__tablename__, job.id, reason)
    return False


def run_tenant_tick(tenant_id: uuid.UUID, now: datetime | None = None) -> None:
    """One pass over one tenant's jobs and periodic work, under that tenant."""
    with tenant_context(tenant_id):
        db = WorkerSessionLocal()
        try:
            pending_exports = db.scalars(select(ExportJob).where(ExportJob.status == JobStatus.PENDING.value)).all()
            for job in pending_exports:
                if job_may_run(db, job, tenant_id):
                    process_export_job(db, job)

            pending_agg_jobs = db.scalars(
                select(AggregationJob)
                .where(AggregationJob.status == JobStatus.PENDING.value)
                .order_by(AggregationJob.created_at)
            ).all()
            for job in pending_agg_jobs:
                if not job_may_run(db, job, tenant_id):
                    continue
                job.status = JobStatus.RUNNING.value
                job.started_at = datetime.now(UTC)
                db.flush()
                try:
                    target_date = (job.period_start - timedelta(hours=0)).date()
                    processed_rows = rebuild_daily_summary(db, target_date)
                    job.processed_rows = processed_rows
                    job.status = JobStatus.SUCCESS.value
                except Exception as exc:  # defensive fallback for background loop
                    job.status = JobStatus.FAILED.value
                    job.error_message = str(exc)
                finally:
                    job.finished_at = datetime.now(UTC)
                db.flush()

            current = now or datetime.now(UTC)
            last = _last_limit_rebuild_at.get(tenant_id)
            if last is None or (current - last) >= timedelta(minutes=5):
                rebuild_resource_limit_states(db, now=current)
                _last_limit_rebuild_at[tenant_id] = current

            last = _last_assistant_retention_cleanup_at.get(tenant_id)
            if last is None or (current - last) >= timedelta(hours=1):
                cleanup_expired_assistant_messages(db, now=current, retention_days=180)
                _last_assistant_retention_cleanup_at[tenant_id] = current

            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()


def run_worker_tick() -> None:
    for tenant_id in active_tenants():
        run_tenant_tick(tenant_id)


def main() -> None:
    import sys
    import time

    try:
        start_runtime("worker")  # MS-D131: no migration; python -m app.migrate runs first
    except AccountSafetyError as exc:
        print(str(exc), file=sys.stderr, flush=True)
        raise SystemExit(1) from None

    while True:
        run_worker_tick()
        time.sleep(5)


if __name__ == "__main__":
    main()
