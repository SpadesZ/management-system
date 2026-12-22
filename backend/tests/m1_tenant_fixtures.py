# File Path: backend/tests/m1_tenant_fixtures.py
# Timestamp: 2026-12-20T18:00:00+08:00
# Version: v0.1
# Helpers for the M1 S3/S4 live tests (SAI-MS v1.2.0-rc.3 P6.10, MS-BE-010, MS-BE-020): scratch databases, runtime
# logins, and a generic row factory that puts rows into every tenant table (in foreign-key order, with values that
# satisfy the CHECK and UNIQUE constraints), with or without tenant_id. Not a test module.

from __future__ import annotations

import os
import secrets
import subprocess
import sys
import uuid
from collections import defaultdict
from contextlib import contextmanager
from pathlib import Path

import psycopg2
from psycopg2 import sql

BACKEND_DIR = Path(__file__).resolve().parents[1]
EXTENSIONS_SQL = BACKEND_DIR.parent / "infra" / "postgres-init" / "001_extensions.sql"
DEFAULT_TENANT_ID = "6d5f1c0e-3a1b-4c8e-9f00-000000000001"
M0_HEAD = "b5e7d2c4a961"  # the head of the M0 accepted SHA 9f7f143 (Owner 2026-12-20)
PLATFORM_TABLES = {
    "alembic_version", "tenants", "platform_audit_logs", "tenant_migration_snapshots", "tenant_backfill_progress",
    "resource_registry_entries",  # M1 S8, revision e8b1d4f0a789
}

# CHECK constraints of the schema: a value every row may have.
FIXED_VALUES = {
    ("users", "role"): "'EMPLOYEE'",
    ("users", "status"): "'ACTIVE'",
    ("usage_purposes", "status"): "'ACTIVE'",
    ("asset_contracts", "billing_cycle"): "'USAGE_BASED'",
    ("assistant_conversations", "status"): "'OPEN'",
    ("assistant_messages", "role"): "'USER'",
    ("work_outputs", "status"): "'DRAFT'",
    ("ai_account_access_grants", "status"): "'ACTIVE'",
    ("ai_account_credentials", "credential_type"): "'TOKEN'",
    ("ai_account_credentials", "status"): "'ACTIVE'",
    # M1 S7 (e7a0c3d8b567): a row with a user and a recorder may be REPORTED (UNKNOWN needs actor_user_id NULL)
    ("resource_usage_events", "attribution_status"): "'REPORTED'",
}
# Columns left NULL (XOR checks: api_key_id or ai_account_id; fees of a USAGE_BASED contract; end dates).
NULL_COLUMNS = {
    ("asset_contracts", "ai_account_id"), ("resource_limit_states", "ai_account_id"),
    ("resource_usage_events", "ai_account_id"), ("work_outputs", "ai_account_id"),
    ("asset_contracts", "monthly_fee_usd"), ("asset_contracts", "yearly_fee_usd"), ("asset_contracts", "end_date"),
    ("model_prices", "effective_to"), ("project_budgets", "effective_to"),
}
# Nullable columns filled anyway (XOR partner, or a reference that the tests join on).
FILL_NULLABLE = {
    ("asset_contracts", "api_key_id"), ("resource_limit_states", "api_key_id"),
    ("resource_usage_events", "api_key_id"), ("work_outputs", "api_key_id"),
}
ZERO_INT_TABLES = {"work_outputs"}  # total_tokens >= input_tokens + output_tokens, costs >= 0


def connection_params() -> dict:
    host = os.getenv("POSTGRES_HOST", "localhost")
    if host in {"postgres", "db", "postgresql"}:
        host = "localhost"
    return {
        "host": host,
        "port": int(os.getenv("POSTGRES_PORT", "5432")),
        "user": os.getenv("POSTGRES_USER", "llm_finops"),
        "password": os.getenv("POSTGRES_PASSWORD", "llm_finops"),
    }


def connect(dbname: str, autocommit: bool = True, **overrides):
    conn = psycopg2.connect(dbname=dbname, **{**connection_params(), **overrides})
    conn.autocommit = autocommit
    return conn


def superuser_url(dbname: str) -> str:
    p = connection_params()
    from sqlalchemy.engine import URL

    return URL.create(
        "postgresql+psycopg2", username=p["user"], password=p["password"], host=p["host"], port=p["port"],
        database=dbname,
    ).render_as_string(hide_password=False)


@contextmanager
def scratch_database(prefix: str = "m1"):
    """A new, empty database (owned by the configured superuser) with the extensions; dropped afterwards."""
    base = connect(os.getenv("POSTGRES_DB", "llm_finops"))
    name = f"{prefix}_{uuid.uuid4().hex[:12]}"
    with base.cursor() as cur:
        cur.execute(sql.SQL("CREATE DATABASE {} ENCODING 'UTF8' TEMPLATE template0").format(sql.Identifier(name)))
    try:
        conn = connect(name)
        with conn.cursor() as cur:
            cur.execute(EXTENSIONS_SQL.read_text(encoding="utf-8"))
        conn.close()
        yield name
    finally:
        with base.cursor() as cur:
            cur.execute(sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name)))
        base.close()


@contextmanager
def runtime_login(group: str):
    """A login role that is a member of group (ms_app, ms_worker, ...); yields (login, password); dropped after."""
    base = connect(os.getenv("POSTGRES_DB", "llm_finops"))
    login, password = f"{group}_m1t_{uuid.uuid4().hex[:8]}", f"Rq8-{secrets.token_hex(12)}-Wm"
    with base.cursor() as cur:
        cur.execute(
            sql.SQL("CREATE ROLE {} LOGIN PASSWORD %s IN ROLE {}").format(sql.Identifier(login), sql.Identifier(group)),
            (password,),
        )
    try:
        yield login, password
    finally:
        with base.cursor() as cur:
            cur.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(login)))
        base.close()


def dev_env(database_url: str, **extra: str) -> dict:
    env = {
        key: value
        for key, value in os.environ.items()
        if key.upper() not in {"DATABASE_URL", "APP_ENV", "APP_DATABASE_URL", "WORKER_DATABASE_URL"}
    }
    env.update({"DATABASE_URL": database_url, "APP_ENV": "development", "PYTHONPATH": str(BACKEND_DIR)})
    env.update(extra)
    return env


def run_python(args: list[str], env: dict, timeout: int = 900) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, *args], cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=timeout
    )


def alembic(dbname: str, *args: str) -> subprocess.CompletedProcess:
    result = run_python(["-m", "alembic", *args], dev_env(superuser_url(dbname)))
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-3000:]
    return result


def tenant_tables(cur) -> list[str]:
    """Base and partitioned tables of public that are not partitions or platform tables."""
    cur.execute(
        "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p') AND NOT c.relispartition ORDER BY 1"
    )
    return [row[0] for row in cur.fetchall() if row[0] not in PLATFORM_TABLES]


def usage_event_partitions(cur) -> list[str]:
    cur.execute(
        "SELECT c.relname FROM pg_inherits i JOIN pg_class c ON c.oid = i.inhrelid "
        "WHERE i.inhparent = 'public.usage_events'::regclass ORDER BY 1"
    )
    return [row[0] for row in cur.fetchall()]


def _columns(cur, table: str) -> list[dict]:
    cur.execute(
        """
        SELECT c.column_name, c.data_type, c.is_nullable = 'YES', c.column_default IS NOT NULL,
               c.character_maximum_length, c.is_identity = 'YES'
        FROM information_schema.columns c
        WHERE c.table_schema = 'public' AND c.table_name = %s ORDER BY c.ordinal_position
        """,
        (table,),
    )
    return [
        {"name": n, "type": t, "nullable": nl, "has_default": d, "maxlen": ml, "identity": ident}
        for n, t, nl, d, ml, ident in cur.fetchall()
    ]


def _foreign_keys(cur, table: str) -> dict[str, str]:
    """column -> referenced table, for every foreign key column of table except tenant_id."""
    cur.execute(
        """
        SELECT a.attname, par.relname
        FROM pg_constraint con
        JOIN pg_class ch ON ch.oid = con.conrelid AND ch.relname = %s
        JOIN pg_namespace ns ON ns.oid = ch.relnamespace AND ns.nspname = 'public'
        JOIN pg_class par ON par.oid = con.confrelid
        JOIN LATERAL unnest(con.conkey) k(attnum) ON true
        JOIN pg_attribute a ON a.attrelid = con.conrelid AND a.attnum = k.attnum
        WHERE con.contype = 'f' AND con.conparentid = 0 AND a.attname <> 'tenant_id'
        """,
        (table,),
    )
    return {column: parent for column, parent in cur.fetchall()}


def fk_order(cur, tables: list[str]) -> list[str]:
    """Tables in an order where every NOT NULL foreign key points to an earlier table."""
    needs: dict[str, set[str]] = defaultdict(set)
    for table in tables:
        nullable = {col["name"]: col["nullable"] for col in _columns(cur, table)}
        for column, parent in _foreign_keys(cur, table).items():
            if parent != table and parent in tables and (not nullable[column] or (table, column) in FILL_NULLABLE):
                needs[table].add(parent)
    ordered: list[str] = []
    remaining = list(tables)
    while remaining:
        ready = [t for t in remaining if needs[t] <= set(ordered)]
        assert ready, f"foreign key cycle among {remaining}"
        ordered.extend(sorted(ready))
        remaining = [t for t in remaining if t not in ready]
    return ordered


def populate(cur, rows_per_table: int, *, tag: str, tenant_id: str | None = None, tables: list[str] | None = None,
             months_back: int = 2) -> dict[str, int]:
    """Insert rows_per_table rows into every tenant table (or tables), with tenant_id when given, as a superuser.

    Values: unique text per row (tag + row number), foreign keys to rows of the same tenant inserted before,
    usage_events spread over the current and months_back earlier months, cost_ledger half USD and half TWD.
    Returns the number of rows inserted per table."""
    all_tables = tables or tenant_tables(cur)
    order = fk_order(cur, all_tables)
    inserted: dict[str, int] = {}
    # Foreign keys point only to parent rows inserted by this call (ids above the maximum before it), so composite
    # UNIQUE keys over foreign keys (e.g. role_permissions) never collide with seeded rows.
    first_new_id: dict[str, int] = {}
    for table in order:
        if any(col["name"] == "id" and col["type"] in ("bigint", "integer") for col in _columns(cur, table)):
            cur.execute(sql.SQL("SELECT coalesce(max(id), 0) FROM public.{}").format(sql.Identifier(table)))
            first_new_id[table] = cur.fetchone()[0]
    for table in order:
        columns = _columns(cur, table)
        fks = _foreign_keys(cur, table)
        names: list[sql.Composable] = []
        values: list[sql.Composable] = []
        ctes: list[sql.Composable] = []
        for col in columns:
            name, ctype = col["name"], col["type"]
            key = (table, name)
            if name == "tenant_id":
                if tenant_id:
                    names.append(sql.Identifier(name))
                    values.append(sql.SQL("{}::uuid").format(sql.Literal(tenant_id)))
                continue
            if key in NULL_COLUMNS:
                continue
            if col["identity"] or (name == "id" and col["has_default"]):
                continue
            fill = (not col["nullable"] and not col["has_default"]) or key in FILL_NULLABLE or (
                name in fks and fks[name] != table and fks[name] in inserted
            )
            if table == "usage_events" and name in {"id", "created_at"}:
                fill = True
            if not fill:
                continue
            names.append(sql.Identifier(name))
            if key in FIXED_VALUES:
                values.append(sql.SQL(FIXED_VALUES[key]))
            elif name in fks:
                parent = fks[name]
                alias = sql.Identifier(f"p_{name}")
                conditions = [sql.SQL("id > {}").format(sql.Literal(first_new_id.get(parent, 0)))]
                if tenant_id:
                    conditions.append(sql.SQL("tenant_id = {}").format(sql.Literal(tenant_id)))
                ctes.append(
                    sql.SQL("{} AS (SELECT array_agg(id ORDER BY id) AS a FROM public.{} WHERE {})").format(
                        alias, sql.Identifier(parent), sql.SQL(" AND ").join(conditions)
                    )
                )
                values.append(sql.SQL("(SELECT a[1 + (g % cardinality(a))] FROM {})").format(alias))
            elif table == "usage_events" and name == "id":
                values.append(sql.SQL("nextval('usage_events_id_seq'::regclass)"))
            elif table == "usage_events" and name == "created_at":
                values.append(sql.SQL(
                    "date_trunc('month', now()) - make_interval(months => (g % {})) + make_interval(hours => (g % 500))"
                ).format(sql.Literal(months_back + 1)))
            elif table == "cost_ledger" and name == "currency":
                values.append(sql.SQL("CASE WHEN g % 2 = 0 THEN 'USD' ELSE 'TWD' END"))
            elif name == "email":
                values.append(sql.SQL("{} || g::text || '@example.com'").format(sql.Literal(f"m1-{table[:8]}-{tag}-")))
            elif ctype in ("character varying", "text"):
                limit = col["maxlen"] or 200
                values.append(sql.SQL("left({} || g::text, {})").format(
                    sql.Literal(f"{name[:8]}_{tag}_"), sql.Literal(limit)
                ))
            elif ctype in ("bigint", "integer", "smallint"):
                values.append(sql.SQL("0") if table in ZERO_INT_TABLES else sql.SQL("g"))
            elif ctype == "numeric":
                values.append(sql.SQL("0") if table in ZERO_INT_TABLES else sql.SQL("(g % 1000) + 0.125"))
            elif ctype == "boolean":
                values.append(sql.SQL("false"))
            elif ctype == "timestamp with time zone":
                values.append(sql.SQL("now() - make_interval(mins => g)"))
            elif ctype == "date":
                values.append(sql.SQL("current_date - g"))
            elif ctype == "jsonb":
                values.append(sql.SQL("'{}'::jsonb"))
            elif ctype == "uuid":
                values.append(sql.SQL("gen_random_uuid()"))
            else:  # pragma: no cover - a new type needs a value here
                raise AssertionError(f"no test value for {table}.{name} ({ctype})")
        statement = sql.SQL("{with_}INSERT INTO public.{} ({}) SELECT {} FROM generate_series(1, {}) g").format(
            sql.Identifier(table),
            sql.SQL(", ").join(names),
            sql.SQL(", ").join(values),
            sql.Literal(rows_per_table),
            with_=sql.SQL("WITH {} ").format(sql.SQL(", ").join(ctes)) if ctes else sql.SQL(""),
        )
        cur.execute(statement)
        inserted[table] = cur.rowcount
    return inserted


def create_past_partitions(cur, months_back: int) -> None:
    """Partitions of usage_events for the months_back months before the current one (M0 schema: plain DDL)."""
    for offset in range(1, months_back + 1):
        cur.execute(
            """
            DO $$
            DECLARE m date := (date_trunc('month', now()) - make_interval(months => %s))::date;
                    part text := 'usage_events_' || to_char(m, 'YYYY_MM');
            BEGIN
                IF to_regclass('public.' || part) IS NULL THEN
                    EXECUTE format('CREATE TABLE public.%%I PARTITION OF public.usage_events FOR VALUES FROM (%%L) TO (%%L)',
                                   part, m::timestamp AT TIME ZONE 'UTC',
                                   (m + interval '1 month')::timestamp AT TIME ZONE 'UTC');
                END IF;
            END $$
            """
            % int(offset)
        )
