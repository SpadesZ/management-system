# File Path: backend/app/core/config.py
# Timestamp: 2026-12-11T00:00:00+08:00
# Version: v0.2

import base64
import binascii
import logging
from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

logger = logging.getLogger(__name__)

# Environments where insecure defaults are tolerated (with warnings).
DEVELOPMENT_ENVS = frozenset({"development", "dev", "local", "test"})
# Environments that must pass every check in validate_runtime_settings().
PRODUCTION_ENVS = frozenset({"production", "prod", "staging"})

DEFAULT_JWT_SECRET_KEY = "replace-with-strong-secret"
DEFAULT_MASTER_ENCRYPTION_KEY = "replace-with-32-byte-urlsafe-base64-key"
DEFAULT_ADMIN_PASSWORD = "ChangeThisPassword!"
DEFAULT_DATABASE_PASSWORDS = frozenset({"llm_finops", "postgres", "password", "changeme"})

MIN_JWT_SECRET_LENGTH = 32
MIN_ADMIN_PASSWORD_LENGTH = 12


class InsecureConfigurationError(RuntimeError):
    """Raised when a production-like environment is started with unsafe settings."""

    def __init__(self, app_env: str, problems: list[str]) -> None:
        self.app_env = app_env
        self.problems = problems
        lines = "\n".join(f"  - {problem}" for problem in problems)
        super().__init__(f"Refusing to start with APP_ENV={app_env!r}. Fix these settings:\n{lines}")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = Field(default="llm-finops-v1_1")
    app_env: str = Field(default="development")
    debug: bool = Field(default=True)

    database_url: str = Field(default="postgresql+psycopg2://llm_finops:llm_finops@postgres:5432/llm_finops")
    redis_url: str = Field(default="redis://redis:6379/0")

    jwt_secret_key: str = Field(default=DEFAULT_JWT_SECRET_KEY)
    jwt_algorithm: str = Field(default="HS256")
    jwt_expire_minutes: int = Field(default=480)

    master_encryption_key: str = Field(default=DEFAULT_MASTER_ENCRYPTION_KEY)
    kms_key_id: str = Field(default="local-master-key")
    kms_key_version: int = Field(default=1)

    gateway_connect_timeout_seconds: int = Field(default=5)
    gateway_provider_timeout_seconds: int = Field(default=60)
    gateway_retry_max: int = Field(default=1)
    gateway_mock_provider: bool = Field(default=True)

    default_soft_limit_usd: float = Field(default=2000)
    default_hard_limit_usd: float = Field(default=3000)
    cost_currency: str = Field(default="USD")

    default_admin_email: str = Field(default="admin@example.com")
    default_admin_name: str = Field(default="System Admin")
    default_admin_password: str = Field(default=DEFAULT_ADMIN_PASSWORD)

    # Comma-separated list of browser origins allowed by CORS. "*" is rejected in production.
    cors_allowed_origins: str = Field(default="http://localhost:5173,http://127.0.0.1:5173")

    export_dir: str = Field(default="/app/exports")

    @property
    def normalized_env(self) -> str:
        return self.app_env.strip().lower()

    @property
    def is_production_like(self) -> bool:
        # Fail closed: anything that is not an explicit development environment is checked.
        return self.normalized_env not in DEVELOPMENT_ENVS

    @property
    def cors_origins(self) -> list[str]:
        return [origin.strip() for origin in self.cors_allowed_origins.split(",") if origin.strip()]


def is_valid_fernet_key(raw_key: str) -> bool:
    try:
        decoded = base64.urlsafe_b64decode(raw_key.encode("utf-8"))
    except (binascii.Error, ValueError):
        return False
    return len(decoded) == 32


def _database_password(database_url: str) -> str | None:
    try:
        return make_url(database_url).password
    except ArgumentError:
        return None


def find_insecure_settings(settings: Settings) -> list[str]:
    """Return one message per unsafe setting. Messages never contain secret values."""
    problems: list[str] = []
    env = settings.normalized_env

    if env not in DEVELOPMENT_ENVS and env not in PRODUCTION_ENVS:
        allowed = ", ".join(sorted(DEVELOPMENT_ENVS | PRODUCTION_ENVS))
        problems.append(f"APP_ENV is not a known environment; use one of: {allowed}.")

    if settings.debug:
        problems.append("DEBUG must be false.")

    jwt_secret = settings.jwt_secret_key
    if jwt_secret == DEFAULT_JWT_SECRET_KEY:
        problems.append("JWT_SECRET_KEY still has the example value; generate a random secret.")
    elif len(jwt_secret) < MIN_JWT_SECRET_LENGTH:
        problems.append(f"JWT_SECRET_KEY must be at least {MIN_JWT_SECRET_LENGTH} characters.")

    master_key = settings.master_encryption_key
    if master_key == DEFAULT_MASTER_ENCRYPTION_KEY:
        problems.append("MASTER_ENCRYPTION_KEY still has the example value; generate one with Fernet.generate_key().")
    elif not is_valid_fernet_key(master_key):
        problems.append("MASTER_ENCRYPTION_KEY must be a 32-byte url-safe base64 key (Fernet.generate_key()).")

    admin_password = settings.default_admin_password
    if admin_password == DEFAULT_ADMIN_PASSWORD:
        problems.append("DEFAULT_ADMIN_PASSWORD still has the example value.")
    elif len(admin_password) < MIN_ADMIN_PASSWORD_LENGTH:
        problems.append(f"DEFAULT_ADMIN_PASSWORD must be at least {MIN_ADMIN_PASSWORD_LENGTH} characters.")

    db_password = _database_password(settings.database_url)
    if db_password is None:
        problems.append("DATABASE_URL must be a valid URL that includes a password.")
    elif db_password == "" or db_password.lower() in DEFAULT_DATABASE_PASSWORDS:
        problems.append("DATABASE_URL uses an empty or well-known database password.")

    if "*" in settings.cors_origins:
        problems.append("CORS_ALLOWED_ORIGINS must list explicit origins, not '*'.")

    return problems


def validate_runtime_settings(settings: Settings) -> Settings:
    if not settings.is_production_like:
        if settings.jwt_secret_key == DEFAULT_JWT_SECRET_KEY or not is_valid_fernet_key(settings.master_encryption_key):
            logger.warning(
                "APP_ENV=%s is using example secrets. This is only acceptable for local development.",
                settings.app_env,
            )
        return settings

    problems = find_insecure_settings(settings)
    if problems:
        raise InsecureConfigurationError(settings.app_env, problems)
    return settings


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return validate_runtime_settings(Settings())
