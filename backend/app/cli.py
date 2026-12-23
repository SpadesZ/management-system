# File Path: backend/app/cli.py
# Timestamp: 2026-12-23T12:00:00+08:00
# Version: v0.3
#
# Operator commands (root-cause fix RC-B, 2026-12-16).
#
#   python -m app.cli reset-password --email someone@example.com
#
# Sets a new password for one account. The new password is read from standard input (typed without echo on a
# terminal, or piped: printf '%s\n' "$NEW_PASSWORD" | python -m app.cli reset-password --email ...), never from
# the command line, so it does not end up in shell history or the process list. The password must pass the
# password policy (the same rules as the login check) in every environment. The change is written to audit_logs
# (USER_PASSWORD_RESET, source CLI). The command is the recovery path for an account that the login check refuses
# (AUTH_PASSWORD_CHANGE_REQUIRED) or that stops a production start (public example password).
# Round 3 (O8-1): the account records the APP_ENV this command runs in as where its credentials were set. Run with the
# production settings, it is the explicit way to promote an account created by a development run (whose password a
# production login otherwise refuses); run with APP_ENV=development, the account stays refused in production.
#
#   python -m app.cli attribution-report
#
# M1 S7 (MS-D30, plan section 25.4 step 4, "交 Owner 檢查"): prints, as JSON, the count report that revision
# e7a0c3d8b567 stored when it classified the historical resource usage events (rows, total_tokens and exact
# estimated_cost_usd per currency for VERIFIED, REPORTED, UNKNOWN and LEGACY_UNVERIFIED, per tenant), whether its
# SHA-256 still matches, and a recount of the deployment tenant now. Read only. Needs DATABASE_URL (the report is in
# a platform table that no runtime role can read).
# M1 audit AA F2 (MS-D149): the recount names the deployment tenant in its WHERE clause (a superuser bypasses
# row-level security, so it used to count every tenant); "verified" lists the per-tenant report of revision
# ea1d4b7c2f01, which says for each tenant whether the e7a0c3d8b567 entry matched it or counted all tenants.
#
# Exit codes: 0 done, 1 refused (unsafe settings, policy, unknown or ambiguous email; no report or a report whose
# SHA-256 does not match), 2 usage error.

from app.core.config import load_settings_or_exit

load_settings_or_exit()

import argparse  # noqa: E402
import getpass  # noqa: E402
import sys  # noqa: E402

from sqlalchemy import func, select  # noqa: E402

from app.core.audit import write_audit_log  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.core.credential_provenance import record_admin_rule  # noqa: E402
from app.core.password_policy import account_password_issue, account_password_message  # noqa: E402
from app.core.rbac import role_code_of  # noqa: E402
from app.core.security import security_manager  # noqa: E402
from app.db.session import SessionLocal  # noqa: E402
from app.models.entities import User  # noqa: E402


def _read_new_password(stdin) -> str:
    if stdin.isatty():
        first = getpass.getpass("New password: ")
        second = getpass.getpass("Repeat the new password: ")
        if first != second:
            raise ValueError("The two passwords differ.")
        return first
    line = stdin.readline()
    return line[:-1] if line.endswith("\n") else line


def reset_password(email: str, new_password: str, *, out=sys.stdout, err=sys.stderr) -> int:
    session = SessionLocal()
    try:
        # Round 6 (M0 audit round 10, S10-3): locked until the commit, like PATCH /users/{id}, so the role checked
        # below is the role the account has when the new password is written.
        matches = session.scalars(
            select(User).where(func.lower(User.email) == email.strip().lower()).with_for_update()
        ).all()
        if not matches:
            print(f"No account with email {email!r}.", file=err)
            return 1
        if len(matches) > 1:
            print(f"More than one account matches {email!r} without regard to case; give the exact email.", file=err)
            exact = [user for user in matches if user.email == email.strip()]
            if len(exact) != 1:
                return 1
            matches = exact
        user = matches[0]
        issue = account_password_issue(new_password, email=user.email, name=user.name, role=user.role)
        if issue is not None:
            print(f"Refused: {account_password_message(issue)} (rule: {issue})", file=err)
            return 1
        user.password_hash = security_manager.hash_password(new_password)
        # Round 5: an ADMIN's password was checked for 16 characters or more above; record that it meets the rule.
        record_admin_rule(user, new_password)
        write_audit_log(
            session,
            actor_user_id=None,
            action="USER_PASSWORD_RESET",
            resource_type="users",
            resource_id=str(user.id),
            source="CLI",
            ip_address=None,
            before_json=None,
            after_json=None,
            metadata_json={"role": role_code_of(user), "status": user.status, "app_env": get_settings().normalized_env},
        )
        session.commit()
        # The mapper event recorded this process's APP_ENV as where the credentials were set (round 3, O8-1): run
        # in the production environment, this is the way an account from a development run is promoted.
        app_env = get_settings().normalized_env
        print(f"Password set for {user.email} (status {user.status}; set in APP_ENV={app_env}).", file=out)
        return 0
    finally:
        session.close()


def attribution_report(*, out=sys.stdout, err=sys.stderr) -> int:
    import json

    from sqlalchemy import text

    from app.db.session import migrator_session
    from app.db.tenancy import deployment_tenant_id

    def _reports(session, revision: str) -> list[dict]:
        rows = session.execute(
            text(
                "SELECT id, taken_at, snapshot, sha256, encode(sha256(convert_to(snapshot::text, 'UTF8')), 'hex') "
                "FROM tenant_migration_snapshots WHERE revision = :revision ORDER BY id"
            ),
            {"revision": revision},
        ).all()
        return [
            {"id": row[0], "taken_at": row[1].isoformat(), "sha256": row[3], "sha256_matches": row[3] == row[4],
             "report": row[2]}
            for row in rows
        ]

    session = migrator_session()
    try:
        reports = _reports(session, "e7a0c3d8b567")
        verified = _reports(session, "ea1d4b7c2f01")
        # the migrator's transaction is in the deployment tenant (app/db/tenancy.py); the WHERE clause names it too
        now = session.execute(text(ATTRIBUTION_RECOUNT_SQL), {"tenant": str(deployment_tenant_id())}).scalar_one()
        session.rollback()
    finally:
        session.close()
    print(json.dumps({"stored": reports, "verified": verified, "deployment_tenant_now": now}, indent=2,
                     sort_keys=True), file=out)
    if not reports:
        print("No attribution report: the database is not at revision e7a0c3d8b567 or later.", file=err)
        return 1
    if not all(report["sha256_matches"] for report in reports + verified):
        print("The stored attribution report does not match its SHA-256.", file=err)
        return 1
    return 0


# The figures of usage_attribution_counts() (revisions e7a0c3d8b567, ea1d4b7c2f01) for one tenant, named in every
# FROM (M1 audit AA F2); plain SQL, so the command also works on a database at e7a0c3d8b567.
ATTRIBUTION_RECOUNT_SQL = """
WITH ev AS (
    SELECT attribution_status, currency, total_tokens, estimated_cost_usd, recording_actor_id
    FROM public.resource_usage_events WHERE tenant_id = CAST(:tenant AS uuid)
), per AS (
    SELECT attribution_status AS status, currency, count(*) AS n, sum(total_tokens) AS tokens,
           sum(estimated_cost_usd) AS amount
    FROM ev GROUP BY 1, 2
), by_status AS (
    SELECT status, sum(n) AS n, sum(tokens) AS tokens,
           jsonb_object_agg(currency, amount::text ORDER BY currency) AS amounts
    FROM per GROUP BY 1
), totals AS (
    SELECT currency, sum(amount) AS amount FROM per GROUP BY 1
)
SELECT jsonb_build_object(
    'rows', (SELECT count(*) FROM ev),
    'estimated_cost_by_currency',
        (SELECT coalesce(jsonb_object_agg(currency, amount::text ORDER BY currency), '{}'::jsonb) FROM totals),
    'recorder_known', (SELECT count(*) FROM ev WHERE recording_actor_id IS NOT NULL),
    'unclassified', (SELECT count(*) FROM ev WHERE attribution_status IS NULL),
    'by_status', (
        SELECT jsonb_object_agg(s.status, jsonb_build_object(
                   'rows', coalesce(b.n, 0), 'total_tokens', coalesce(b.tokens, 0),
                   'estimated_cost_by_currency', coalesce(b.amounts, '{}'::jsonb)) ORDER BY s.status)
        FROM unnest(ARRAY['VERIFIED', 'REPORTED', 'UNKNOWN', 'LEGACY_UNVERIFIED']) s(status)
        LEFT JOIN by_status b ON b.status = s.status)
)
"""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.cli", description="Operator commands.")
    commands = parser.add_subparsers(dest="command", required=True)
    reset = commands.add_parser(
        "reset-password", help="Set a new password for one account; the password is read from standard input."
    )
    reset.add_argument("--email", required=True, help="Email of the account.")
    commands.add_parser(
        "attribution-report", help="Print the MS-D30 attribution count report (plan 25.4 step 4) and a recount."
    )
    args = parser.parse_args(argv)

    if args.command == "attribution-report":
        return attribution_report()

    if args.command == "reset-password":
        try:
            new_password = _read_new_password(sys.stdin)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1
        if not new_password:
            print("No password was given on standard input.", file=sys.stderr)
            return 1
        return reset_password(args.email, new_password)
    return 2  # pragma: no cover - argparse rejects unknown commands


if __name__ == "__main__":
    raise SystemExit(main())
