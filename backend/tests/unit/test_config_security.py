# File Path: backend/tests/unit/test_config_security.py
# Timestamp: 2026-12-20T12:00:00+08:00
# Version: v0.5
# Regression tests for MS-D05, MS-D06 and MS-D12 (production configuration validation),
# plus the stricter value rules added in M0 repair cycle 1 (audit findings M-2, L-1, L-2)
# and repair cycle 2 (common base words, example value inside a password, repeating JWT secrets,
# CORS host labels, warning when APP_ENV is not set).
# M1 slice S2: an unset APP_ENV refuses the start (MS-D37); production also checks REDIS_URL (MS-D36).

import base64
import logging
import random
import secrets
import string
import urllib.parse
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
# Root-cause fix 2026-12-16: was "S3cure-db-pass" (zxcvbn estimate 10^10.4, now refused as easy to guess).
SECURE_DB_URL = "postgresql+psycopg2://llm_finops:S3cure-db-pass-Qv7Lr4x@db:5432/llm_finops"
SECURE_CORS = "https://finops.example.com"
# M1 slice S2 (MS-D36): production requires a Redis password; generated per run.
SECURE_REDIS_URL = f"redis://:{secrets.token_urlsafe(24)}@redis:6379/0"

ENV_NAMES = [
    "APP_ENV",
    "DEBUG",
    "JWT_SECRET_KEY",
    "MASTER_ENCRYPTION_KEY",
    "DEFAULT_ADMIN_PASSWORD",
    "DATABASE_URL",
    "CORS_ALLOWED_ORIGINS",
    "POSTGRES_PASSWORD",
    "REDIS_URL",
    "JWT_ALGORITHM",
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
        "redis_url": SECURE_REDIS_URL,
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
    # M1 slice S2: the default REDIS_URL has no password, so it is reported too (stricter than before).
    names = ["DEBUG", "JWT_SECRET_KEY", "MASTER_ENCRYPTION_KEY", "DEFAULT_ADMIN_PASSWORD", "DATABASE_URL", "REDIS_URL"]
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
    monkeypatch.setenv("REDIS_URL", SECURE_REDIS_URL)
    settings = config.get_settings()
    assert settings.is_production_like
    assert settings.cors_origins == [SECURE_CORS]


def test_development_keeps_working_with_example_values(caplog):
    with caplog.at_level(logging.WARNING):
        settings = validate_runtime_settings(Settings(app_env="development"))
    assert settings.app_env == "development"
    assert "example secrets" in caplog.text


def _example_secret_warnings(caplog) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.name == config.logger.name and "is using example secrets" in record.getMessage()
    ]


def test_development_warns_once_about_example_secrets_and_not_about_real_ones(caplog):
    """Audit round 5, J N4: the warning itself is checked, record by record, so removing it fails a test."""
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger=config.logger.name):
        validate_runtime_settings(Settings(app_env="development", jwt_secret_key=DEFAULT_JWT_SECRET_KEY))
    assert _example_secret_warnings(caplog) == ["APP_ENV=development is using example secrets. This is only acceptable for local development."]

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger=config.logger.name):
        validate_runtime_settings(
            Settings(app_env="development", jwt_secret_key=SECURE_JWT, master_encryption_key=SECURE_MASTER_KEY)
        )
    assert _example_secret_warnings(caplog) == []

    caplog.clear()
    with caplog.at_level(logging.WARNING, logger=config.logger.name):
        validate_runtime_settings(
            Settings(app_env="development", jwt_secret_key=SECURE_JWT, master_encryption_key="not-a-fernet-key")
        )
    assert len(_example_secret_warnings(caplog)) == 1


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
        # Round 5 (Owner decision 2026-12-18): DEFAULT_ADMIN_PASSWORD is an administrator password and needs 16
        # characters, so these 12-character values are now refused for it; the 12-character boundary of the other
        # rules is kept for the other roles in tests/unit/test_admin_password_rule_round5.py.
        ("Hbqmwtrzke1!", False),  # 12 characters, 4 classes
        ("hbqmwtrzke1!", False),  # 12 characters, 3 classes (lower, digit, symbol)
        ("ABCDEFGHIJ12", False),  # 2 classes
        ("abcdefghijkl", False),  # 1 class
        ("Abcdefgh1!x", False),  # 11 characters
        ("aaaaaaaaaaaa", False),  # one repeated character
        ("aaaaaaaaaA1!", False),  # 9 of 12 characters are the same
        # exactly half is the same character: allowed by the repeat rule (was "aaaaaaBc1!xy", 10^8.2 guesses, refused
        # since 2026-12-16); round 5: refused for DEFAULT_ADMIN_PASSWORD (12 characters), see above
        ("a7aQa!aZa%aK", False),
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
        # A base word inside a longer passphrase is not rejected by the common-word rules. Round 3 (O8-2): the first
        # value is five common words and a digit, refused by the composition estimate (common_words), so the second
        # one, with a random part, now shows that the base-word rules alone do not reject a longer passphrase.
        ("MyPassword-is-long!7", False),
        ("MyPassword-is-Qv7#Lr4x-long", True),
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
        # The distinct-byte boundary (8 accepted, 7 refused) now uses bytes two apart: since repair cycle 5 bytes
        # counting up one by one (bytes(range(8)) * 4, the earlier boundary value) are refused as sequential.
        (_fernet_key_from(bytes(range(0, 16, 2)) * 4), True),  # 8 distinct bytes
        (_fernet_key_from(bytes(range(0, 14, 2)) * 4 + bytes(range(0, 8, 2))), False),  # 7 distinct bytes
        (_fernet_key_from(bytes(range(8)) * 4), False),  # 8 distinct bytes, counting up (audit round 5, I-5)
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
        # Since repair cycle 5 a common word with up to 3 letters added is refused (audit round 5, J N2):
        ("changeme2026x", False),
        # 4 letters added: no longer "a common word with a small change" (was "Changeme2026xyzq", 10^11.4 guesses,
        # refused as guessable since 2026-12-16; the same 4 added letters with more digits and symbols)
        ("Changeme-73!91#xyzq", True),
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
    monkeypatch.setenv("REDIS_URL", SECURE_REDIS_URL)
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
# APP_ENV not set explicitly (audit D M-2). Until M1 slice S2: development by default, with a warning (known defect
# MS-D37, fail open). Since S2 the start is refused; the old warning test became the refusal test below (stricter).
# ---------------------------------------------------------------------------

UNSET_APP_ENV_WARNING = "APP_ENV is not set"


def test_unset_app_env_is_refused(caplog):
    with caplog.at_level(logging.WARNING), pytest.raises(InsecureConfigurationError) as excinfo:
        validate_runtime_settings(Settings())
    assert excinfo.value.problems == [config.APP_ENV_NOT_SET]
    assert UNSET_APP_ENV_WARNING in str(excinfo.value)


def test_unset_app_env_is_refused_even_with_every_secret_strong():
    secure = _secure_production()
    values = {name: getattr(secure, name) for name in secure.model_fields_set if name != "app_env"}
    settings = Settings(**values)
    assert "app_env" not in settings.model_fields_set
    with pytest.raises(InsecureConfigurationError):
        validate_runtime_settings(settings)


def test_get_settings_refuses_an_unset_app_env():
    with pytest.raises(InsecureConfigurationError) as excinfo:
        config.get_settings()
    assert excinfo.value.problems == [config.APP_ENV_NOT_SET]


@pytest.mark.parametrize("env", ["development", "test", "local"])
def test_explicit_development_env_does_not_warn_about_app_env(env, monkeypatch, caplog):
    monkeypatch.setenv("APP_ENV", env)
    with caplog.at_level(logging.WARNING):
        settings = validate_runtime_settings(Settings())
    assert settings.normalized_env == env
    assert UNSET_APP_ENV_WARNING not in caplog.text


def test_test_env_is_only_used_when_set_explicitly():
    # The model's default is "development", never "test": "test" skips the checks only when someone sets it. Since M1
    # slice S2 the default is never used to start: validate_runtime_settings refuses it (tests above).
    assert Settings().app_env == "development"
    assert Settings.model_fields["app_env"].default == "development"
    assert Settings(app_env="test").is_production_like is False


def test_app_env_from_env_file_counts_as_explicit(tmp_path, caplog):
    (tmp_path / ".env").write_text("APP_ENV=development\n", encoding="utf-8")
    with caplog.at_level(logging.WARNING):
        validate_runtime_settings(Settings())
    assert UNSET_APP_ENV_WARNING not in caplog.text


# ---------------------------------------------------------------------------
# Repair cycle 4 (audit round 4, findings G N1-N7 and H N-1..N-5).
# Every rule is tested through the name of the rule that refused the value, so a test fails when that one rule
# is removed even if another rule would still refuse the value (finding G N5: a new rule had hidden two rules).
# ---------------------------------------------------------------------------

FULLWIDTH_ADMIN_EXAMPLE = "ＣｈａｎｇｅＴｈｉｓＰａｓｓｗｏｒｄ！"


@pytest.mark.parametrize(
    ("password", "issue"),
    [
        (DEFAULT_ADMIN_PASSWORD, "example_exact"),
        (FULLWIDTH_ADMIN_EXAMPLE, "example_exact"),  # NFKC turns fullwidth into ASCII (finding G N3)
        ("Change­This­Password!", "example_exact"),  # soft hyphens are invisible and removed
        ("ChangeThisPassword!1", "example"),
        ("ChangeThisPassw0rd!", "example"),  # look-alike characters (finding G N3)
        ("Ch@ngeTh1sP@ssw0rd!", "example"),
        ("ChangeThisPa55word!", "example"),
        ("Change-This-Passw0rd", "example"),
        ("ChangeThatPassword!", "example"),  # two characters changed
        ("Change1This0Pass3word!", "example"),  # three look-alikes inside: found by the letters-only check
        (FULLWIDTH_ADMIN_EXAMPLE + "2026", "example"),
        ("Password2024!", "common_word"),
        ("P@ssw0rd2024!", "common_word"),
        ("Monkey123!@#", "common_word"),  # words added in repair cycle 4 (finding H N-3)
        ("Iloveyou123!", "common_word"),
        ("Sup3rS3cr3t!!", "common_word"),
        ("Ｍｏｎｋｅｙ１２３！", "common_word"),  # fullwidth
        ("Qwer-9!2-7#5", "letter_run"),  # only the letters are in keyboard order, the rest is not a walk
        ("Jklm-4729-!!", "letter_run"),
        ("ABCDEFGHIJ12", "letter_run"),
        ("1qaz@WSX3edc", "keyboard_walk"),  # keyboard columns (finding H N-3)
        ("Zaq1@wsx3edc", "keyboard_walk"),
        ("Aa123456!@#$", "keyboard_walk"),
        ("!QAZ2wsx#EDC", "keyboard_walk"),
        ("Hbq-7wtz!Ke", "length"),  # 11 characters
        ("90#%~*8&6^2(", "classes"),  # no letters at all (2 classes)
        ("hbqmwtrzkexv", "classes"),  # 1 class (finding G N5: was hidden by the letter run rule)
        ("HBQMWTRZKE12", "classes"),  # 2 classes
        ("aaaaaaaQb1!z", "repeated"),  # 7 of 12 characters are "a"
        # Round 5 (Owner decision 2026-12-18): these pass every other rule (as before, for every role) but have fewer
        # than 16 characters, so as an administrator password they are refused as admin_min_length. The other roles
        # still accept them (tests/unit/test_admin_password_rule_round5.py).
        ("Hbqmwtrzke1!", "admin_min_length"),
        ("hbqmwtrzke1!", "admin_min_length"),
        ("a7aQa!aZa%aK", "admin_min_length"),  # was "aaaaaaBc1!xy" (now refused as guessable)
        ("Ab-9!2-7#5$8", "admin_min_length"),  # two letters in order are not a run (a run is at least 3)
        ("aBcD-4567-wXyZ", "keyboard_walk"),  # alphabet steps count as a walk, the letters alone are not a run
        ("Kx9 Qm2 Lp7 Zr", "admin_min_length"),  # spaces are not keys of the walk table (14 characters)
        ("Vq9-Zk-Hunter-77", None),
        ("Tr4il-Mix-Orbit-91", None),
        (SECURE_ADMIN_PASSWORD, None),
    ],
)
def test_admin_password_rule_that_refuses_each_value(password, issue):
    assert config.admin_password_issue(password) == issue
    problems = _problems_for(default_admin_password=password)
    if issue is None:
        assert problems == []
    else:
        assert problems == [config._ADMIN_PASSWORD_MESSAGES[issue]]


@pytest.mark.parametrize(
    ("secret", "issue"),
    [
        ("ＲＥＰＬＡＣＥ－ＷＩＴＨ－ＳＴＲＯＮＧ－ＳＥＣＲＥＴ", "example_exact"),  # fullwidth (finding G N4)
        ("replace-with-strong-secret-Kq8vX2mPz7Lw4", "example"),
        ("r3pl4ce-w1th-str0ng-s3cr3t-Kq8vX2mPz7Lw4", "example"),  # look-alikes (findings G N4, H Info)
        ("replace-with-strong-secrat-Kq8vX2mPz7Lw4", "example"),  # one character changed
        ("abcdefghijklmnopqrstuvwxyz0123456789", "sequential"),
        ("abcdefgh" * 4 + "Q", "sequential"),
        ("secret" * 5 + "XYZ", "common_word"),  # finding G N4
        ("changeme" * 4 + "!", "common_word"),
        ("qwertyuiopasdfghjkl-1234567890", "keyboard_walk"),
        ("1qaz2wsx3edc4rfv5tgb6yhn7ujm8ik,9ol.", "keyboard_walk"),
        ("Zr4-Kx9-tmb", "length"),
        ("x", "length"),
        ("#[?%~}=(&]", "length"),  # no letters at all
        ("#%^&*()_+=~", "keyboard_walk"),  # shifted 3 to = on the number row
        ("Kx9-Qm2_Lp7!Zr4", "length"),
        ("q9kwzzqkkkz!9##kq!!99#q#k9qk#w#9#9qq99w#", "distinct"),  # 40 characters, 7 distinct (finding G N5)
        ("abcdefg" * 5, "sequential"),
        ("a" * 17 + "Kx9Qm2Lp7Zr4Wn5T", "repeated"),
        ("Kx9-Qm2_Lp7!Zr4" * 3, "period"),
        ("Kx9Qm2Lp" * 4 + "Z", None),
        ("a" * 16 + "Kx9Qm2Lp7Zr4Wn5T", None),
        (SECURE_JWT, None),
    ],
)
def test_jwt_secret_rule_that_refuses_each_value(secret, issue):
    assert config.jwt_secret_issue(secret) == issue
    problems = _problems_for(jwt_secret_key=secret)
    if issue is None:
        assert problems == []
    else:
        assert problems == [config._JWT_SECRET_MESSAGES[issue]]


@pytest.mark.parametrize(
    ("key", "issue"),
    [
        (DEFAULT_MASTER_ENCRYPTION_KEY, "example"),
        ("not-a-valid-key", "format"),
        (_fernet_key_from(bytes(range(7)) * 4 + bytes(range(4))), "distinct"),
        (_fernet_key_from(b"0123456789abcdef" * 2), "text"),  # base64 of typed text (finding G N4)
        (_fernet_key_from(bytes(range(32, 64))), "text"),
        (_fernet_key_from(bytes(range(0, 16, 2)) * 4), None),
        (_fernet_key_from(bytes(range(8)) * 4), "sequential"),
        (_fernet_key_from(bytes(range(32))), "sequential"),  # audit round 5, I-5
        (_fernet_key_from(b"0123456789abcdef" * 2), "text"),
        (_fernet_key_from(b"0123456789abcdef0123456789abcde\x00"), "text"),  # a NUL byte added (I-5)
        (SECURE_MASTER_KEY, None),
    ],
)
def test_master_key_rule_that_refuses_each_value(key, issue):
    assert config.master_key_issue(key) == issue
    problems = _problems_for(master_encryption_key=key)
    if issue is None:
        assert problems == []
    else:
        assert problems == [config._MASTER_KEY_MESSAGES[issue]]


def test_generated_master_keys_are_never_text():
    for _ in range(2000):
        assert config.master_key_issue(Fernet.generate_key().decode("ascii")) is None


@pytest.mark.parametrize(
    ("password", "issue"),
    [
        ("ｌｌｍ＿ｆｉｎｏｐｓ­­", "length"),  # SASLprep form is "llm_finops" (finding G N2)
        ("ｌｌｍ＿ｆｉｎｏｐｓ-prod", "example"),
        ("L1m-F1n0ps-2026x", "example"),  # look-alikes
        ("llm_fimops_2026", "example"),  # one character changed
        ("P0stgr3s!2026", "common_word"),
        ("ＰＡＳＳＷＯＲＤ２０２４！", "common_word"),
        ("Qwer-9!2-7#5-8", "letter_run"),
        ("1qaz@WSX3edc", "keyboard_walk"),
        ("Zaq1@wsx3edc", "keyboard_walk"),
        ("Xq7-pL2_mZ9w", None),
        ("changeme2026x", "near_common_word"),
        ("Changeme-73!91#xyzq", None),  # was "Changeme2026xyzq" (now refused as guessable)
    ],
)
def test_database_password_rule_that_refuses_each_value(password, issue):
    assert config.database_password_issue(password) == issue
    problems = _problems_for(database_url=_db_url(urllib.parse.quote(password, safe="")))
    if issue is None:
        assert problems == []
    else:
        assert len(problems) == 1 and problems[0].startswith("DATABASE_URL uses an empty, short")


def test_random_strong_passwords_are_rarely_refused():
    """Random passwords from all printable characters: the new rules must not refuse them (the class rule may,
    when a short random value happens to miss classes; it is not under test here)."""
    rng = random.Random(20261212)
    alphabet = string.ascii_letters + string.digits + string.punctuation
    refused = 0
    for _ in range(5000):
        value = "".join(rng.choice(alphabet) for _ in range(16))
        if config.admin_password_issue(value) not in (None, "classes") or config.database_password_issue(value):
            refused += 1
    assert refused <= 2  # measured: 0 of 5000 with this seed; the keyboard walk rule refuses about 1 in 100000


# DATABASE_URL: the password libpq finally uses must be the password that was checked (findings H N-1, G N1).
WHITESPACE_AND_CONTROL = [" ", "\t", "\n", "\r", "\v", "\f", "\x00", "\x1f"]


def _key_variants(name: str) -> list[str]:
    variants = [name.upper(), name.title()]
    for ch in WHITESPACE_AND_CONTROL:
        variants += [ch + name, name + ch, ch + name + ch]
    return variants


@pytest.mark.parametrize("name", sorted(config.DATABASE_URL_CREDENTIAL_PARAMS))
def test_database_url_credential_keys_with_spaces_or_control_characters_are_rejected(name):
    for key in _key_variants(name):
        for encoded in (urllib.parse.quote(key, safe=""), urllib.parse.quote_plus(key, safe="")):
            problems = _problems_for(database_url=f"{SECURE_DB_URL}?{encoded}=llm_finops")
            assert len(problems) == 1, (repr(key), problems)
            assert "must not set connection credentials as query parameters" in problems[0]
            assert "llm_finops" not in problems[0].replace("DATABASE_URL", "")


@pytest.mark.parametrize(
    "query",
    ["?+password=llm_finops", "?password%20=llm_finops", "?%0Bpassword=llm_finops", "?password =llm_finops",
     "? password=llm_finops", "?%09passfile=/tmp/x", "?service%20=prod", "?%0Dservicefile=/tmp/x"],
)
def test_database_url_audit_round4_bypasses_are_rejected(query):
    problems = _problems_for(database_url=SECURE_DB_URL + query)
    assert len(problems) == 1 and "must not set connection credentials" in problems[0]


@pytest.mark.parametrize("query", ["?sslmode%20=require", "?ssl-mode=require", "?SSLMODE=require", "?sslmodé=x"])
def test_database_url_query_names_that_are_not_libpq_keywords_are_rejected(query):
    problems = _problems_for(database_url=SECURE_DB_URL + query)
    assert len(problems) == 1 and "plain lowercase libpq keywords" in problems[0]


@pytest.mark.parametrize(
    "database_url",
    [
        "postgresql+psycopg2://llm_finops:S3cure-db-pass@db:abc/llm_finops",  # port not a number (finding H N-5)
        "postgresql+psycopg2://llm_finops:S3cure-db-pass@db:99999999999/llm_finops",
        "postgresql+asyncpg://llm_finops:S3cure-db-pass@db:5432/llm_finops",  # the app only ships psycopg2
        "mysql://llm_finops:S3cure-db-pass@db:3306/llm_finops",
        "postgresql+psycopg2://llm_finops@db:5432/llm_finops",
        "not a url",
    ],
)
def test_unusable_database_urls_are_reported_without_a_traceback(database_url):
    problems = _problems_for(database_url=database_url)
    if "@db:abc/" in database_url or "@db:99999999999/" in database_url:
        # The message names the port (audit round 5, J N5).
        assert problems == ["DATABASE_URL has a port that is not a number from 1 to 65535."]
    else:
        assert problems == [config._INVALID_DATABASE_URL]


def _dsn_the_driver_sends(database_url: str, monkeypatch) -> dict[str, str]:
    """Open a connection the way the application does (SQLAlchemy engine, psycopg2) and catch the libpq
    connection string at the very last step, then let libpq parse it. No database is contacted."""
    import psycopg2
    from psycopg2.extensions import parse_dsn
    from sqlalchemy import create_engine
    from sqlalchemy.pool import NullPool

    captured: dict[str, str] = {}

    class _Stop(Exception):
        pass

    def fake_connect(dsn, *args, **kwargs):
        captured["dsn"] = dsn
        raise _Stop

    monkeypatch.setattr(psycopg2, "_connect", fake_connect)
    with pytest.raises(_Stop):
        create_engine(database_url, poolclass=NullPool).connect()
    return parse_dsn(captured["dsn"])


def test_oracle_every_accepted_database_url_sends_the_checked_password(monkeypatch):
    """Property test (finding H N-1): random DATABASE_URLs with credential keys hidden by case, spaces, control
    characters and percent-encoding, mixed with harmless parameters. For every URL the production check
    accepts, the password libpq receives is exactly the URL password, it is not weak, and no other credential
    source (passfile, service, servicefile) reaches libpq."""
    from sqlalchemy.engine import make_url

    rng = random.Random(4)
    strong = ["S3cure-db-pass-Qv7Lr4x", "Tr4il-Mix-Orbit-91", "Kx9-Qm2_Lp7!Zr4"]
    harmless = ["sslmode", "connect_timeout", "application_name", "options", "target_session_attrs"]
    decorations = WHITESPACE_AND_CONTROL + ["", "", ""]
    accepted = rejected = 0
    for _ in range(1500):
        params = []
        for _ in range(rng.randint(0, 3)):
            if rng.random() < 0.5:
                name = rng.choice(sorted(config.DATABASE_URL_CREDENTIAL_PARAMS))
                name = "".join(ch.upper() if rng.random() < 0.2 else ch for ch in name)
                name = rng.choice(decorations) + name + rng.choice(decorations)
            else:
                name = rng.choice(harmless)
            value = rng.choice(["llm_finops", "require", "10", "x y", "/tmp/pgpass", rng.choice(strong)])
            quote = rng.choice([urllib.parse.quote, urllib.parse.quote_plus])
            params.append(f"{quote(name, safe='')}={quote(value, safe='')}")
        password = urllib.parse.quote(rng.choice(strong), safe="")
        url = f"postgresql+psycopg2://llm_finops:{password}@db:5432/llm_finops"
        if params:
            url += "?" + "&".join(params)
        if _problems_for(database_url=url):
            rejected += 1
            continue
        accepted += 1
        sent = _dsn_the_driver_sends(url, monkeypatch)
        assert sent["password"] == make_url(url).password, url
        assert not config.is_weak_database_password(sent["password"]), url
        assert not set(sent) & {"passfile", "service", "servicefile"}, url
    assert accepted > 200 and rejected > 200  # both branches are exercised


@pytest.mark.parametrize(
    "database_url",
    [
        SECURE_DB_URL,
        SECURE_DB_URL + "?sslmode=require&connect_timeout=10",
        SECURE_DB_URL + "?host=/cloudsql/project:region:db",
        "postgresql://app:Tr4il-Mix-Orbit-91@db.internal:6543/finops?application_name=api",
        # A strong password with characters that must be percent-encoded in the URL (finding G N7, H N-2).
        "postgresql+psycopg2://llm_finops:" + urllib.parse.quote("Kx9%Qm@2/Lp#7:Zr4", safe="") + "@db:5432/x",
    ],
)
def test_accepted_database_url_sends_the_checked_password_to_libpq(database_url, monkeypatch):
    from sqlalchemy.engine import make_url

    assert _problems_for(database_url=database_url) == []
    assert _dsn_the_driver_sends(database_url, monkeypatch)["password"] == make_url(database_url).password


def test_init_db_alembic_config_keeps_a_percent_encoded_password(monkeypatch):
    """Finding G N7 / H N-2: "%" in DATABASE_URL made Alembic's ConfigParser fail and print the whole URL."""
    # Importing app.db reads the settings; since M1 slice S2 APP_ENV must be set (the fixture removed it).
    monkeypatch.setenv("APP_ENV", "development")
    from app.db import init_db as init_db_module

    database_url = "postgresql+psycopg2://llm_finops:" + urllib.parse.quote("Kx9%Qm@2/Lp", safe="") + "@db:5432/x"
    monkeypatch.setattr(init_db_module, "get_settings", lambda: SimpleNamespace(database_url=database_url))
    cfg = init_db_module._build_alembic_config()
    assert cfg.get_main_option("sqlalchemy.url") == database_url


def test_security_manager_never_derives_a_key_in_production(monkeypatch):
    """Finding G N6: SecurityManager passes allow_derived_key=False in production-like environments."""
    from app.core import security as security_module

    production = SimpleNamespace(master_encryption_key="not-a-valid-key", is_production_like=True, app_env="production")
    monkeypatch.setattr(security_module, "get_settings", lambda: production)
    with pytest.raises(InsecureConfigurationError):
        security_module.SecurityManager()

    development = SimpleNamespace(master_encryption_key="not-a-valid-key", is_production_like=False, app_env="development")
    monkeypatch.setattr(security_module, "get_settings", lambda: development)
    manager = security_module.SecurityManager()
    assert manager.master_cipher.decrypt(manager.master_cipher.encrypt(b"x")) == b"x"


@pytest.mark.parametrize(
    ("left", "right", "next_to_each_other"),
    [
        ("q", "1", True),  # diagonal: 1 is above q
        ("1", "q", True),
        ("q", "a", True),
        ("a", "z", True),
        ("a", "w", True),  # w is above and to the right of a
        ("z", "s", True),
        ("@", "w", True),  # "@" is the 2 key
        ("!", "@", True),
        ("b", "c", True),  # alphabet order, not neighbours on the keyboard
        ("5", "6", True),
        ("1", "a", False),  # two rows apart
        ("1", "z", False),
        ("q", "s", False),
        ("a", "x", False),
        ("a", "A", False),  # the same key
        ("a", "a", False),
        (" ", "a", False),  # not a key of the table
        ("é", "e", False),
    ],
)
def test_keyboard_neighbours(left, right, next_to_each_other):
    assert config._keys_next_to_each_other(left, right) is next_to_each_other


def test_keyboard_walk_share_of_empty_and_short_values():
    assert config.keyboard_walk_share("") == 0.0
    assert config.keyboard_walk_share("qw") == 0.0  # a stretch needs 3 keys
    assert config.keyboard_walk_share("qwe") == 1.0


def test_database_url_check_uses_the_parameters_libpq_will_use(monkeypatch):
    """The last DATABASE_URL check compares the URL password with what libpq will use. The name checks catch
    every known way to make them differ, so the parser is stubbed here to show this last check on its own."""
    real = config.effective_libpq_parameters

    def other_password(database_url):
        return {**real(database_url), "password": "llm_finops"}

    monkeypatch.setattr(config, "effective_libpq_parameters", other_password)
    assert _problems_for(database_url=SECURE_DB_URL) == [
        config._DATABASE_URL_CREDENTIAL_MESSAGE.format(names="password")
    ]

    monkeypatch.setattr(config, "effective_libpq_parameters", lambda url: {**real(url), "service": "prod"})
    assert _problems_for(database_url=SECURE_DB_URL) == [config._DATABASE_URL_CREDENTIAL_MESSAGE.format(names="service")]

    monkeypatch.setattr(config, "effective_libpq_parameters", lambda url: None)
    assert _problems_for(database_url=SECURE_DB_URL) == [config._INVALID_DATABASE_URL]


def test_effective_libpq_parameters_of_an_unusable_url_is_none():
    assert config.effective_libpq_parameters("not a url") is None
    assert config.effective_libpq_parameters("postgresql+psycopg2://u:p@db:abc/x") is None
    assert config.effective_libpq_parameters(SECURE_DB_URL)["password"] == "S3cure-db-pass-Qv7Lr4x"


# Repair cycle 5 (audit round 5, reviewers I and J on 236e2bd).
@pytest.mark.parametrize("password", ["1q2w3e4r!Q@W", "2w3e4r5t6y7u!X", "Aa123456789!", "1qaz2wsx!QAZ"])
def test_keyboard_walks_across_the_number_row_are_refused(password):
    """Audit I-1: the number row was one key off, so 1q2w3e4r was not seen as neighbouring keys."""
    assert config.is_keyboard_walk_password(password)
    assert config.admin_password_issue(password) is not None
    assert config.database_password_issue(password) is not None


def test_number_row_lines_up_with_the_letter_rows():
    for upper, lower in [("1", "q"), ("2", "q"), ("2", "w"), ("3", "w"), ("0", "p"), ("-", "p")]:
        assert config._keys_next_to_each_other(upper, lower), (upper, lower)
    for upper, lower in [("1", "w"), ("3", "q"), ("`", "1")]:
        assert not config._keys_next_to_each_other(upper, lower), (upper, lower)


@pytest.mark.parametrize(
    "password", ["Welcome@2026x", "Changeme2026!x", "Football!2026a", "P@ssw0rd123x", "Passwrd2026!!x"]
)
def test_common_word_with_a_few_letters_added_or_one_changed_is_refused(password):
    """Audit J N2 (was the open part of MS-D47 until repair cycle 5)."""
    assert config.admin_password_issue(password) == "near_common_word"
    assert config.database_password_issue(password) == "near_common_word"


@pytest.mark.parametrize(
    ("password", "admin_issue", "database_issue"),
    [
        ("Password!Password!", "repeated_block", "repeated_block"),
        ("Admin@Admin@123", "repeated_block", "repeated_block"),
        ("Aa1!Aa1!Aa1!", "repeated_block", "repeated_block"),
        ("Abcabcabc1!A", "repeated_block", "repeated_block"),
        ("postgrespostgres", "classes", "repeated_block"),  # audit I-2
        ("111111111111", "classes", "repeated"),  # audit I-2: the database password had no repetition rule
        ("aaaaaaaaaaaa", "classes", "repeated"),
        ("7#4!x9-7#4!x9-", "repeated_block", "repeated_block"),  # repeated, but too few letters to see it there
    ],
)
def test_repeated_blocks_are_refused(password, admin_issue, database_issue):
    """Audit J N2, I-2, I-4."""
    assert config.admin_password_issue(password) == admin_issue
    assert config.database_password_issue(password) == database_issue


def test_only_the_first_72_bytes_of_the_admin_password_count():
    """Audit I-3, J N3: bcrypt uses the first 72 bytes, so those bytes alone must be a strong password."""
    tail = "Kx9!mQ2#vL7pZr4"
    assert config.admin_password_issue("密" * 24 + tail) == "bcrypt_prefix"  # 72 bytes of one character
    assert config.admin_password_issue("a" * 72 + tail) == "bcrypt_prefix"
    assert config.bcrypt_effective_part("密" * 25) == "密" * 24  # a cut character is dropped
    long_strong = secrets.token_urlsafe(60) + "A1!"
    assert config.admin_password_issue(long_strong) is None
    problems = _problems_for(default_admin_password="a" * 72 + tail)
    assert problems == [config._ADMIN_PASSWORD_MESSAGES["bcrypt_prefix"]]


def test_jwt_secret_with_the_example_words_spread_out_is_refused():
    """Audit I-6."""
    for secret in ("replace-with-a-very-strong-secret-2026!", "Replace_With_Really_Strong_Secret_Kx9Qm2Lp7Zr4Wn"):
        assert config.jwt_secret_issue(secret) == "example", secret
    assert config.admin_password_issue("Change-This-New-Passw0rd-2026") == "example"
    assert config.jwt_secret_issue(secrets.token_urlsafe(48)) is None


def test_example_words_must_all_appear_in_order():
    assert config._has_example_words_in_order("replace with my strong secret", DEFAULT_JWT_SECRET_KEY)
    assert not config._has_example_words_in_order("secret strong with replace", DEFAULT_JWT_SECRET_KEY)
    assert not config._has_example_words_in_order("replace with strong", DEFAULT_JWT_SECRET_KEY)
    assert not config._has_example_words_in_order("anything", "single")
    # A one-word example is matched by containment only, never word by word.
    assert not config._has_example_words_in_order("my single word", "single")


def test_effective_libpq_parameters_of_an_out_of_range_port_is_none():
    assert config.effective_libpq_parameters("postgresql+psycopg2://u:p@db:99999999999/x") is None
    assert config.effective_libpq_parameters("postgresql+psycopg2://u:p@db:0/x") is None


def test_empty_database_url_password_has_the_invalid_url_message():
    """Audit I-7: an empty password is reported as a missing password, not as a query-parameter problem."""
    assert _problems_for(database_url="postgresql+psycopg2://llm_finops:@db:5432/llm_finops") == [
        config._INVALID_DATABASE_URL
    ]


def test_random_generated_secrets_are_not_refused_by_the_cycle_5_rules():
    rng = random.Random(5)
    alphabet = string.ascii_letters + string.digits + string.punctuation
    refused = sum(
        1
        for _ in range(5000)
        if config.admin_password_issue(value := "".join(rng.choice(alphabet) for _ in range(16)))
        in ("near_common_word", "repeated_block", "bcrypt_prefix")
        or config.database_password_issue(value) in ("near_common_word", "repeated", "repeated_block")
    )
    assert refused <= 2  # measured: about 1 in 10000 values (a near match of a long common word)
    for _ in range(2000):
        assert config.master_key_issue(Fernet.generate_key().decode("ascii")) is None
