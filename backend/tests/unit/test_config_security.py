# File Path: backend/tests/unit/test_config_security.py
# Timestamp: 2026-12-11T00:00:00+08:00
# Version: v0.1
# Regression tests for MS-D05, MS-D06 and MS-D12 (production configuration validation).

import logging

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

SECURE_JWT = "j" * 48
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
