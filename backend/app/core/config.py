# File Path: backend/app/core/config.py
# Timestamp: 2026-12-11T00:00:00+08:00
# Version: v0.4

import base64
import binascii
import logging
import re
import sys
from collections import Counter
from functools import lru_cache

from cryptography.fernet import Fernet
from pydantic import Field, ValidationError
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
DEFAULT_DATABASE_PASSWORD = "llm_finops"
# Very common base words. A password (admin or database) is rejected when, lowercased and with every digit
# and symbol removed, it is exactly one of these: "Password2024!", "Welcome#2026", "postgres_123" and
# "llm_finops2026" are all rejected, "MyPassword-is-long!7" is not. Kept short on purpose: it catches the
# obvious choices, it is not a dictionary check. Extend it only with words this project's docs or examples use.
COMMON_PASSWORD_BASE_WORDS = (
    "password",
    "admin",
    "changeme",
    "welcome",
    "qwerty",
    "letmein",
    "llm_finops",
    "postgres",
    "root",
    "secret",
)

MIN_JWT_SECRET_LENGTH = 32
MIN_JWT_DISTINCT_CHARS = 8
MIN_ADMIN_PASSWORD_LENGTH = 12
MIN_ADMIN_PASSWORD_CLASSES = 3
MIN_DATABASE_PASSWORD_LENGTH = 12
MIN_MASTER_KEY_DISTINCT_BYTES = 8
# A secret where one character makes up more than half of it is rejected (e.g. eleven "a" plus "1A!").
MAX_DOMINANT_CHAR_SHARE = 0.5
# A JWT secret whose smallest repeating block is at most half its length (e.g. "abcdefgh" * 4) is also
# rejected, see _smallest_period().
CORS_PRODUCTION_ORIGIN = re.compile(r"https://(?P<host>[^/:@\s]+)(?::(?P<port>[0-9]{1,5}))?")
# One DNS label: letters, digits and hyphens, 1-63 characters, no hyphen at either end.
HOST_LABEL = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?")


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
    # Only read for validation: the API connects with DATABASE_URL. Compose passes POSTGRES_PASSWORD to the
    # database container from the same .env, so a weak value there is rejected too when it is set.
    postgres_password: str | None = Field(default=None)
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


def _same_text(value: str, example: str) -> bool:
    """Example values are compared without case and surrounding whitespace."""
    return value.strip().casefold() == example.strip().casefold()


def _dominant_char_share(value: str) -> float:
    if not value:
        return 1.0
    return Counter(value).most_common(1)[0][1] / len(value)


def _fernet_key_bytes(raw_key: str) -> bytes | None:
    """Return the 32 key bytes if cryptography's Fernet accepts the key, else None."""
    try:
        Fernet(raw_key)
    except (ValueError, TypeError):
        return None
    cleaned = raw_key.strip()
    try:
        return base64.urlsafe_b64decode(cleaned + "=" * (-len(cleaned) % 4))
    except (binascii.Error, ValueError):
        return None


def is_valid_fernet_key(raw_key: str) -> bool:
    return _fernet_key_bytes(raw_key) is not None


def _database_password(database_url: str) -> str | None:
    try:
        return make_url(database_url).password
    except ArgumentError:
        return None


def _letters_only(value: str) -> str:
    """Lowercase letters of a value, with digits, symbols and whitespace removed."""
    return "".join(ch for ch in value.casefold() if ch.isalpha())


_COMMON_BASES = frozenset(_letters_only(word) for word in COMMON_PASSWORD_BASE_WORDS)


# Common look-alike substitutions ("P@ssw0rd", "S3cr3t"). Applied only to the part between the first and the
# last letter, so trailing digits and symbols ("2024!") stay ignored as before.
_LOOKALIKES = str.maketrans({"@": "a", "4": "a", "0": "o", "1": "i", "!": "i", "3": "e", "$": "s", "5": "s", "7": "t"})
# Runs of letters people type in order: the alphabet and keyboard rows ("Abcd1234!@#$", "Asdf-2026-xyz" is not).
_LETTER_RUNS = ("abcdefghijklmnopqrstuvwxyz", "qwertyuiop", "asdfghjkl", "zxcvbnm")
MIN_LETTER_RUN = 3


def _letter_core(value: str) -> str:
    """The value from its first to its last letter, with look-alike characters read as letters."""
    letters_at = [index for index, ch in enumerate(value) if ch.isalpha()]
    if not letters_at:
        return ""
    core = value[letters_at[0] : letters_at[-1] + 1].casefold().translate(_LOOKALIKES)
    return "".join(ch for ch in core if ch.isalpha())


def _is_letter_run(letters: str) -> bool:
    if len(letters) < MIN_LETTER_RUN:
        return False
    return any(letters in run or letters in run[::-1] for run in _LETTER_RUNS)


def is_common_base_word_password(password: str) -> bool:
    """True when the password is only a very common word plus digits and symbols (e.g. "Password2024!"),
    also when written with look-alike characters ("P@ssw0rd2024!"), or when its only letters are a run
    typed in order on the keyboard or in the alphabet ("Abcd1234!@#$", "Asdf1234!@#$")."""
    letters = _letters_only(password)
    if letters in _COMMON_BASES or _letter_core(password) in _COMMON_BASES:
        return True
    return _is_letter_run(letters)


def _contains_example(password: str, example: str) -> bool:
    """True when the password contains the example value, ignoring case, digits and symbols."""
    if example.casefold() in password.casefold():
        return True
    return _letters_only(example) in _letters_only(password)


def is_weak_database_password(password: str) -> bool:
    normalized = password.strip()
    if len(normalized) < MIN_DATABASE_PASSWORD_LENGTH:
        return True
    return is_common_base_word_password(normalized) or _contains_example(normalized, DEFAULT_DATABASE_PASSWORD)


def _smallest_period(value: str) -> int:
    """Length of the shortest block that repeats to form the value (a partial last repeat counts)."""
    prefix = [0] * len(value)
    for index in range(1, len(value)):
        length = prefix[index - 1]
        while length and value[index] != value[length]:
            length = prefix[length - 1]
        if value[index] == value[length]:
            length += 1
        prefix[index] = length
    return len(value) - (prefix[-1] if value else 0)


def _character_classes(value: str) -> int:
    return sum(
        (
            any(ch.islower() for ch in value),
            any(ch.isupper() for ch in value),
            any(ch.isdigit() for ch in value),
            any(not ch.isalnum() for ch in value),
        )
    )


def _admin_password_problem(password: str) -> str | None:
    if _same_text(password, DEFAULT_ADMIN_PASSWORD):
        return "DEFAULT_ADMIN_PASSWORD still has the example value."
    if _contains_example(password, DEFAULT_ADMIN_PASSWORD):
        return "DEFAULT_ADMIN_PASSWORD contains the example value; choose a new password."
    if is_common_base_word_password(password):
        return (
            "DEFAULT_ADMIN_PASSWORD is a very common word, or letters typed in keyboard or alphabet order, with only "
            "digits, symbols or look-alike characters added; choose a new password."
        )
    if (
        len(password) < MIN_ADMIN_PASSWORD_LENGTH
        or _character_classes(password) < MIN_ADMIN_PASSWORD_CLASSES
        or _dominant_char_share(password) > MAX_DOMINANT_CHAR_SHARE
    ):
        return (
            f"DEFAULT_ADMIN_PASSWORD must be at least {MIN_ADMIN_PASSWORD_LENGTH} characters, use at least "
            f"{MIN_ADMIN_PASSWORD_CLASSES} of: lowercase, uppercase, digits, symbols, and not be mostly one "
            "repeated character."
        )
    return None


# A JWT secret where more than half of the neighbouring character pairs are one step apart ("abcd...", "1234",
# "zyx") is rejected: it is typed, not random. Random url-safe secrets have almost no such pairs.
MAX_SEQUENTIAL_SHARE = 0.5


def _sequential_share(value: str) -> float:
    if len(value) < 2:
        return 0.0
    folded = value.casefold()
    steps = sum(1 for left, right in zip(folded, folded[1:]) if abs(ord(right) - ord(left)) == 1)
    return steps / (len(value) - 1)


def _jwt_secret_problem(secret: str) -> str | None:
    if _same_text(secret, DEFAULT_JWT_SECRET_KEY):
        return "JWT_SECRET_KEY still has the example value; generate a random secret."
    if _contains_example(secret, DEFAULT_JWT_SECRET_KEY):
        return "JWT_SECRET_KEY contains the example value; generate a random secret."
    if _sequential_share(secret) > MAX_SEQUENTIAL_SHARE:
        return (
            "JWT_SECRET_KEY is mostly characters in sequence (like abcdef or 123456); generate a random secret "
            "(for example: python -c \"import secrets; print(secrets.token_urlsafe(48))\")."
        )
    if (
        len(secret) < MIN_JWT_SECRET_LENGTH
        or len(set(secret)) < MIN_JWT_DISTINCT_CHARS
        or _dominant_char_share(secret) > MAX_DOMINANT_CHAR_SHARE
    ):
        return (
            f"JWT_SECRET_KEY must be at least {MIN_JWT_SECRET_LENGTH} random characters "
            "(for example: python -c \"import secrets; print(secrets.token_urlsafe(48))\")."
        )
    if _smallest_period(secret) * 2 <= len(secret):
        return (
            "JWT_SECRET_KEY is a short pattern repeated; generate a random secret "
            "(for example: python -c \"import secrets; print(secrets.token_urlsafe(48))\")."
        )
    return None


def _master_key_problem(raw_key: str) -> str | None:
    if _same_text(raw_key, DEFAULT_MASTER_ENCRYPTION_KEY):
        return "MASTER_ENCRYPTION_KEY still has the example value; generate one with Fernet.generate_key()."
    key_bytes = _fernet_key_bytes(raw_key)
    if key_bytes is None:
        return "MASTER_ENCRYPTION_KEY must be a 32-byte url-safe base64 key (Fernet.generate_key())."
    if len(set(key_bytes)) < MIN_MASTER_KEY_DISTINCT_BYTES:
        return "MASTER_ENCRYPTION_KEY is not random (too few distinct bytes); generate one with Fernet.generate_key()."
    return None


# libpq connection parameters that can supply or replace the password the driver actually uses. SQLAlchemy
# passes DATABASE_URL query parameters straight to the driver, and they win over the password in the URL, so
# "user:Strong@host/db?password=llm_finops" would pass the password check yet connect with the weak password.
DATABASE_URL_CREDENTIAL_PARAMS = frozenset({"password", "passfile", "service", "servicefile"})


def _database_url_credential_params(database_url: str) -> list[str]:
    try:
        query = make_url(database_url).query
    except ArgumentError:
        return []
    return sorted({key.lower() for key in query} & DATABASE_URL_CREDENTIAL_PARAMS)


def _database_password_problems(settings: Settings) -> list[str]:
    problems: list[str] = []
    credential_params = _database_url_credential_params(settings.database_url)
    if credential_params:
        names = ", ".join(credential_params)
        problems.append(
            f"DATABASE_URL must not set connection credentials as query parameters ({names}); "
            "put the password in the URL itself (user:password@host) so it can be checked."
        )
        return problems + _postgres_password_problems(settings)
    db_password = _database_password(settings.database_url)
    if db_password is None:
        problems.append("DATABASE_URL must be a valid URL that includes a password.")
    elif is_weak_database_password(db_password):
        problems.append(
            f"DATABASE_URL uses an empty, short (under {MIN_DATABASE_PASSWORD_LENGTH} characters) "
            "or well-known database password (a common word with digits or symbols, or the example value)."
        )
    return problems + _postgres_password_problems(settings)


def _postgres_password_problems(settings: Settings) -> list[str]:
    if settings.postgres_password is not None and is_weak_database_password(settings.postgres_password):
        return [f"POSTGRES_PASSWORD is empty, short (under {MIN_DATABASE_PASSWORD_LENGTH} characters) or well-known."]
    return []


def _valid_host(host: str) -> bool:
    """Every dot-separated label is a valid DNS label (no empty labels, so "." and ".." are rejected)."""
    return len(host) <= 253 and all(HOST_LABEL.fullmatch(label) for label in host.split("."))


def _cors_problem(origins: list[str]) -> str | None:
    for origin in origins:
        match = CORS_PRODUCTION_ORIGIN.fullmatch(origin)
        if (
            match is None
            or not _valid_host(match.group("host"))
            or (match.group("port") and int(match.group("port")) > 65535)
        ):
            return (
                "CORS_ALLOWED_ORIGINS must list explicit origins of the form https://host[:port] with a valid "
                "host name; '*', 'null', wildcards, paths and plain http are not allowed."
            )
    return None


def find_insecure_settings(settings: Settings) -> list[str]:
    """Return one message per unsafe setting. Messages name settings and never contain their values."""
    problems: list[str] = []
    env = settings.normalized_env

    if env not in DEVELOPMENT_ENVS and env not in PRODUCTION_ENVS:
        allowed = ", ".join(sorted(DEVELOPMENT_ENVS | PRODUCTION_ENVS))
        problems.append(f"APP_ENV is not a known environment; use one of: {allowed}.")

    if settings.debug:
        problems.append("DEBUG must be false.")

    for problem in (
        _jwt_secret_problem(settings.jwt_secret_key),
        _master_key_problem(settings.master_encryption_key),
        _admin_password_problem(settings.default_admin_password),
    ):
        if problem:
            problems.append(problem)

    problems.extend(_database_password_problems(settings))

    cors_problem = _cors_problem(settings.cors_origins)
    if cors_problem:
        problems.append(cors_problem)

    return problems


def validate_runtime_settings(settings: Settings) -> Settings:
    if "app_env" not in settings.model_fields_set:
        # APP_ENV came from neither the environment, .env nor an argument (known defect MS-D37). Development
        # stays the default so local runs and CI keep working, but say loudly that no check ran. The backend
        # container image sets APP_ENV=production, so an image started without APP_ENV is checked.
        logger.warning(
            "APP_ENV is not set; using the default 'development', which skips the production checks of "
            "secrets, DEBUG, database password and CORS. Set APP_ENV explicitly (production or staging for "
            "any deployment; development, dev, local or test only on a developer machine or in CI)."
        )
    if not settings.is_production_like:
        if _same_text(settings.jwt_secret_key, DEFAULT_JWT_SECRET_KEY) or not is_valid_fernet_key(
            settings.master_encryption_key
        ):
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


def load_settings_or_exit() -> Settings:
    """Entry-point guard: on unsafe production settings print only the explanation and exit with code 1.

    Used before anything else is imported by the API (app/main.py), the worker and Alembic, so a refused
    start shows the list of settings to fix instead of a Python traceback.
    """
    try:
        return get_settings()
    except InsecureConfigurationError as exc:
        print(str(exc), file=sys.stderr, flush=True)
        raise SystemExit(1) from None
    except ValidationError as exc:
        # A value of the wrong format (e.g. DEBUG=' true'): name the settings and the kind of error, never the
        # value, and exit like an unsafe setting instead of printing a traceback.
        lines = sorted(
            {
                f"  - {'.'.join(str(part) for part in error['loc']).upper() or 'SETTINGS'} ({error['type']})"
                for error in exc.errors()
            }
        )
        print(
            "Refusing to start: invalid format for these settings (values not shown):\n" + "\n".join(lines),
            file=sys.stderr,
            flush=True,
        )
        raise SystemExit(1) from None
