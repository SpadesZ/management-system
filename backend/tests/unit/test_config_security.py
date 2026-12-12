# File Path: backend/tests/unit/test_config_security.py
# Timestamp: 2026-12-11T00:00:00+08:00
# Version: v0.3
# Regression tests for MS-D05, MS-D06 and MS-D12 (production configuration validation),
# plus the stricter value rules added in M0 repair cycle 1 (audit findings M-2, L-1, L-2)
# and repair cycle 2 (common base words, example value inside a password, repeating JWT secrets,
# CORS host labels, warning when APP_ENV is not set).

import base64
import logging
import secrets
from types import SimpleNamespace

import pytest
from cryptography.fernet import Fernet

from app.core import config
from app.core.config import (
    DEFAULT_ADMIN_PASSWORD,
    DEFAULT_JWT_SECRET_KEY,
    DEFAULT_MASTER_ENCRYPTION_KEY,
    InsecureConfigurationError,
    Settings,
    find_insecure_settings,
    validate_runtime_settings,
)
from app.core.security import SecurityManager

# Generated per run so no fixed secret-looking value is committed.
SECURE_JWT = secrets.token_urlsafe(48)
SECURE_MASTER_KEY = Fernet.generate_key().decode("utf-8")
SECURE_ADMIN_PASSWORD = "A-long-admin-passphrase-2026"
SECURE_DB_URL = "postgresql+psycopg2://llm_finops:S3cure-db-pass@db:5432/llm_finops"
SECURE_CORS = "https://finops.example.com"

ENV_NAMES = [
    "APP_ENV",
    "DEBUG",
    "JWT_SECRET_KEY",
    "MASTER_ENCRYPTION_KEY",
    "DEFAULT_ADMIN_PASSWORD",
    "DATABASE_URL",
    "CORS_ALLOWED_ORIGINS",
    "POSTGRES_PASSWORD",
]


@pytest.fixture(autouse=True)
def _isolated_env(monkeypatch, tmp_path):
    # Settings reads .env from the working directory; run from an empty one.
    monkeypatch.chdir(tmp_path)
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    config.get_settings.cache_clear()
    yield
    config.get_settings.cache_clear()


def _secure_production(**overrides) -> Settings:
    values = {
        "app_env": "production",
        "debug": False,
        "jwt_secret_key": SECURE_JWT,
        "master_encryption_key": SECURE_MASTER_KEY,
        "default_admin_password": SECURE_ADMIN_PASSWORD,
        "database_url": SECURE_DB_URL,
        "cors_allowed_origins": SECURE_CORS,
    }
    values.update(overrides)
    return Settings(**values)


def _problem_text(settings: Settings) -> str:
    return "\n".join(find_insecure_settings(settings))


def test_secure_production_settings_pass():
    settings = _secure_production()
    assert find_insecure_settings(settings) == []
    assert validate_runtime_settings(settings) is settings


@pytest.mark.parametrize("env", ["production", "prod", "staging", "PRODUCTION", "qa"])
def test_non_development_envs_are_checked(env):
    with pytest.raises(InsecureConfigurationError):
        validate_runtime_settings(_secure_production(app_env=env, debug=True))


def test_unknown_env_is_rejected_even_with_secure_values():
    with pytest.raises(InsecureConfigurationError) as excinfo:
        validate_runtime_settings(_secure_production(app_env="qa"))
    assert "APP_ENV" in str(excinfo.value)


@pytest.mark.parametrize(
    ("overrides", "setting_name"),
    [
        ({"debug": True}, "DEBUG"),
        ({"jwt_secret_key": DEFAULT_JWT_SECRET_KEY}, "JWT_SECRET_KEY"),
        ({"jwt_secret_key": "short-secret"}, "JWT_SECRET_KEY"),
        ({"master_encryption_key": DEFAULT_MASTER_ENCRYPTION_KEY}, "MASTER_ENCRYPTION_KEY"),
        ({"master_encryption_key": "not-a-valid-key"}, "MASTER_ENCRYPTION_KEY"),
        ({"default_admin_password": DEFAULT_ADMIN_PASSWORD}, "DEFAULT_ADMIN_PASSWORD"),
        ({"default_admin_password": "short"}, "DEFAULT_ADMIN_PASSWORD"),
        ({"database_url": "postgresql+psycopg2://llm_finops:llm_finops@db:5432/x"}, "DATABASE_URL"),
        ({"database_url": "postgresql+psycopg2://llm_finops@db:5432/x"}, "DATABASE_URL"),
        ({"database_url": "not a url"}, "DATABASE_URL"),
        ({"cors_allowed_origins": "*"}, "CORS_ALLOWED_ORIGINS"),
        ({"cors_allowed_origins": "https://a.example.com, *"}, "CORS_ALLOWED_ORIGINS"),
    ],
)
def test_each_insecure_setting_is_rejected_in_production(overrides, setting_name):
    settings = _secure_production(**overrides)
    with pytest.raises(InsecureConfigurationError) as excinfo:
        validate_runtime_settings(settings)
    assert setting_name in str(excinfo.value)
    assert len(excinfo.value.problems) == 1


def test_all_problems_are_reported_together():
    settings = Settings(app_env="production")
    names = ["DEBUG", "JWT_SECRET_KEY", "MASTER_ENCRYPTION_KEY", "DEFAULT_ADMIN_PASSWORD", "DATABASE_URL"]
    text = _problem_text(settings)
    for name in names:
        assert name in text


def test_error_message_never_contains_secret_values():
    leaked = "leaky-jwt-value"
    settings = _secure_production(
        jwt_secret_key=leaked,
        master_encryption_key="leaky-master-value",
        default_admin_password="leaky-pw",
        database_url="postgresql+psycopg2://u:postgres@db:5432/x",
    )
    with pytest.raises(InsecureConfigurationError) as excinfo:
        validate_runtime_settings(settings)
    message = str(excinfo.value)
    for secret in (leaked, "leaky-master-value", "leaky-pw", "postgres@db"):
        assert secret not in message


def test_get_settings_refuses_production_defaults_from_environment(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    with pytest.raises(InsecureConfigurationError):
        config.get_settings()


def test_get_settings_accepts_secure_production_environment(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DEBUG", "false")
    monkeypatch.setenv("JWT_SECRET_KEY", SECURE_JWT)
    monkeypatch.setenv("MASTER_ENCRYPTION_KEY", SECURE_MASTER_KEY)
    monkeypatch.setenv("DEFAULT_ADMIN_PASSWORD", SECURE_ADMIN_PASSWORD)
    monkeypatch.setenv("DATABASE_URL", SECURE_DB_URL)
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", SECURE_CORS)
    settings = config.get_settings()
    assert settings.is_production_like
    assert settings.cors_origins == [SECURE_CORS]


def test_development_keeps_working_with_example_values(caplog):
    with caplog.at_level(logging.WARNING):
        settings = validate_runtime_settings(Settings(app_env="development"))
    assert settings.app_env == "development"
    assert "example secrets" in caplog.text


def test_production_never_derives_master_key_from_invalid_value():
    with pytest.raises(InsecureConfigurationError):
        SecurityManager._build_master_cipher("not-a-valid-key", allow_derived_key=False)


def test_default_is_no_derivation():
    with pytest.raises(InsecureConfigurationError):
        SecurityManager._build_master_cipher("not-a-valid-key")


def test_development_derives_master_key_with_warning(caplog):
    with caplog.at_level(logging.WARNING):
        cipher = SecurityManager._build_master_cipher("not-a-valid-key", allow_derived_key=True)
    assert cipher.decrypt(cipher.encrypt(b"x")) == b"x"
    assert "Development only" in caplog.text


def test_valid_master_key_is_used_as_is():
    key = Fernet.generate_key().decode("utf-8")
    cipher = SecurityManager._build_master_cipher(key)
    assert Fernet(key.encode("utf-8")).decrypt(cipher.encrypt(b"x")) == b"x"


def test_cors_origin_list_parsing():
    settings = Settings(cors_allowed_origins=" https://a.example.com ,https://b.example.com,, ")
    assert settings.cors_origins == ["https://a.example.com", "https://b.example.com"]


# ---------------------------------------------------------------------------
# Stricter value rules (audit M-2, L-1, L-2). Each rule has accepted and rejected boundary cases.
# ---------------------------------------------------------------------------


def _problems_for(**overrides) -> list[str]:
    return find_insecure_settings(_secure_production(**overrides))


def _fernet_key_from(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode("ascii")


@pytest.mark.parametrize(
    ("setting", "value", "name"),
    [
        ("jwt_secret_key", DEFAULT_JWT_SECRET_KEY.upper(), "JWT_SECRET_KEY"),
        ("jwt_secret_key", f"  {DEFAULT_JWT_SECRET_KEY}  ", "JWT_SECRET_KEY"),
        ("master_encryption_key", DEFAULT_MASTER_ENCRYPTION_KEY.title(), "MASTER_ENCRYPTION_KEY"),
        ("master_encryption_key", f" {DEFAULT_MASTER_ENCRYPTION_KEY}\t", "MASTER_ENCRYPTION_KEY"),
        ("default_admin_password", DEFAULT_ADMIN_PASSWORD.lower(), "DEFAULT_ADMIN_PASSWORD"),
        ("default_admin_password", DEFAULT_ADMIN_PASSWORD.upper(), "DEFAULT_ADMIN_PASSWORD"),
        ("default_admin_password", f" {DEFAULT_ADMIN_PASSWORD} ", "DEFAULT_ADMIN_PASSWORD"),
    ],
)
def test_example_values_are_matched_without_case_or_whitespace(setting, value, name):
    problems = _problems_for(**{setting: value})
    assert len(problems) == 1
    assert name in problems[0]
    assert "example value" in problems[0]


@pytest.mark.parametrize(
    ("password", "accepted"),
    [
        # Repair cycle 3 made these two stricter: their letters are the alphabet in order (finding E L-E1).
        # The length and class rules are still shown by the two cases after them, which use other letters.
        ("Abcdefghij1!", False),  # 12 characters, 4 classes, but the letters are an alphabet run
        ("abcdefghij1!", False),  # 12 characters, 3 classes, but the letters are an alphabet run
        ("Hbqmwtrzke1!", True),  # 12 characters, 4 classes
        ("hbqmwtrzke1!", True),  # 12 characters, 3 classes (lower, digit, symbol)
        ("ABCDEFGHIJ12", False),  # 2 classes
        ("abcdefghijkl", False),  # 1 class
        ("Abcdefgh1!x", False),  # 11 characters
        ("aaaaaaaaaaaa", False),  # one repeated character
        ("aaaaaaaaaA1!", False),  # 9 of 12 characters are the same
        ("aaaaaaBc1!xy", True),  # exactly half is the same character: allowed
        ("changethispassword!", False),  # example value, different case
        # Repair cycle 2: the example value inside a longer password, and common base words.
        ("ChangeThisPassword!1", False),
        ("2026-ChangeThisPassword!", False),
        ("changethispassword2026", False),  # example letters without the "!"
        ("Password1234", False),
        ("Password2024!", False),
        ("Pass-Word-2026!", False),  # symbols and digits stripped: "password"
        ("Welcome#2026", False),
        ("Qwerty!12345", False),
        ("LetMeIn-2026!", False),
        ("Admin!2026_01", False),
        ("Secret--2026", False),
        ("Root#12345678", False),
        ("Llm_Finops!2026", False),
        ("Postgres!2026", False),
        ("Changeme!2026", False),
        ("Tr4il-Mix-Orbit-91", True),  # strong values still pass
        ("MyPassword-is-long!7", True),  # a base word inside a longer passphrase is not rejected
        # Repair cycle 3 (finding E L-E1): look-alike characters and keyboard or alphabet runs.
        ("P@ssw0rd2024!", False),
        ("S3cr3t-2026!!", False),
        ("Adm1n!2026_01", False),
        ("Abcd1234!@#$", False),
        ("Asdf1234!@#$", False),
        ("Zyxw-9876-!!", False),  # alphabet backwards
        ("Vq9-Zk-Hunter-77", True),
    ],
)
def test_admin_password_rules(password, accepted):
    problems = _problems_for(default_admin_password=password)
    if accepted:
        assert problems == []
    else:
        assert len(problems) == 1 and "DEFAULT_ADMIN_PASSWORD" in problems[0]


@pytest.mark.parametrize(
    ("jwt_secret", "accepted"),
    [
        ("abcdefgh" * 4, False),  # 32 characters, 8 distinct, but "abcdefgh" repeated (repair cycle 2)
        ("abcdefgh" * 4 + "abc", False),  # a repeated block with a partial repeat at the end
        ("0123456789abcdef" * 3, False),
        ("Kx9-Qm2_Lp7!Zr4" * 3, False),
        # Repair cycle 3: the two boundary cases below became stricter because their letters are in sequence
        # (finding F L-2); the same boundaries are kept with letters that are not in sequence.
        ("abcdefgh" * 4 + "Q", False),  # not a repetition, but mostly characters in sequence
        ("Kx9Qm2Lp" * 4 + "Z", True),  # not a repetition: the last character breaks the pattern
        ("abcdefg" * 5, False),  # 35 characters, only 7 distinct
        ("abcdefgh" * 3 + "abcdefg", False),  # 31 characters
        ("a" * 32, False),  # one repeated character
        ("a" * 64, False),
        ("a" * 20 + "bcdefghijklm", False),  # 32 characters, 13 distinct, but 20 are "a"
        ("a" * 16 + "bcdefghijklmnopq", False),  # exactly half is "a", but the rest is in sequence
        ("a" * 16 + "Kx9Qm2Lp7Zr4Wn5T", True),  # exactly half is "a": allowed
    ],
)
def test_jwt_secret_rules(jwt_secret, accepted):
    problems = _problems_for(jwt_secret_key=jwt_secret)
    if accepted:
        assert problems == []
    else:
        assert len(problems) == 1 and "JWT_SECRET_KEY" in problems[0]


def test_generated_jwt_secrets_are_accepted():
    for _ in range(20):
        assert _problems_for(jwt_secret_key=secrets.token_urlsafe(32)) == []
        assert _problems_for(jwt_secret_key=secrets.token_hex(32)) == []


@pytest.mark.parametrize(
    ("key", "accepted"),
    [
        (_fernet_key_from(bytes(range(8)) * 4), True),  # 8 distinct bytes
        (_fernet_key_from(bytes(range(7)) * 4 + bytes(range(4))), False),  # 7 distinct bytes
        (_fernet_key_from(bytes(32)), False),  # all zero
        (_fernet_key_from(b"\xff" * 32), False),  # all identical
        (_fernet_key_from(bytes(31)), False),  # 31 bytes
        (_fernet_key_from(bytes(range(33))), False),  # 33 bytes
        ("!" + Fernet.generate_key().decode("ascii"), False),  # loose base64 accepted it, Fernet does not (L-1)
        (Fernet.generate_key().decode("ascii") + "!", False),
    ],
)
def test_master_key_rules(key, accepted):
    problems = _problems_for(master_encryption_key=key)
    if accepted:
        assert problems == []
    else:
        assert len(problems) == 1 and "MASTER_ENCRYPTION_KEY" in problems[0]


def test_master_key_check_agrees_with_fernet():
    for _ in range(20):
        key = Fernet.generate_key().decode("ascii")
        assert _problems_for(master_encryption_key=key) == []
        Fernet(key)
    for bad in ("!" + Fernet.generate_key().decode("ascii"), "not-a-valid-key", ""):
        assert not config.is_valid_fernet_key(bad)
        with pytest.raises(ValueError):
            Fernet(bad)


def _db_url(password: str) -> str:
    return f"postgresql+psycopg2://llm_finops:{password}@db:5432/llm_finops"


@pytest.mark.parametrize(
    ("password", "accepted"),
    [
        ("Xq7-pL2_mZ9w", True),  # 12 characters
        ("Xq7-pL2_mZ9", False),  # 11 characters
        ("1", False),
        ("llm_finops", False),
        ("LLM_FINOPS", False),
        ("llm_finops1", False),
        ("llm_finops2026", False),  # long enough, but a well-known password with trailing digits
        ("Postgres12345", False),
        ("PASSWORD123456", False),
        ("changeme2026", False),
        ("admin1234567", False),
        ("changeme2026x", True),  # not a well-known password followed only by digits
        ("postgres%31%32%33%34%35", False),  # percent-encoded in the URL: decodes to postgres12345
        # Repair cycle 2: common base words with digits and symbols, and the example value inside.
        ("Password2024!", False),
        ("Welcome_2026!", False),
        ("Secret-123456", False),
        ("root_12345678", False),
        ("llm_finops_prod", False),  # contains the example password
        ("LLM-FINOPS-2026-x", False),
        ("Tr4il-Mix-Orbit-91", True),
        # Repair cycle 3 (finding E L-E1): look-alike characters and keyboard or alphabet runs.
        ("P0stgr3s!2026", False),
        ("Abcd1234!@#$", False),
    ],
)
def test_database_password_rules_in_database_url(password, accepted):
    problems = _problems_for(database_url=_db_url(password))
    if accepted:
        assert problems == []
    else:
        assert len(problems) == 1 and "DATABASE_URL" in problems[0]


@pytest.mark.parametrize(
    ("password", "accepted"),
    [
        ("Xq7-pL2_mZ9w", True),
        ("llm_finops", False),
        ("Postgres2026", False),
        ("Password2024!", False),
        ("llm_finops_prod", False),
        ("short", False),
        ("", False),
    ],
)
def test_database_password_rules_for_postgres_password(password, accepted):
    problems = _problems_for(postgres_password=password)
    if accepted:
        assert problems == []
    else:
        assert len(problems) == 1 and "POSTGRES_PASSWORD" in problems[0]


# Repair cycle 3 (finding F L-2): a JWT secret that contains the example value or is typed in sequence.
@pytest.mark.parametrize(
    ("secret", "accepted"),
    [
        ("replace-with-strong-secret-" + "Kq8vX2mPz7Lw4", False),
        ("Kq8vX2mPz7Lw4-REPLACE_WITH_STRONG_SECRET-9", False),
        ("abcdefghijklmnopqrstuvwxyz0123456789", False),
        ("0123456789abcdefghijklmnopqrstuvwxyz", False),
        ("zyxwvutsrqponmlkjihgfedcba9876543210", False),
        ("ABCDEFGHIJKLMNOPQRSTUVWXYZ-Q7r!kP2v", False),
    ],
)
def test_jwt_secret_with_example_value_or_sequence_is_rejected(secret, accepted):
    problems = _problems_for(jwt_secret_key=secret)
    assert len(problems) == 1 and "JWT_SECRET_KEY" in problems[0]


def test_random_jwt_secrets_are_accepted():
    for _ in range(200):
        assert _problems_for(jwt_secret_key=secrets.token_urlsafe(48)) == []
        assert _problems_for(jwt_secret_key=secrets.token_hex(32)) == []


# Repair cycle 3 (M0 gate S1, finding F L-1): query parameters in DATABASE_URL reach the driver and win over the
# password in the URL, so they must not be able to bring back a weak password after the check.
@pytest.mark.parametrize(
    "query",
    [
        "?password=llm_finops",
        "?sslmode=require&password=llm_finops",
        "?PASSWORD=llm_finops",
        "?password=Tr4il-Mix-Orbit-91",  # even a strong value: the checked password must be the one in the URL
        "?passfile=/run/secrets/pgpass",
        "?service=prod",
        "?servicefile=/etc/pg_service.conf",
    ],
)
def test_database_url_credential_query_parameters_are_rejected_in_production(query):
    problems = _problems_for(database_url=SECURE_DB_URL + query)
    assert len(problems) == 1
    assert "DATABASE_URL" in problems[0] and "query parameters" in problems[0]
    assert "llm_finops" not in problems[0] and "Tr4il" not in problems[0]  # never print the value


def test_database_url_credential_query_parameter_without_url_password_is_rejected():
    problems = _problems_for(database_url="postgresql+psycopg2://llm_finops@db:5432/llm_finops?password=llm_finops")
    assert len(problems) == 1 and "query parameters" in problems[0]


def test_database_url_with_other_query_parameters_is_accepted():
    assert _problems_for(database_url=SECURE_DB_URL + "?sslmode=require&connect_timeout=10") == []
    assert _problems_for(database_url=SECURE_DB_URL + "?host=/cloudsql/project:region:db") == []


@pytest.mark.parametrize(
    "database_url",
    [
        SECURE_DB_URL,
        SECURE_DB_URL + "?sslmode=require",
        SECURE_DB_URL + "?host=/cloudsql/project:region:db&connect_timeout=10",
        "postgresql+psycopg2://app:Tr4il-Mix-Orbit-91@db.internal:6543/finops?application_name=api",
    ],
)
def test_accepted_production_database_url_connects_with_the_checked_password(database_url):
    """Oracle: for every URL the production check accepts, the password the psycopg2 driver will actually send
    is exactly the password the check validated."""
    from sqlalchemy.dialects.postgresql.psycopg2 import PGDialect_psycopg2
    from sqlalchemy.engine import make_url

    assert _problems_for(database_url=database_url) == []
    _, connect_kwargs = PGDialect_psycopg2().create_connect_args(make_url(database_url))
    assert connect_kwargs["password"] == make_url(database_url).password
    assert not config.is_weak_database_password(connect_kwargs["password"])


def test_database_url_query_password_is_unchanged_in_development():
    settings = Settings(app_env="development", database_url=SECURE_DB_URL + "?password=llm_finops")
    assert validate_runtime_settings(settings) is settings  # development skips the production checks, as before


def test_postgres_password_is_read_from_the_environment(monkeypatch):
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("DEBUG", "false")
    monkeypatch.setenv("JWT_SECRET_KEY", SECURE_JWT)
    monkeypatch.setenv("MASTER_ENCRYPTION_KEY", SECURE_MASTER_KEY)
    monkeypatch.setenv("DEFAULT_ADMIN_PASSWORD", SECURE_ADMIN_PASSWORD)
    monkeypatch.setenv("DATABASE_URL", SECURE_DB_URL)
    monkeypatch.setenv("CORS_ALLOWED_ORIGINS", SECURE_CORS)
    monkeypatch.setenv("POSTGRES_PASSWORD", "llm_finops")
    with pytest.raises(InsecureConfigurationError) as excinfo:
        config.get_settings()
    assert excinfo.value.problems == [
        "POSTGRES_PASSWORD is empty, short (under 12 characters) or well-known."
    ]


@pytest.mark.parametrize(
    ("origins", "accepted"),
    [
        ("https://finops.example.com", True),
        ("https://finops.example.com:8443", True),
        ("https://a.example.com, https://b.example.com", True),
        ("https://10.0.0.5:443", True),
        ("", True),  # no cross-origin browser access at all
        ("*", False),
        ("null", False),
        ("https://a.example.com,null", False),
        ("http://finops.example.com", False),
        ("https://*.example.com", False),
        ("http://*.example.com", False),
        ("https://finops.example.com/", False),
        ("https://finops.example.com/app", False),
        ("https://finops.example.com:99999", False),
        ("https://finops.example.com:123456", False),
        ("https://user@finops.example.com", False),
        # Repair cycle 2: every host label must be a valid DNS label.
        ("https://my-app.example.com", True),
        ("https://localhost:8443", True),
        ("https://.", False),
        ("https://..", False),
        ("https://.example.com", False),
        ("https://example.com.", False),
        ("https://a..example.com", False),
        ("https://-a.example.com", False),
        ("https://a-.example.com", False),
        ("https://a_b.example.com", False),
        ("https://" + "a" * 64 + ".example.com", False),  # label longer than 63
        ("https://finops.example.com:", False),
    ],
)
def test_cors_origin_rules(origins, accepted):
    problems = _problems_for(cors_allowed_origins=origins)
    if accepted:
        assert problems == []
    else:
        assert len(problems) == 1 and "CORS_ALLOWED_ORIGINS" in problems[0]


def test_development_accepts_any_cors_origin_list():
    settings = validate_runtime_settings(Settings(app_env="development", cors_allowed_origins="*"))
    assert settings.cors_origins == ["*"]


def test_new_rule_messages_never_contain_values():
    weak = {
        "jwt_secret_key": "Q" * 40,
        "master_encryption_key": _fernet_key_from(bytes(32)),
        "default_admin_password": "zzzzzzzzzzzzzzzz",
        "database_url": _db_url("Postgres98765"),
        "postgres_password": "llm_finops4242",
        "cors_allowed_origins": "https://*.leaky-origin.example",
    }
    with pytest.raises(InsecureConfigurationError) as excinfo:
        validate_runtime_settings(_secure_production(**weak))
    message = str(excinfo.value)
    assert len(excinfo.value.problems) == 6
    for value in ("Q" * 8, weak["master_encryption_key"], "zzzz", "Postgres98765", "llm_finops4242", "leaky-origin"):
        assert value not in message

    # Example values in another case are rejected without echoing them either.
    text = _problem_text(
        _secure_production(
            jwt_secret_key=DEFAULT_JWT_SECRET_KEY.upper(),
            master_encryption_key=DEFAULT_MASTER_ENCRYPTION_KEY.upper(),
            default_admin_password=DEFAULT_ADMIN_PASSWORD.upper(),
        )
    )
    assert text.count("example value") == 3
    for example in (DEFAULT_JWT_SECRET_KEY, DEFAULT_MASTER_ENCRYPTION_KEY, DEFAULT_ADMIN_PASSWORD):
        assert example.upper() not in text and example not in text


def test_development_still_starts_with_the_env_example_values(caplog):
    settings = Settings(
        app_env="development",
        debug=True,
        jwt_secret_key=DEFAULT_JWT_SECRET_KEY,
        master_encryption_key=DEFAULT_MASTER_ENCRYPTION_KEY,
        default_admin_password=DEFAULT_ADMIN_PASSWORD,
        database_url=_db_url("llm_finops"),
        postgres_password="llm_finops",
        cors_allowed_origins="http://localhost:5173,http://127.0.0.1:5173",
    )
    with caplog.at_level(logging.WARNING):
        assert validate_runtime_settings(settings) is settings
    assert "example secrets" in caplog.text


def test_master_cipher_error_names_the_actual_environment():
    with pytest.raises(InsecureConfigurationError) as excinfo:
        SecurityManager._build_master_cipher("not-a-valid-key", app_env="staging")
    assert excinfo.value.app_env == "staging"
    assert "APP_ENV='staging'" in str(excinfo.value)
    assert "production" not in str(excinfo.value)


def test_master_cipher_error_defaults_to_the_configured_environment(monkeypatch):
    from app.core import security

    monkeypatch.setattr(security, "get_settings", lambda: SimpleNamespace(app_env="staging"))
    with pytest.raises(InsecureConfigurationError) as excinfo:
        SecurityManager._build_master_cipher("not-a-valid-key")
    assert excinfo.value.app_env == "staging"


# ---------------------------------------------------------------------------
# APP_ENV not set explicitly (audit D M-2): development by default, with a warning.
# ---------------------------------------------------------------------------

UNSET_APP_ENV_WARNING = "APP_ENV is not set"


def test_unset_app_env_defaults_to_development_with_a_warning(caplog):
    with caplog.at_level(logging.WARNING):
        settings = validate_runtime_settings(Settings())
    assert settings.app_env == "development"
    assert not settings.is_production_like
    assert UNSET_APP_ENV_WARNING in caplog.text
    assert "production checks" in caplog.text


@pytest.mark.parametrize("env", ["development", "test", "local"])
def test_explicit_development_env_does_not_warn_about_app_env(env, monkeypatch, caplog):
    monkeypatch.setenv("APP_ENV", env)
    with caplog.at_level(logging.WARNING):
        settings = validate_runtime_settings(Settings())
    assert settings.normalized_env == env
    assert UNSET_APP_ENV_WARNING not in caplog.text


def test_test_env_is_only_used_when_set_explicitly():
    # The default is "development", never "test": "test" skips the checks only when someone sets it.
    assert Settings().app_env == "development"
    assert Settings.model_fields["app_env"].default == "development"
    assert Settings(app_env="test").is_production_like is False


def test_app_env_from_env_file_counts_as_explicit(tmp_path, caplog):
    (tmp_path / ".env").write_text("APP_ENV=development\n", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        validate_runtime_settings(Settings())
    assert UNSET_APP_ENV_WARNING not in caplog.text
