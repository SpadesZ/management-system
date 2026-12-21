# File Path: backend/app/core/config.py
# Timestamp: 2026-12-21T12:00:00+08:00
# Version: v0.11

import base64
import gzip
import hashlib
import binascii
import logging
import math
import re
import sys
import unicodedata
from collections import Counter
from functools import lru_cache
from pathlib import Path

from cryptography.fernet import Fernet
from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from app.core.password_characters import (
    DEFAULT_IGNORABLE,
    OTHER_BLANK,
    SASLPREP_MAPPED_TO_NOTHING,
    character_count,
    refused_character,
)
from app.core.password_characters import _build_set as _build_char_set

logger = logging.getLogger(__name__)

# Environments where insecure defaults are tolerated (with warnings).
DEVELOPMENT_ENVS = frozenset({"development", "dev", "local", "test"})
# Environments that must pass every check in validate_runtime_settings().
PRODUCTION_ENVS = frozenset({"production", "prod", "staging"})

# M1 follow-up (MS-D131, auditor W M-2; SAI-MS v1.2.0-rc.3 appendix P P6.10: "ms_migrator: only in the migration
# job; it does not connect outside migrations"). Which process reads the settings. The migration job (python -m
# app.migrate), Alembic, the tenant backfill and the CLI are "migrator" processes and get DATABASE_URL, the login that
# owns the tables. The API, the worker and the partition maintenance job are runtime processes: they connect with
# their own runtime login only (APP_DATABASE_URL, WORKER_DATABASE_URL, MAINTENANCE_DATABASE_URL), never migrate,
# and outside development refuse to start when they are given the migrator's credentials (DATABASE_URL or
# POSTGRES_PASSWORD). Each entry point declares its kind before the settings are read (load_settings_or_exit).
PROCESS_MIGRATOR = "migrator"
RUNTIME_URL_SETTINGS = {
    "api": ("APP_DATABASE_URL", "app_database_url"),
    "worker": ("WORKER_DATABASE_URL", "worker_database_url"),
    "maintenance": ("MAINTENANCE_DATABASE_URL", "maintenance_database_url"),
}
_process_kind = PROCESS_MIGRATOR


def declare_process(kind: str) -> None:
    """Say which process this is (PROCESS_MIGRATOR or a key of RUNTIME_URL_SETTINGS) before get_settings()."""
    global _process_kind
    if kind != PROCESS_MIGRATOR and kind not in RUNTIME_URL_SETTINGS:
        raise ValueError(f"unknown process kind {kind!r}")
    _process_kind = kind
    get_settings.cache_clear()


def process_kind() -> str:
    return _process_kind


def is_runtime_process() -> bool:
    return _process_kind in RUNTIME_URL_SETTINGS

DEFAULT_JWT_SECRET_KEY = "replace-with-strong-secret"
DEFAULT_MASTER_ENCRYPTION_KEY = "replace-with-32-byte-urlsafe-base64-key"
DEFAULT_ADMIN_PASSWORD = "ChangeThisPassword!"
DEFAULT_DATABASE_PASSWORD = "llm_finops"
# Very common base words. A password (admin or database) is rejected when, lowercased and with every digit
# and symbol removed, it is exactly one of these: "Password2024!", "Welcome#2026", "postgres_123" and
# "llm_finops2026" are all rejected; a list word inside a much longer passphrase is not. Kept short on purpose: it catches the
# obvious choices, it is not a dictionary check (a full blocklist of leaked passwords is planned for M1, see
# MS-D47). The words are this project's own examples and the most frequent words of public lists of leaked
# passwords.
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
    # Repair cycle 4 (audit H N-3): further very frequent words of leaked-password lists.
    "supersecret",
    "iloveyou",
    "monkey",
    "dragon",
    "sunshine",
    "princess",
    "football",
    "baseball",
    "master",
    "shadow",
    "superman",
    "trustno",
)

# Lifetime of an access token in a production-like environment (round 2, M-N7): positive and at most one day.
# Development keeps accepting any value.
MIN_JWT_EXPIRE_MINUTES = 1
MAX_JWT_EXPIRE_MINUTES = 1440
MIN_JWT_SECRET_LENGTH = 32
MIN_JWT_DISTINCT_CHARS = 8
MIN_ADMIN_PASSWORD_LENGTH = 12
MIN_ADMIN_PASSWORD_CLASSES = 3
MIN_DATABASE_PASSWORD_LENGTH = 12
MIN_MASTER_KEY_DISTINCT_BYTES = 8
MIN_MASTER_KEY_TEXT_BYTES = 28
# A secret where one character makes up more than half of it is rejected (e.g. eleven "a" plus "1A!").
MAX_DOMINANT_CHAR_SHARE = 0.5
# A JWT secret whose smallest repeating block is at most half its length (e.g. "abcdefgh" * 4) is also
# rejected, see _smallest_period().
# M1 slice S2 (MS-D106): JWT_ALGORITHM outside development is one of these, written exactly so. The secret is
# shared, so only HMAC algorithms apply; "none" and asymmetric algorithms are refused.
ALLOWED_JWT_ALGORITHMS = ("HS256", "HS384", "HS512")
# M1 slice S2 (MS-D36): REDIS_URL outside development. redis-py also reads credentials from query parameters
# (?password=, ?username=), which would bypass the check of the URL password, so those are refused.
REDIS_URL_SCHEMES = ("redis", "rediss")
REDIS_URL_CREDENTIAL_PARAMS = frozenset({"password", "username"})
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

    # M1 S3/S4 (SAI-MS v1.2.0-rc.3 P6.10, MS-BE-010): runtime database logins, separate from DATABASE_URL (the
    # migrator, which owns the tables). APP_DATABASE_URL: the API and the CLI, a login that is ms_app or a member
    # of it; WORKER_DATABASE_URL: the worker, ms_worker. Production-like environments refuse to start without them
    # (app/db/runtime_roles.py); development falls back to DATABASE_URL with SET ROLE.
    app_database_url: str | None = Field(default=None)
    worker_database_url: str | None = Field(default=None)
    # M1 follow-up (MS-D131): the partition maintenance job (python -m app.maintenance), a login that is ms_maintenance
    # or a member of it (P6.10: only EXECUTE on the whitelisted maintenance functions).
    maintenance_database_url: str | None = Field(default=None)
    # P6.10 step 1: the default tenant's name comes from the deployment; its id is fixed (app/db/tenancy.py).
    default_tenant_name: str = Field(default="Default tenant")
    # The tenant this deployment serves (PX-14 option A: a self-hosted deployment is one tenant on one domain).
    deployment_tenant_id: str = Field(default="6d5f1c0e-3a1b-4c8e-9f00-000000000001")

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


# ---------------------------------------------------------------------------------------------------------------
# Canonical form of a secret before it is compared with example values and common words (repair cycle 4).
# PostgreSQL's SCRAM login runs SASLprep on the password (RFC 4013): characters such as the soft hyphen are
# removed and fullwidth letters become ASCII (NFKC), so "ｌｌｍ＿ｆｉｎｏｐｓ" with two soft hyphens logs in as
# "llm_finops". Every check below therefore looks at this canonical form, not only at the raw value.
# ---------------------------------------------------------------------------------------------------------------
# RFC 3454 table B.1 ("commonly mapped to nothing") as used by SASLprep: app.core.password_characters.
# Round 6 (M0 audit round 10, T10-2): characters that show nothing but are neither Cf nor in table B.1 (the Hangul
# fillers U+115F, U+1160, U+3164, U+FFA0 and the other Default_Ignorable code points, the Braille pattern blank
# U+2800) are removed as well, so "ChangeThis" + three U+3164 + "Password!" is read as the example value.
_INVISIBLE_FOR_COMPARISON = _build_char_set(DEFAULT_IGNORABLE, OTHER_BLANK) | SASLPREP_MAPPED_TO_NOTHING


def canonical_secret(value: str) -> str:
    """The value as SASLprep would see it: B.1, every Default_Ignorable code point, other invisible format characters
    and blank characters removed, non-ASCII spaces and line or paragraph separators read as a space, then NFKC. Used
    only to compare with example values and common words, never stored."""
    kept = []
    for ch in value:
        if ord(ch) in _INVISIBLE_FOR_COMPARISON or unicodedata.category(ch) == "Cf":
            continue
        kept.append(" " if ch != " " and unicodedata.category(ch) in ("Zs", "Zl", "Zp") else ch)
    return unicodedata.normalize("NFKC", "".join(kept))


def _letters_only(value: str) -> str:
    """Lowercase letters of a value, with digits, symbols and whitespace removed."""
    return "".join(ch for ch in canonical_secret(value).casefold() if ch.isalpha())


_COMMON_BASES = frozenset(_letters_only(word) for word in COMMON_PASSWORD_BASE_WORDS)


# Common look-alike substitutions ("P@ssw0rd", "S3cr3t"). For common words they are applied only to the part
# between the first and the last letter, so trailing digits and symbols ("2024!") stay ignored as before.
_LOOKALIKES = str.maketrans({"@": "a", "4": "a", "0": "o", "1": "i", "!": "i", "3": "e", "$": "s", "5": "s", "7": "t"})
# Runs of letters people type in order: the alphabet and keyboard rows ("Abcd1234!@#$", "Asdf-2026-xyz" is not).
_LETTER_RUNS = ("abcdefghijklmnopqrstuvwxyz", "qwertyuiop", "asdfghjkl", "zxcvbnm")
MIN_LETTER_RUN = 3


def _letter_core(value: str) -> str:
    """The value from its first to its last letter, with look-alike characters read as letters."""
    value = canonical_secret(value)
    letters_at = [index for index, ch in enumerate(value) if ch.isalpha()]
    if not letters_at:
        return ""
    core = value[letters_at[0] : letters_at[-1] + 1].casefold().translate(_LOOKALIKES)
    return "".join(ch for ch in core if ch.isalpha())


def _skeleton(value: str) -> str:
    """Letters of the whole value with every look-alike character read as a letter ("Ch@ngeTh1s" -> "changethis")."""
    translated = canonical_secret(value).casefold().translate(_LOOKALIKES)
    return "".join(ch for ch in translated if ch.isalpha())


def _is_letter_run(letters: str) -> bool:
    if len(letters) < MIN_LETTER_RUN:
        return False
    return any(letters in run or letters in run[::-1] for run in _LETTER_RUNS)


def is_common_base_word_password(password: str) -> bool:
    """True when the password is only a very common word plus digits and symbols (e.g. "Password2024!"),
    also when written with look-alike characters ("P@ssw0rd2024!") or fullwidth characters."""
    return _letters_only(password) in _COMMON_BASES or _letter_core(password) in _COMMON_BASES


# A common word with a few letters added or one letter changed ("Welcome@2026x", "P@ssw0rd123x") counts as the
# common word. Only words of at least MIN_NEAR_WORD_LENGTH letters are matched this way, so short random letter
# groups do not trigger it; any other common word outside the list needs a leaked-password list (MS-D47, M1).
MIN_NEAR_WORD_LENGTH = 5
MAX_EXTRA_LETTERS = 3


def is_near_common_word_password(password: str) -> bool:
    """True when the letters are a common word (look-alikes read as letters) with at most MAX_EXTRA_LETTERS
    letters added and at most one letter changed in the word."""
    for letters in {_letters_only(password), _skeleton(password), _letter_core(password)}:
        for word in _COMMON_BASES:
            if len(word) < MIN_NEAR_WORD_LENGTH or len(letters) - len(word) > MAX_EXTRA_LETTERS:
                continue
            if _edit_distance_to_closest_part(letters, word) <= 1:
                return True
    return False


# A value that is one block typed again ("Password!Password!", "Aa1!Aa1!Aa1!", "postgrespostgres"), or whose
# letters are ("Admin@Admin@123", "Abcabcabc1!A"), is refused.
MIN_REPEATED_LETTERS = 6


def is_repeated_block_password(password: str) -> bool:
    value = canonical_secret(password).casefold()
    if value and _smallest_period(value) * 2 <= len(value):
        return True
    letters = _letters_only(password)
    return len(letters) >= MIN_REPEATED_LETTERS and _smallest_period(letters) * 2 <= len(letters)


def is_letter_run_password(password: str) -> bool:
    """True when the only letters of the password are a run typed in order on the keyboard or in the alphabet
    ("Abcd1234!@#$", "Qwer-9!2-7#5")."""
    return _is_letter_run(_letters_only(password))


# Keyboard walks: a US keyboard, with each shifted symbol read as its key ("!" is "1", "@" is "2").
# The number row starts at "1" (the backquote key is left out) so that each row's keys line up with the two
# keys above them: q under 1 and 2, a under q and w, z under a and s (audit round 5, I-1).
_KEYBOARD_ROWS = ("1234567890-=", "qwertyuiop[]\\", "asdfghjkl;'", "zxcvbnm,./")
_SHIFTED = str.maketrans(dict(zip("~!@#$%^&*()_+{}|:\"<>?", "`1234567890-=[]\\;',./")))
_KEY_POSITION = {key: (row, col) for row, keys in enumerate(_KEYBOARD_ROWS) for col, key in enumerate(keys)}
# A password is a keyboard walk when at least this share of its characters are in stretches of 3 or more keys
# where each key is next to the previous one on the keyboard (also diagonally) or follows it in the alphabet or
# in digit order: "1qaz@WSX3edc", "Zaq1@wsx3edc" and "Aa123456!@#$" are walks, random passwords are not.
MIN_WALK_STRETCH = 3
MIN_WALK_SHARE = 0.8
# A long walk with a little added ("Aa123456789!") is a walk too.
LONG_WALK_STRETCH = 6
MIN_LONG_WALK_SHARE = 0.6


def _key_of(ch: str) -> str:
    """One character as its key: lowercased and shifted symbols read as their key. Always one character: "ß"
    case-folds to "ss" and "İ" lowercases to two characters, which made ord() fail with a TypeError (round 3, P8-3:
    a traceback at startup and HTTP 500 on registration); such a character is kept as it is (no key has it)."""
    for folded in (ch.casefold(), ch.lower()):
        if len(folded) == 1:
            return folded.translate(_SHIFTED)
    return ch


def _keys_next_to_each_other(left: str, right: str) -> bool:
    a, b = _key_of(left), _key_of(right)
    # A repeated key ("aa", "A" then "a") is not a walk: it fails every test below. Repetition has its own rule.
    if a.isalnum() and b.isalnum() and a.isascii() and b.isascii() and abs(ord(a) - ord(b)) == 1:
        return True
    if a not in _KEY_POSITION or b not in _KEY_POSITION:
        return False
    (row_a, col_a), (row_b, col_b) = _KEY_POSITION[a], _KEY_POSITION[b]
    if row_a == row_b:
        return abs(col_a - col_b) == 1
    if abs(row_a - row_b) != 1:
        return False
    upper_col, lower_col = (col_a, col_b) if row_a < row_b else (col_b, col_a)
    # Rows are staggered: a key touches the two keys above it at the same column and one column to the right.
    return lower_col in (upper_col - 1, upper_col)


def _walk_stretches(password: str) -> tuple[list[int], int]:
    """Lengths of the keyboard or sequence stretches of the value, and the value's length."""
    value = canonical_secret(password)
    stretches = []
    stretch = 1
    for left, right in zip(value, value[1:]):
        if _keys_next_to_each_other(left, right):
            stretch += 1
            continue
        stretches.append(stretch)
        stretch = 1
    stretches.append(stretch)
    return stretches, len(value)


def keyboard_walk_share(password: str) -> float:
    """Share of the characters that are in keyboard or sequence stretches of at least MIN_WALK_STRETCH keys."""
    stretches, length = _walk_stretches(password)
    if not length:
        return 0.0
    return sum(stretch for stretch in stretches if stretch >= MIN_WALK_STRETCH) / length


def is_keyboard_walk_password(password: str) -> bool:
    share = keyboard_walk_share(password)
    if share >= MIN_WALK_SHARE:
        return True
    stretches, _ = _walk_stretches(password)
    return share >= MIN_LONG_WALK_SHARE and max(stretches, default=0) >= LONG_WALK_STRETCH


def _edit_distance_to_closest_part(text: str, pattern: str) -> int:
    """Smallest number of single-character edits that turns some part of text into pattern."""
    previous = list(range(len(pattern) + 1))
    best = previous[-1]
    for ch in text:
        current = [0]
        for index, pattern_ch in enumerate(pattern, start=1):
            current.append(
                min(previous[index] + 1, current[index - 1] + 1, previous[index - 1] + (pattern_ch != ch))
            )
        best = min(best, current[-1])
        previous = current
    return best


def _allowed_edits(example_letters: str) -> int:
    # 1 edit for the 9 letters of "llm_finops", 2 for "changethispassword" and "replacewithstrongsecret".
    return max(1, len(example_letters) // 8)


_WORD_BOUNDARY = re.compile(r"(?<=[a-z])(?=[A-Z])")


def _words(value: str) -> list[str]:
    """The words of a value: split at anything that is not a letter (look-alikes read as letters) and at a
    lowercase-to-uppercase change ("ChangeThisPassword" -> change, this, password)."""
    spaced = _WORD_BOUNDARY.sub(" ", canonical_secret(value).translate(_LOOKALIKES))
    return [word.casefold() for word in re.split(r"[^a-zA-Z]+", spaced) if word]


def _same_word(word: str, example_word: str) -> bool:
    allowed = 1 if len(example_word) >= 5 else 0
    return abs(len(word) - len(example_word)) <= allowed and (
        _edit_distance_to_closest_part(word, example_word) <= allowed
    )


def _has_example_words_in_order(password: str, example: str) -> bool:
    """True when every word of the example appears in the password in the same order, with other words allowed
    between them ("replace-with-a-very-strong-secret-2026!")."""
    example_words = _words(example)
    if len(example_words) < 2:
        return False
    remaining = iter(_words(password))
    return all(any(_same_word(word, example_word) for word in remaining) for example_word in example_words)


def _contains_example(password: str, example: str) -> bool:
    """True when the password contains the example value, also without case, digits and symbols, written with
    look-alike or fullwidth characters, with one or two characters changed ("ChangeThisPassw0rd!",
    "Ch@ngeTh1sP@ssw0rd!", "ChangeThatPassword!"), or with other words put between its words."""
    example_letters = _letters_only(example)
    if example_letters in _letters_only(password):
        return True
    if _edit_distance_to_closest_part(_skeleton(password), example_letters) <= _allowed_edits(example_letters):
        return True
    return _has_example_words_in_order(password, example)


def database_password_issue(password: str, user_inputs: tuple[str, ...] | list[str] = ()) -> str | None:
    """Why a database password is weak (see _database_password_issue); an unexpected error in a rule refuses the
    password ("check_failed"), as for account passwords (round 3, P8-3)."""
    try:
        return _database_password_issue(password, user_inputs)
    except Exception as exc:  # noqa: BLE001 - fail closed
        logger.error("A database password check failed with %s; the password is refused.", type(exc).__name__)
        return "check_failed"


def _database_password_issue(password: str, user_inputs: tuple[str, ...] | list[str] = ()) -> str | None:
    """Why a database password is weak ("length", "example", "common_word", "near_common_word", "letter_run",
    "keyboard_walk", "repeated", "repeated_block", "guessable", "password_word", "breached", "context_words",
    "common_list_unavailable"), or None. The canonical form is checked because
    the server compares the SASLprep form. user_inputs (database user and name) are words the estimator counts
    as known to an attacker."""
    normalized = canonical_secret(password).strip()
    if len(normalized) < MIN_DATABASE_PASSWORD_LENGTH:
        return "length"
    if _contains_example(normalized, DEFAULT_DATABASE_PASSWORD):
        return "example"
    if is_common_base_word_password(normalized):
        return "common_word"
    if is_near_common_word_password(normalized):
        return "near_common_word"
    if is_letter_run_password(normalized):
        return "letter_run"
    if is_keyboard_walk_password(normalized):
        return "keyboard_walk"
    if _dominant_char_share(normalized) > MAX_DOMINANT_CHAR_SHARE:
        return "repeated"
    if is_repeated_block_password(normalized):
        return "repeated_block"
    if is_guessable_password(normalized, user_inputs):
        return "guessable"
    # Round 2: the same added rules as account passwords (other-language "password" words, the common-password
    # list, context words), with the database user, name and host as context. Round 3: other spellings and the
    # composition estimate, also as for account passwords.
    return _round2_issue(normalized, user_inputs) or _round3_issue(normalized, user_inputs, DEFAULT_DATABASE_PASSWORD)


def is_weak_database_password(password: str, user_inputs: tuple[str, ...] | list[str] = ()) -> bool:
    return database_password_issue(password, user_inputs) is not None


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


BCRYPT_MAX_BYTES = 72


def bcrypt_effective_part(password: str) -> str:
    """The part of the password bcrypt really uses: its first 72 UTF-8 bytes (a cut character is dropped)."""
    return password.encode("utf-8")[:BCRYPT_MAX_BYTES].decode("utf-8", errors="ignore")


# ---------------------------------------------------------------------------------------------------------------
# Strength estimate (root-cause fix RC-C, 2026-12-16). The rules above are a hand-grown list of examples, and each
# audit round found one more weak password they missed ("Batman-2026!", "Summer2026!!", MS-D47). zxcvbn (Dropbox's
# estimator, MIT, offline, pure Python) estimates how many guesses an attacker with common-password lists,
# dictionaries, names, dates, keyboard patterns and l33t substitutions needs. Every password that becomes effective
# (configuration, user create/update/register, reset) and every password used to log in in a production-like
# environment must need at least 10**12 guesses. The rules above stay in force; this is an extra rule, never a
# replacement. Measured: "Batman-2026!" 8.2, "Summer2026!!" 8.4, "Welcome@2026x" 8.7, "ChangeThisPassword!" 10.0,
# "admin123" 3.9 (refused); random 14- and 12-character values about 14 and 12 (accepted). Accepted values are never
# written in comments or documents, because a printed value is public (round 7, N7-6).
# ---------------------------------------------------------------------------------------------------------------
MIN_PASSWORD_GUESSES_LOG10 = 12.0
# Words an attacker knows about this deployment: product and repository names, and the public example values.
# The account's own email and name are added per account.
PRODUCT_USER_INPUTS = (
    "llm_finops",
    "llm-finops",
    "llmfinops",
    "finops",
    "llm-finops-v1_1",
    "tokenbutler",
    "TokenButler",
    "token butler",
    "management-system",
    "management",
    DEFAULT_ADMIN_PASSWORD,
    DEFAULT_DATABASE_PASSWORD,
    DEFAULT_JWT_SECRET_KEY,
    "admin@example.com",
    "System Admin",
)


# Words an attacker knows about every account of this deployment (round 2, M0 audit round 7, M-N1): the role names
# (the frozen copy of app.models.enums.RoleCode, checked by a unit test) and more product words. Each password is
# also checked with the account's own email and name, DEFAULT_ADMIN_EMAIL and DEFAULT_ADMIN_NAME.
EXAMPLE_VALUES = (DEFAULT_ADMIN_PASSWORD, DEFAULT_DATABASE_PASSWORD, DEFAULT_JWT_SECRET_KEY)
ROLE_CONTEXT_WORDS = ("ADMIN", "FINANCE", "MANAGER", "EMPLOYEE", "AUDITOR", "SECURITY", "administrator")
PRODUCT_CONTEXT_WORDS = (
    "llm", "finops", "token", "butler", "system", "platform", "gateway", "budget", "cost",
    # administration words: account names an attacker tries first on an admin console
    "root", "ops", "superuser", "sysadmin", "operator",
)
# Words shorter than this are not counted as context words by the context_words rule (too many random strings
# contain a two-letter word); zxcvbn still receives them.
MIN_CONTEXT_WORD_LENGTH = 3
_CONTEXT_PART = re.compile(r"[\W_]+")


def context_word_parts(value) -> list[str]:
    """The value and its parts: split at every character that is not a letter or digit (so an email splits at
    ".", "_", "-", "+" and "@", and its domain into labels) and at a lowercase-to-uppercase change."""
    text = str(value or "").strip()
    if not text:
        return []
    parts = [text]
    for piece in _CONTEXT_PART.split(text):
        if not piece:
            continue
        parts.append(piece)
        parts.extend(word for word in _WORD_BOUNDARY.sub(" ", piece).split(" ") if word and word != piece)
    return parts


def _multilingual_role_words() -> tuple[str, ...]:
    """Role and administration words beyond English (round 4, M0 audit round 9, Q9-2, R9-1): Chinese characters,
    pinyin and Zhuyin keystrokes ("ej03xu3m06" is 管理員), and other languages and keyboard layouts
    (app.core.password_multilingual). Known as a whole, like the example values."""
    from app.core.password_multilingual import multilingual_role_words

    return multilingual_role_words()


def _estimator_inputs(user_inputs) -> list[str]:
    """Every word an attacker is assumed to know: product names, role names (also in Chinese and other languages and
    keyboard layouts), the public example values, and each value of user_inputs (account email and name,
    DEFAULT_ADMIN_EMAIL, DEFAULT_ADMIN_NAME, database user and name) with all of its parts."""
    words: list[str] = []
    whole = set(EXAMPLE_VALUES) | set(_multilingual_role_words())
    for value in (
        *PRODUCT_USER_INPUTS, *ROLE_CONTEXT_WORDS, *PRODUCT_CONTEXT_WORDS, *_multilingual_role_words(),
        *(user_inputs or ()),
    ):
        # The example values are known as a whole; their parts are ordinary words ("this", "password") that the
        # common-word rules and the estimate already handle. Keystroke spellings are known as a whole too: their parts
        # ("3ej03xu3m06") are not words.
        words.extend([value] if value in whole else context_word_parts(value))
    seen: set[str] = set()
    unique = []
    for word in words:
        key = word.lower()
        if key not in seen:
            seen.add(key)
            unique.append(word)
    return unique


# ---------------------------------------------------------------------------------------------------------------
# Bounded estimate (round 2, N7-2). zxcvbn 4.5.0 enumerates every combination of l33t substitutions ("(", "{", "[",
# "<" for c; "4", "@" for a; ...) and runs the whole dictionary search once per combination: a crafted 72-byte
# password took about 1.9 s of CPU while holding the GIL, from the anonymous /auth/register. The estimator below
# (a) uses at most 8 substitution tables, which map every l33t character of the password at once (only "1", "|" and
# "7" stand for two letters, so 2**3 tables cover every reading of every character), (b) estimates at most the first
# MAX_ESTIMATED_CHARS characters (a prefix never needs more guesses than the whole), and (c) does not write the user
# inputs into zxcvbn's shared dictionaries (zxcvbn() does, which is not safe with concurrent requests). The l33t
# matcher is replaced in the zxcvbn module because its repeat matcher calls the module's own matchers; the pinned
# version (4.5.0) is checked by a unit test. Worst case measured: tests/unit/test_password_policy_round2.py.
# ---------------------------------------------------------------------------------------------------------------
MAX_ESTIMATED_CHARS = 72
MAX_L33T_TABLES = 8
_ZXCVBN_PATCHED = False


def _bounded_l33t_tables(subtable: dict) -> list[dict]:
    """At most MAX_L33T_TABLES substitution tables, each mapping every l33t character of the password to one letter."""
    readings: dict[str, list[str]] = {}
    for letter, l33t_chars in subtable.items():
        for l33t_char in l33t_chars:
            readings.setdefault(l33t_char, []).append(letter)
    tables: list[dict] = [{}]
    for l33t_char in sorted(readings):
        letters = sorted(set(readings[l33t_char]))
        tables = [{**table, l33t_char: letter} for table in tables for letter in letters][:MAX_L33T_TABLES]
    return [table for table in tables if table]


def _bounded_l33t_match(password, _ranked_dictionaries=None, _l33t_table=None):
    from zxcvbn import matching

    ranked = matching.RANKED_DICTIONARIES if _ranked_dictionaries is None else _ranked_dictionaries
    table = matching.L33T_TABLE if _l33t_table is None else _l33t_table
    matches = []
    for sub in _bounded_l33t_tables(matching.relevant_l33t_subtable(password, table)):
        subbed = matching.translate(password, sub)
        for match in matching.dictionary_match(subbed, ranked):
            token = password[match["i"] : match["j"] + 1]
            if token.lower() == match["matched_word"]:
                continue  # only matches that use a substitution
            match_sub = {l33t_char: letter for l33t_char, letter in sub.items() if l33t_char in token}
            match["l33t"] = True
            match["token"] = token
            match["sub"] = match_sub
            match["sub_display"] = ", ".join(f"{k} -> {v}" for k, v in match_sub.items())
            matches.append(match)
    return [match for match in matches if len(match["token"]) > 1]


def _zxcvbn_modules():
    global _ZXCVBN_PATCHED
    from zxcvbn import matching, scoring

    if not _ZXCVBN_PATCHED:
        matching.l33t_match = _bounded_l33t_match
        _ZXCVBN_PATCHED = True
    return matching, scoring


def password_guesses_log10(password: str, user_inputs=()) -> float:
    """zxcvbn's estimate (log10 of the number of guesses), with the product and role words, the example values and
    user_inputs (with their parts) as known words. The SASLprep canonical form is estimated, so fullwidth or
    invisible characters add no strength; only its first MAX_ESTIMATED_CHARS characters are estimated."""
    matching, scoring = _zxcvbn_modules()
    value = canonical_secret(password)[:MAX_ESTIMATED_CHARS]
    if not value:
        return 0.0
    ranked = dict(matching.RANKED_DICTIONARIES)
    ranked["user_inputs"] = matching.build_ranked_dict([word.lower() for word in _estimator_inputs(user_inputs)])
    result = scoring.most_guessable_match_sequence(value, matching.omnimatch(value, ranked))
    return float(result["guesses_log10"])


def is_guessable_password(password: str, user_inputs=()) -> bool:
    return password_guesses_log10(password, user_inputs) < MIN_PASSWORD_GUESSES_LOG10


# ---------------------------------------------------------------------------------------------------------------
# Rules added in round 2 (M0 audit round 7). They run after the estimate, so every earlier rule and the estimate
# keep their own reason; each one only refuses what the earlier rules let through.
# ---------------------------------------------------------------------------------------------------------------
def _fold_char(ch: str) -> str:
    """One character, lowercased and without accents, still one character (so positions stay aligned)."""
    lowered = ch.lower()
    if len(lowered) != 1:
        lowered = ch
    base = "".join(c for c in unicodedata.normalize("NFKD", lowered) if not unicodedata.combining(c))
    return base[0] if len(base) >= 1 else lowered


def _folded(value: str) -> str:
    return "".join(_fold_char(ch) for ch in value)


# 1. Context words (M-N1). zxcvbn multiplies the guesses of each part, so "System-Admin-2026" (DEFAULT_ADMIN_NAME
# plus a year) or "Alice-Chen-2026" (the account's own name) reach 10**12 although an attacker who knows the name
# needs only the separators and the year. Rule: when the password contains context words (the account email and
# name with their parts, DEFAULT_ADMIN_EMAIL and DEFAULT_ADMIN_NAME, role and product names, example values; at
# least MIN_CONTEXT_WORD_LENGTH letters; also with look-alike characters or without accents), the rest of the
# password, with those words taken out, must itself reach the 10**12 estimate. The words then add no strength.
def context_word_cover(password: str, user_inputs=()) -> tuple[str, int]:
    """The password with every context word taken out, and how many characters were taken out."""
    from app.core.password_forms import cover

    value = canonical_secret(password)[:MAX_ESTIMATED_CHARS]
    folded = _folded(value)
    read = folded.translate(_LOOKALIKES)
    forward = {_folded(word).lower() for word in _estimator_inputs(user_inputs) if len(word) >= MIN_CONTEXT_WORD_LENGTH}
    reversible = {word for word in forward if word.isalpha()}
    reversible |= {word.translate(_LOOKALIKES) for word in reversible}
    forward |= {word.translate(_LOOKALIKES) for word in forward}
    # Round 3 (P8-2): a context word written backwards ("nimdA-metsyS-2026" is DEFAULT_ADMIN_NAME reversed) is as
    # known to an attacker as the word itself; zxcvbn's reversed-word matching does not see the context words.
    # Keystroke words ("hk4g4", "ej03xu3m06": Zhuyin keys with tone digits) are not reversed: nobody types the keys of a
    # word backwards, and a short reversed keystroke word is found in random passwords by chance (round 4).
    words = sorted(forward | {word[::-1] for word in reversible}, key=len, reverse=True)
    # Round 4 (R9-2): words are found with separators inside too ("Ad-min-2026"), through the one normaliser
    # (app.core.password_forms.cover), in the text as typed (keystroke words such as "ej03xu3m06" keep their digits)
    # and with look-alike digits and symbols read as letters.
    covered = [a or b for a, b in zip(cover(folded, words, MIN_CONTEXT_WORD_LENGTH), cover(read, words, MIN_CONTEXT_WORD_LENGTH))]
    rest = "".join(ch for ch, hidden in zip(value, covered) if not hidden)
    return rest, sum(covered)


def is_context_word_password(password: str, user_inputs=()) -> bool:
    rest, removed = context_word_cover(password, user_inputs)
    return removed > 0 and password_guesses_log10(rest, user_inputs) < MIN_PASSWORD_GUESSES_LOG10


# 2. "Password" in other languages and scripts (N7-1). zxcvbn's dictionaries are English: "Password2026!!" is
# refused but "Пароль2026!!" and "Contraseña2026!" were estimated at 10**12 or more. Compared without case and
# accents; look-alike characters are read as letters for the Latin words.
#   - Words of 6 or more Latin letters, and every word in another script, are refused anywhere in the password.
#   - Shorter Latin words are refused when they are the only letters of the password ("Senha2026!!").
#   - Keyboard transliterations (typed on a US keyboard while another layout was meant) are refused anywhere:
#     "ji32k7au4a83" is "我的密碼" ("my password") on a Zhuyin keyboard and "au4a83" is "密碼"; "gfhjkm" is
#     "пароль" on a Russian keyboard; "qlalfqjsgh" is "비밀번호" on a Korean keyboard.
PASSWORD_WORDS_ANYWHERE = (
    # Latin script
    "contrasena", "contrasenya", "contrasinal", "passwort", "kennwort", "motdepasse", "wachtwoord", "parola",
    "jelszo", "salasana", "losenord", "adgangskode", "passord", "lykilord", "parool", "lozinka", "zaporka",
    "slaptazodis", "matkhau", "katasandi", "katalaluan", "pasahitza", "fjalekalimi", "parolla",
    # romanised
    "pasuwado", "pasuwaado", "wodemima", "bimilbeonho",
    # other scripts
    "пароль", "лозинка", "гасло", "парола", "κωδικος", "密碼", "密码", "口令", "パスワード", "비밀번호", "암호",
    "รหัสผ่าน", "סיסמה", "סיסמא", "كلمةالسر", "كلمةالمرور", "پسورد", "رمزعبور", "पासवर्ड",
    # keyboard transliterations
    "ji32k7au4a83", "au4a83", "gfhjkm", "qlalfqjsgh",
)
PASSWORD_WORDS_WHOLE = ("senha", "haslo", "heslo", "sifre", "parol", "sandi", "geslo", "mima", "amho", "parole")


def is_password_word_password(password: str) -> bool:
    value = _folded(canonical_secret(password))
    # Round 4 (R9-2): separators inside the word do not hide it ("Contra-seña"); the one normaliser removes them.
    from app.core.password_forms import squeeze

    compact = squeeze(value)
    letters = "".join(ch for ch in compact if ch.isalpha())
    read = "".join(ch for ch in compact.translate(_LOOKALIKES) if ch.isalpha())
    for word in PASSWORD_WORDS_ANYWHERE:
        if word in compact or (word.isascii() and word.isalpha() and word in read):
            return True
    return letters in PASSWORD_WORDS_WHOLE or read in PASSWORD_WORDS_WHOLE


# 3. Common and breached passwords (N7-1): an offline list of about a million passwords from public breach
# compilations (SecLists, MIT licence; source, commit and hashes in scripts/build_common_password_list.py). A password
# is refused when it is on the list, also without case, or with up to COMMON_LIST_MAX_DECORATION digits, symbols or
# spaces added before or after a listed value ("Contraseña2026!", "CorrectHorseBatteryStaple1"). The file is checked
# against its pinned SHA-256 when it is first read; a missing or altered file refuses every password (fail closed).
COMMON_PASSWORD_LIST = Path(__file__).resolve().parent / "data" / "common_passwords.txt.gz"
COMMON_PASSWORD_LIST_SHA256 = "1801c596fa83d91ac1561d006b6921c138bd96f89066be9c709a6fbc5ddf3041"
COMMON_LIST_MIN_CHARS = 4
COMMON_LIST_MAX_CHARS = 72
COMMON_LIST_MAX_DECORATION = 6
_common_list_blob: bytes | None = None


class CommonPasswordListError(RuntimeError):
    """The common-password list is missing or does not match its pinned SHA-256."""


def common_list_form(value: str) -> str:
    """The form in which the list stores and compares passwords: SASLprep canonical form, case-folded."""
    return canonical_secret(value).casefold()


def _common_list() -> bytes:
    global _common_list_blob
    if _common_list_blob is None:
        try:
            raw = COMMON_PASSWORD_LIST.read_bytes()
        except OSError as exc:
            raise CommonPasswordListError(f"the common-password list {COMMON_PASSWORD_LIST.name} is missing") from exc
        if hashlib.sha256(raw).hexdigest() != COMMON_PASSWORD_LIST_SHA256:
            raise CommonPasswordListError(
                f"the common-password list {COMMON_PASSWORD_LIST.name} does not match its pinned SHA-256"
            )
        _common_list_blob = b"\n" + gzip.decompress(raw)
    return _common_list_blob


def _on_common_list(form: str) -> bool:
    """Binary search in the sorted list (one entry per line, sorted by UTF-8 bytes); no index is kept in memory."""
    if not COMMON_LIST_MIN_CHARS <= len(form) <= COMMON_LIST_MAX_CHARS:
        return False
    key = form.encode("utf-8")
    blob = _common_list()
    low, high = 1, len(blob)  # blob[0] is a newline; every entry ends with a newline
    while low < high:
        middle = (low + high) // 2
        start = blob.rfind(b"\n", 0, middle) + 1
        if start < low:
            start = low
        end = blob.find(b"\n", start)
        entry = blob[start:end]
        if key == entry:
            return True
        if key < entry:
            high = start
        else:
            low = end + 1
    return False


def _undecorated_forms(form: str) -> set[str]:
    """The value, and the value with a run of at most COMMON_LIST_MAX_DECORATION characters that are not letters
    removed from its start, its end or both."""
    def strip_end(text: str) -> str:
        cut = len(text)
        while cut and not text[cut - 1].isalpha():
            cut -= 1
        return text[:cut] if len(text) - cut <= COMMON_LIST_MAX_DECORATION else text

    def strip_start(text: str) -> str:
        cut = 0
        while cut < len(text) and not text[cut].isalpha():
            cut += 1
        return text[cut:] if cut <= COMMON_LIST_MAX_DECORATION else text

    return {form, strip_end(form), strip_start(form), strip_start(strip_end(form))}


def is_common_list_password(password: str) -> bool:
    """On the breached list (round 4, R9-2): looked up under every key of the one normaliser
    (app.core.password_forms.lookup_keys: case-folded, without the separators and symbols inside, each also backwards),
    each with a few digits or symbols removed from its start or end. Before, separators were removed only at the start
    and the end: "Wo-ai-ni-5201314" (the listed "woaini5201314") and "Correct.Horse.Battery.Staple" were accepted."""
    from app.core.password_forms import lookup_keys

    return any(
        _on_common_list(form) for key in lookup_keys(common_list_form(password)) for form in _undecorated_forms(key)
    )


_common_list_size: int | None = None


def _common_list_rank(word: str) -> int:
    """A rank bound for a lowercase word on the breached list (the number of entries), or 0 when it is not listed."""
    global _common_list_size
    if not _on_common_list(word):
        return 0
    if _common_list_size is None:
        _common_list_size = _common_list().count(b"\n") - 1
    return _common_list_size


def _round2_issue(password: str, user_inputs=(), estimates: bool = True) -> str | None:
    if is_password_word_password(password):
        return "password_word"
    try:
        if is_common_list_password(password):
            return "breached"
    except CommonPasswordListError:
        return "common_list_unavailable"
    if estimates and is_context_word_password(password, user_inputs):
        return "context_words"
    return None


# ---------------------------------------------------------------------------------------------------------------
# Round 3 (M0 audit round 8: O8-2, P8-1, P8-2, P8-4). Two causes behind the round-8 findings (app.core.password_
# composition has the details): (1) every rule saw only the password as typed, so the same weak word with accents,
# with look-alike letters of another script or written backwards passed; (2) zxcvbn's estimate is inflated for
# passwords built from several common parts ("Default-Pass-2026"). The rules now run again on every other spelling
# of the password, the breached list is also checked backwards, and a second estimate for passwords built from
# common words, years, short numbers and separators must also reach 10**12 (rule "common_words").
# PASSWORD_POLICY_VERSION is recorded with every account password a production-like process sets
# (users.credential_policy_version, round 3, O8-1); raise it whenever the policy refuses more than before.
# ---------------------------------------------------------------------------------------------------------------
# round 5 (Owner decision 2026-12-18): administrator passwords have 16 characters or more; round 6: the characters are
# counted without blanks and without double counting, and unassigned, private-use and post-14.0 code points are refused.
PASSWORD_POLICY_VERSION = 6


def _composition_known_words(user_inputs=()) -> tuple[str, ...]:  # noqa: D401
    """Words the composition estimate treats as known (rank 1): the context words (with their parts, at least
    MIN_CONTEXT_WORD_LENGTH characters, also without accents) and "password" in other languages."""
    words = [word for word in _estimator_inputs(user_inputs) if len(word) >= MIN_CONTEXT_WORD_LENGTH]
    words += [_folded(word) for word in words]
    return tuple(words) + PASSWORD_WORDS_ANYWHERE + PASSWORD_WORDS_WHOLE


def _other_spelling_issue(form: str, user_inputs=(), example: str | None = None, bonus: float = 0.0) -> str | None:
    """The word rules, applied to another spelling of the password (app.core.password_forms.spellings). bonus is log10
    of the price of the reading (0 for accents and look-alike letters; 2 per l33t substitution and 2 for a Zhuyin or
    tone-number reading, as factors). The rules that find a word refuse every spelling as they refuse the password."""
    if example and _contains_example(form, example):
        return "example"
    if is_common_base_word_password(form):
        return "common_word"
    if is_near_common_word_password(form):
        return "near_common_word"
    # The two zxcvbn-based estimates (guessable, and the rest after the context words) are not used for a reading
    # (bonus > 0): a reading can shorten the text ("|<" is read as "k") and zxcvbn prices every unmatched character at
    # 10 guesses, so random 12- and 14-character passwords read as l33t or Zhuyin fell below 10**12 although the typed
    # text did not (round 4 measured 40 of 1000). Readings are priced by the composition estimate instead, which knows
    # the context words (as rank 1) and the price of the reading (_round3_issue).
    if bonus > 0:
        return _round2_issue(form, user_inputs, estimates=False)
    if is_guessable_password(form, user_inputs):
        return "guessable"
    return _round2_issue(form, user_inputs)


def _round3_issue(password: str, user_inputs=(), example: str | None = DEFAULT_ADMIN_PASSWORD) -> str | None:
    """Rounds 3 and 4: every other spelling of the password (app.core.password_forms.spellings: accents removed,
    look-alike letters of any script read as Latin, l33t read, Zhuyin keystrokes and tone numbers read as pinyin) goes
    through the word rules; every spelling is looked up in the breached list under every key of the one normaliser
    (with and without separators, forwards and backwards); and every spelling must reach 10**12 in the composition
    estimate, with the price of its reading added."""
    from app.core.password_composition import PasswordDataError, composition_guesses_log10
    from app.core.password_forms import spellings

    canonical = canonical_secret(password)[:MAX_ESTIMATED_CHARS]
    try:
        forms = spellings(canonical, password[: MAX_ESTIMATED_CHARS * 2])
        for form in forms[1:]:
            issue = _other_spelling_issue(form.text, user_inputs, example, math.log10(form.factor))
            if issue:
                return issue
        if any(is_common_list_password(form.text) for form in forms):
            return "breached"
        known = _composition_known_words(user_inputs)
        for form in forms:
            estimate = composition_guesses_log10(form.text, known, _common_list_rank) + math.log10(form.factor)
            if estimate < MIN_PASSWORD_GUESSES_LOG10:
                return "common_words"
    except (CommonPasswordListError, PasswordDataError):
        return "common_list_unavailable"
    return None


def _admin_password_rule(password: str) -> str | None:
    if _same_text(canonical_secret(password), DEFAULT_ADMIN_PASSWORD):
        return "example_exact"
    if _contains_example(password, DEFAULT_ADMIN_PASSWORD):
        return "example"
    if is_common_base_word_password(password):
        return "common_word"
    if is_near_common_word_password(password):
        return "near_common_word"
    if is_letter_run_password(password):
        return "letter_run"
    if is_keyboard_walk_password(password):
        return "keyboard_walk"
    if len(password) < MIN_ADMIN_PASSWORD_LENGTH:
        return "length"
    if _character_classes(password) < MIN_ADMIN_PASSWORD_CLASSES:
        return "classes"
    if _dominant_char_share(password) > MAX_DOMINANT_CHAR_SHARE:
        return "repeated"
    if is_repeated_block_password(password):
        return "repeated_block"
    return None


def invalid_password_characters(password: str) -> bool:
    """Round 4 (R9-5): a password must be text that can be stored and compared: no NUL, no other control character
    (C0, DEL, C1) and no lone surrogate (which cannot be encoded as UTF-8). Such a password is refused with a rule name
    instead of failing the request (HTTP 500) or reaching the hash function.

    Round 6 (M0 audit round 10, T10-3): also no unassigned code point (Cn, noncharacters included), no private-use
    code point (Co) and no code point assigned after Unicode 14.0 (app.core.password_characters.refused_character), for
    every role, so that the rules see the same characters with the same properties on every supported Python."""
    for char in password:
        code = ord(char)
        if code < 0x20 or 0x7F <= code <= 0x9F or 0xD800 <= code <= 0xDFFF:
            return True
        if refused_character(char):
            return True
    return False


# Owner decision of 2026-12-18 (round 5): an administrator password has at least 16 characters. This is the
# measurable rule for the frozen S1 item "default or too weak administrator password". It is added to every other
# rule (the estimates, the lists, the provenance check), never instead of one.
MIN_ADMIN_ROLE_PASSWORD_LENGTH = 16
ADMIN_ROLE_CODE = "ADMIN"
ADMIN_MIN_LENGTH_ISSUE = "admin_min_length"


def password_character_count(password: str) -> int:
    """How many characters the administrator length rule counts (round 5; definition replaced in round 6, M0 audit
    round 10, T10-1, T10-2, T10-4, S10-2).

    Counted on the part bcrypt uses (the first 72 UTF-8 bytes, bcrypt_effective_part), by
    app.core.password_characters.character_count: whitespace, blank and Default_Ignorable characters count as none;
    the rest is counted as extended grapheme clusters, conservatively (a mark never starts a character, a flag, an
    emoji ZWJ sequence, a Hangul syllable written in jamo and an Indic conjunct count once), on the password as typed,
    its NFC and its NFKC form, taking the smallest count and never more than the password's own counted code points.
    Round 5 counted code points of the NFC and NFKC forms, and a character that NFC decomposes into a base and spacing
    marks counted two or three times (U+1D164 counted 3)."""
    return character_count(bcrypt_effective_part(password))


def is_admin_role(role: str | None) -> bool:
    """True when the role value names the ADMIN role (the same lexical normal form as app.core.rbac)."""
    from app.core.rbac import normalize_role_code  # app.core.rbac imports app.models (cycle at import time)

    return normalize_role_code(role) == ADMIN_ROLE_CODE


def role_password_issue(password: str, role: str | None) -> str | None:
    """The one place for a rule that depends on the account's role (round 4 hook, rule added in round 5).

    ADMIN (Owner decision 2026-12-18): fewer than MIN_ADMIN_ROLE_PASSWORD_LENGTH characters, counted by
    password_character_count, is refused as "admin_min_length". Every call site passes the role of the account whose
    password is checked (create, update, role change, register, the reset-password CLI, the production login and
    DEFAULT_ADMIN_PASSWORD, which is checked for the seed admin's role), so the rule is here and nowhere else. Other
    roles have no extra rule."""
    if is_admin_role(role) and password_character_count(password) < MIN_ADMIN_ROLE_PASSWORD_LENGTH:
        return ADMIN_MIN_LENGTH_ISSUE
    return None


def password_policy_issue(password: str, user_inputs=(), role: str | None = None) -> str | None:
    """The one password policy (see _password_policy_issue). An unexpected error inside a rule refuses the password
    ("check_failed", fail closed) instead of failing the request or the start with a traceback (round 3, P8-3: a
    character that changes length when case-folded made a rule raise TypeError, HTTP 500 on registration). The error
    type is logged, never the password."""
    try:
        if invalid_password_characters(password):
            return "invalid_characters"
        return _password_policy_issue(password, user_inputs) or role_password_issue(password, role)
    except Exception as exc:  # noqa: BLE001 - fail closed; every rule is covered by tests that require no error
        logger.error("A password check failed with %s; the password is refused.", type(exc).__name__)
        return "check_failed"


def _password_policy_issue(password: str, user_inputs=()) -> str | None:
    """The one password policy (root-cause fix RC-B/RC-C): why a login password is refused, as one rule name, or
    None. Used for DEFAULT_ADMIN_PASSWORD, for every account password that is set (create, update, register,
    reset) and, in a production-like environment, for every password used to log in. user_inputs are the
    account's email and name.

    Round 2 (M0 audit round 7) added three rules after the estimate: "password_word" (the word "password" in other
    languages and scripts, and keyboard transliterations such as "ji32k7au4a83"), "breached" (the offline list of
    common and breached passwords, also with a few digits or symbols added) and "context_words" (with the context
    words taken out, the rest must still reach the estimate). "common_list_unavailable" means the list file is
    missing or altered; every password is refused then (fail closed).

    Passwords are stored with bcrypt, which uses only the first 72 bytes; a password whose first 72 bytes are weak
    is refused as "bcrypt_prefix", because those bytes alone log in (audit round 5, I-3, J N3).
    """
    effective = bcrypt_effective_part(password)
    issue = _admin_password_rule(effective)
    if issue is None and is_guessable_password(effective, user_inputs):
        issue = "guessable"
    if issue is None:
        issue = _round2_issue(effective, user_inputs)
    if issue is None:
        issue = _round3_issue(effective, user_inputs)
    if issue and effective != password:
        return "bcrypt_prefix"
    return issue




def admin_password_issue(password: str, user_inputs=()) -> str | None:
    """Why DEFAULT_ADMIN_PASSWORD (or any account password) is refused; the same rules as password_policy_issue,
    checked for the administrator role (the seed account's role)."""
    return password_policy_issue(password, user_inputs, role="ADMIN")


_ADMIN_PASSWORD_MESSAGES = {
    "example_exact": "DEFAULT_ADMIN_PASSWORD still has the example value.",
    "example": (
        "DEFAULT_ADMIN_PASSWORD contains the example value (also counted: look-alike or fullwidth characters, or "
        "one or two characters changed); choose a new password."
    ),
    "common_word": (
        "DEFAULT_ADMIN_PASSWORD is a very common word with only digits, symbols or look-alike characters added; "
        "choose a new password."
    ),
    "letter_run": (
        "DEFAULT_ADMIN_PASSWORD has only letters typed in keyboard or alphabet order (like abcd or qwer); choose "
        "a new password."
    ),
    "keyboard_walk": (
        "DEFAULT_ADMIN_PASSWORD is mostly neighbouring keys or characters in order (like 1qaz2wsx or 123456!@#); "
        "choose a new password."
    ),
    "length": f"DEFAULT_ADMIN_PASSWORD must be at least {MIN_ADMIN_PASSWORD_LENGTH} characters.",
    "classes": (
        f"DEFAULT_ADMIN_PASSWORD must use at least {MIN_ADMIN_PASSWORD_CLASSES} of: lowercase, uppercase, "
        "digits, symbols."
    ),
    "repeated": "DEFAULT_ADMIN_PASSWORD must not be mostly one repeated character.",
    "near_common_word": (
        "DEFAULT_ADMIN_PASSWORD is a very common word with a few letters added or one letter changed (like "
        "Welcome@2026x); choose a new password."
    ),
    "repeated_block": (
        "DEFAULT_ADMIN_PASSWORD repeats one short block (like Password!Password! or Aa1!Aa1!Aa1!); choose a new "
        "password."
    ),
    "bcrypt_prefix": (
        f"Only the first {BCRYPT_MAX_BYTES} bytes of DEFAULT_ADMIN_PASSWORD are used to log in (bcrypt), and those "
        "bytes alone are weak; choose a password whose start is strong."
    ),
    "guessable": (
        "DEFAULT_ADMIN_PASSWORD is easy to guess (the zxcvbn estimate is under 10^12 guesses: common words, names, "
        "dates, the account email or name, or the product name); choose a longer, random password."
    ),
    "password_word": (
        "DEFAULT_ADMIN_PASSWORD contains the word 'password' in another language or script, or typed on another "
        "keyboard layout (like Пароль, Contraseña or ji32k7au4a83); choose a new password."
    ),
    "breached": (
        "DEFAULT_ADMIN_PASSWORD is on the list of common and breached passwords (also counted: a few digits or "
        "symbols added before or after a listed value); choose a new password."
    ),
    "context_words": (
        "DEFAULT_ADMIN_PASSWORD is mostly words an attacker knows here (the account email or name, the admin name, "
        "role or product names, or example values) plus a few other characters; without those words the rest is "
        "easy to guess. Choose a longer, random password."
    ),
    "common_words": (
        "DEFAULT_ADMIN_PASSWORD is built only from common words, names, years, short numbers and separators (like "
        "two common words and a year); an attacker who combines such parts needs fewer than 10^12 guesses. Choose a "
        "longer, random password."
    ),
    "check_failed": (
        "DEFAULT_ADMIN_PASSWORD could not be checked (a password check failed; the error type is in the log); choose "
        "another password."
    ),
    "common_list_unavailable": (
        "DEFAULT_ADMIN_PASSWORD cannot be checked: a password data file shipped with the application is missing "
        "or altered (app/core/data/common_passwords.txt.gz, password_lexicon.txt.gz or confusables_latin.tsv); "
        "reinstall the application."
    ),
    "invalid_characters": (
        "DEFAULT_ADMIN_PASSWORD contains a control character (such as NUL), an unassigned or private-use Unicode "
        "character, or another invalid character; choose a new password."
    ),
    "admin_min_length": (
        f"DEFAULT_ADMIN_PASSWORD is an administrator password and must be at least {MIN_ADMIN_ROLE_PASSWORD_LENGTH} "
        "characters (a character is what is shown as one: spaces, invisible characters and combining marks do not "
        "count, and only the first 72 bytes are used); choose a longer password."
    ),
    "admin_rule_not_verified": (
        "DEFAULT_ADMIN_PASSWORD is not known to meet the administrator rule (at least "
        f"{MIN_ADMIN_ROLE_PASSWORD_LENGTH} characters): set a new password, or sign in once with a password that "
        "meets it."
    ),
}


def password_policy_message(issue: str, subject: str = "The password") -> str:
    """The message for a rule name, with the setting name replaced by subject (never contains the password)."""
    return _ADMIN_PASSWORD_MESSAGES[issue].replace("DEFAULT_ADMIN_PASSWORD", subject)


def _admin_password_problem(password: str, user_inputs=()) -> str | None:
    issue = admin_password_issue(password, user_inputs)
    return _ADMIN_PASSWORD_MESSAGES[issue] if issue else None


# A JWT secret where more than half of the neighbouring character pairs are one step apart ("abcd...", "1234",
# "zyx") is rejected: it is typed, not random. Random url-safe secrets have almost no such pairs.
MAX_SEQUENTIAL_SHARE = 0.5
# A JWT secret where common words make up at least half of the letters ("secret" * 5 + "XYZ") is rejected.
MAX_COMMON_WORD_SHARE = 0.5


def _sequential_share(value: str) -> float:
    if len(value) < 2:
        return 0.0
    folded = value.casefold()
    steps = sum(1 for left, right in zip(folded, folded[1:]) if abs(ord(right) - ord(left)) == 1)
    return steps / (len(value) - 1)


def _common_word_share(value: str) -> float:
    """Share of the letters (look-alikes read as letters) that are inside an occurrence of a common word."""
    letters = _skeleton(value)
    if not letters:
        return 0.0
    covered = [False] * len(letters)
    for word in _COMMON_BASES:
        start = letters.find(word)
        while start != -1:
            for index in range(start, start + len(word)):
                covered[index] = True
            start = letters.find(word, start + 1)
    return sum(covered) / len(letters)


_GENERATE_JWT = "(for example: python -c \"import secrets; print(secrets.token_urlsafe(48))\")"


def jwt_secret_issue(secret: str) -> str | None:
    """Why the JWT secret is refused, as one rule name, or None. Each rule has its own message."""
    if _same_text(canonical_secret(secret), DEFAULT_JWT_SECRET_KEY):
        return "example_exact"
    if _contains_example(secret, DEFAULT_JWT_SECRET_KEY):
        return "example"
    if _sequential_share(secret) > MAX_SEQUENTIAL_SHARE:
        return "sequential"
    if _common_word_share(secret) >= MAX_COMMON_WORD_SHARE:
        return "common_word"
    if is_keyboard_walk_password(secret):
        return "keyboard_walk"
    if len(secret) < MIN_JWT_SECRET_LENGTH:
        return "length"
    if len(set(secret)) < MIN_JWT_DISTINCT_CHARS:
        return "distinct"
    if _dominant_char_share(secret) > MAX_DOMINANT_CHAR_SHARE:
        return "repeated"
    if _smallest_period(secret) * 2 <= len(secret):
        return "period"
    return None


_JWT_SECRET_MESSAGES = {
    "example_exact": "JWT_SECRET_KEY still has the example value; generate a random secret.",
    "example": (
        "JWT_SECRET_KEY contains the example value (also counted: look-alike or fullwidth characters, or one or "
        "two characters changed); generate a random secret."
    ),
    "sequential": f"JWT_SECRET_KEY is mostly characters in sequence (like abcdef or 123456); generate a random secret {_GENERATE_JWT}.",
    "common_word": f"JWT_SECRET_KEY is mostly common words (like secret or changeme); generate a random secret {_GENERATE_JWT}.",
    "keyboard_walk": f"JWT_SECRET_KEY is mostly neighbouring keys (like qwerty or 1qaz2wsx); generate a random secret {_GENERATE_JWT}.",
    "length": f"JWT_SECRET_KEY must be at least {MIN_JWT_SECRET_LENGTH} random characters {_GENERATE_JWT}.",
    "distinct": f"JWT_SECRET_KEY uses fewer than {MIN_JWT_DISTINCT_CHARS} different characters; generate a random secret {_GENERATE_JWT}.",
    "repeated": f"JWT_SECRET_KEY is mostly one repeated character; generate a random secret {_GENERATE_JWT}.",
    "period": f"JWT_SECRET_KEY is a short pattern repeated; generate a random secret {_GENERATE_JWT}.",
}


def _jwt_secret_problem(secret: str) -> str | None:
    issue = jwt_secret_issue(secret)
    return _JWT_SECRET_MESSAGES[issue] if issue else None


def master_key_issue(raw_key: str) -> str | None:
    """Why the master key is refused ("example", "format", "distinct", "text"), or None."""
    if _same_text(raw_key, DEFAULT_MASTER_ENCRYPTION_KEY):
        return "example"
    key_bytes = _fernet_key_bytes(raw_key)
    if key_bytes is None:
        return "format"
    if len(set(key_bytes)) < MIN_MASTER_KEY_DISTINCT_BYTES:
        return "distinct"
    if sum(0x20 <= byte < 0x7F for byte in key_bytes) >= MIN_MASTER_KEY_TEXT_BYTES:
        # In 32 random bytes about 12 are printable ASCII; 28 or more happens with a chance below 1 in 10**9. A key
        # like this is the base64 of typed text ("0123456789abcdef" * 2, also with a NUL byte added), not a
        # generated key (audit round 5, I-5).
        return "text"
    steps = sum(1 for left, right in zip(key_bytes, key_bytes[1:]) if abs(right - left) == 1)
    if steps * 2 > len(key_bytes) - 1:
        # bytes(range(32)): neighbouring bytes one apart, like a counter.
        return "sequential"
    return None


_MASTER_KEY_MESSAGES = {
    "example": "MASTER_ENCRYPTION_KEY still has the example value; generate one with Fernet.generate_key().",
    "format": "MASTER_ENCRYPTION_KEY must be a 32-byte url-safe base64 key (Fernet.generate_key()).",
    "distinct": "MASTER_ENCRYPTION_KEY is not random (too few distinct bytes); generate one with Fernet.generate_key().",
    "text": "MASTER_ENCRYPTION_KEY is the encoding of typed text, not random bytes; generate one with Fernet.generate_key().",
    "sequential": "MASTER_ENCRYPTION_KEY is bytes counting up or down, not random bytes; generate one with Fernet.generate_key().",
}


def _master_key_problem(raw_key: str) -> str | None:
    issue = master_key_issue(raw_key)
    return _MASTER_KEY_MESSAGES[issue] if issue else None


# ---------------------------------------------------------------------------------------------------------------
# DATABASE_URL (repair cycles 3 and 4). SQLAlchemy passes DATABASE_URL query parameters to psycopg2, which joins
# them into a libpq connection string; libpq ignores spaces around a keyword and the last value of a keyword
# wins. So "user:Strong@host/db?+password=llm_finops" ("+" is a space) would pass a check of the URL password
# and still connect with the weak one. The check therefore builds the connection string exactly as the driver
# does, lets libpq parse it (psycopg2.extensions.parse_dsn), and checks the password libpq will really send.
# ---------------------------------------------------------------------------------------------------------------
# libpq connection parameters that can supply or replace the password the driver actually uses.
DATABASE_URL_CREDENTIAL_PARAMS = frozenset({"password", "passfile", "service", "servicefile"})
# libpq keywords are lowercase letters and underscores; any other query parameter name is refused.
DATABASE_URL_QUERY_KEY = re.compile(r"[a-z_]+")
_DATABASE_URL_DRIVERS = frozenset({"psycopg2"})


def _database_url_port_is_valid(database_url: str) -> bool:
    try:
        port = make_url(database_url).port  # make_url accepts any port text; reading it raises for a non-number
    except ValueError:
        return False
    except (ArgumentError, TypeError):
        return True  # not a URL at all; reported as an invalid URL, not as a port problem
    return port is None or 0 < port <= 65535


def _parse_database_url(database_url: str):
    """The SQLAlchemy URL, or None when it cannot be parsed (also a port that is not a number from 1 to 65535)."""
    if not _database_url_port_is_valid(database_url):
        return None
    try:
        return make_url(database_url)
    except (ArgumentError, ValueError, TypeError):
        return None


def _query_key_as_libpq_reads_it(key: str) -> str:
    """libpq skips whitespace around a keyword; control characters are dropped here too, to be safe."""
    return "".join(ch for ch in key if not ch.isspace() and unicodedata.category(ch) != "Cc").lower()


def _database_url_credential_params(url) -> list[str]:
    return sorted({_query_key_as_libpq_reads_it(key) for key in url.query} & DATABASE_URL_CREDENTIAL_PARAMS)


def effective_libpq_parameters(database_url: str) -> dict[str, str] | None:
    """The connection parameters libpq will use for this URL, built the way SQLAlchemy and psycopg2 build them.
    None when the URL cannot be turned into a connection string."""
    from psycopg2.extensions import make_dsn, parse_dsn
    from sqlalchemy.dialects.postgresql.psycopg2 import PGDialect_psycopg2

    url = _parse_database_url(database_url)
    try:
        # url is None for an unusable URL: create_connect_args then raises and the result is None.
        connect_args, connect_kwargs = PGDialect_psycopg2().create_connect_args(url)
        return parse_dsn(make_dsn(*connect_args, **connect_kwargs))
    except Exception:  # noqa: BLE001 - any failure means the URL is not usable; the caller reports it
        return None


_INVALID_DATABASE_URL = "DATABASE_URL must be a valid postgresql+psycopg2:// URL that includes a password."
_DATABASE_URL_CREDENTIAL_MESSAGE = (
    "DATABASE_URL must not set connection credentials as query parameters ({names}); put the password in the "
    "URL itself (user:password@host) so it can be checked."
)


def _database_url_problem(database_url: str) -> str | None:
    """Problems with the URL itself; None when the password libpq will use is exactly the URL password."""
    if not _database_url_port_is_valid(database_url):
        return "DATABASE_URL has a port that is not a number from 1 to 65535."
    url = _parse_database_url(database_url)
    if url is None or url.get_backend_name() != "postgresql":
        return _INVALID_DATABASE_URL
    driver = url.drivername.partition("+")[2] or "psycopg2"
    if driver not in _DATABASE_URL_DRIVERS:
        return _INVALID_DATABASE_URL
    credential_params = _database_url_credential_params(url)
    if credential_params:
        return _DATABASE_URL_CREDENTIAL_MESSAGE.format(names=", ".join(credential_params))
    if any(not DATABASE_URL_QUERY_KEY.fullmatch(key) for key in url.query):
        return (
            "DATABASE_URL query parameter names must be plain lowercase libpq keywords (letters and underscores, "
            "no spaces or other characters)."
        )
    if not url.password:
        return _INVALID_DATABASE_URL
    effective = effective_libpq_parameters(database_url)
    if effective is None:
        return _INVALID_DATABASE_URL
    # Defence in depth: with the two name checks above this cannot differ today, but it is what S1 requires,
    # so it is checked on the parameters libpq will really use (tested with a stubbed parser).
    found = sorted(set(effective) & (DATABASE_URL_CREDENTIAL_PARAMS - {"password"}))
    if found or effective.get("password") != url.password:
        return _DATABASE_URL_CREDENTIAL_MESSAGE.format(names=", ".join(found) or "password")
    return None


def _database_user_inputs(database_url: str) -> tuple[str, ...]:
    """The database user, database name and host of the URL: words the strength estimate counts as known."""
    url = _parse_database_url(database_url)
    if url is None:
        return ()
    return tuple(str(part) for part in (url.username, url.database, url.host) if part)


def _database_password_problems(settings: Settings) -> list[str]:
    problems: list[str] = []
    url_problem = _database_url_problem(settings.database_url)
    if url_problem:
        problems.append(url_problem)
    elif is_weak_database_password(
        effective_libpq_parameters(settings.database_url)["password"], _database_user_inputs(settings.database_url)
    ):
        problems.append(
            f"DATABASE_URL uses an empty, short (under {MIN_DATABASE_PASSWORD_LENGTH} characters) or well-known "
            "database password (a common word with digits, symbols or a few letters added, keys typed in order, a "
            "repeated block, or the example value, also in look-alike or fullwidth characters; or easy to guess: "
            "zxcvbn estimate under 10^12 guesses)."
        )
    return problems + _postgres_password_problems(settings) + _runtime_database_url_problems(settings)


def _runtime_database_url_problems(settings: Settings) -> list[str]:
    """M1 S4: APP_DATABASE_URL and WORKER_DATABASE_URL, when set, get the DATABASE_URL checks (format, credentials
    only in the user:password part, strong password). Whether they are set at all, and which role they log in as,
    is checked against the database at start (app/db/runtime_roles.py)."""
    import uuid

    problems: list[str] = []
    for name, value in (
        ("APP_DATABASE_URL", settings.app_database_url),
        ("WORKER_DATABASE_URL", settings.worker_database_url),
        ("MAINTENANCE_DATABASE_URL", settings.maintenance_database_url),
    ):
        if value is None:
            continue
        url_problem = _database_url_problem(value)
        if url_problem:
            problems.append(url_problem.replace("DATABASE_URL", name, 1))
        elif is_weak_database_password(effective_libpq_parameters(value)["password"], _database_user_inputs(value)):
            problems.append(
                f"{name} uses an empty, short (under {MIN_DATABASE_PASSWORD_LENGTH} characters) or well-known "
                "database password."
            )
    try:
        uuid.UUID(settings.deployment_tenant_id)
    except ValueError:
        problems.append("DEPLOYMENT_TENANT_ID must be a UUID.")
    return problems


def _postgres_password_problems(settings: Settings) -> list[str]:
    if settings.postgres_password is not None and is_weak_database_password(
        settings.postgres_password, _database_user_inputs(settings.database_url)
    ):
        return [f"POSTGRES_PASSWORD is empty, short (under {MIN_DATABASE_PASSWORD_LENGTH} characters) or well-known."]
    return []


def _redis_url_problem(redis_url: str) -> str | None:
    """M1 slice S2 (MS-D36): outside development Redis must require a password (Redis AUTH). The URL is read with
    redis-py's own parser, so the check sees the password the client will really send. Messages name the setting,
    never the value."""
    from urllib.parse import parse_qs, unquote, urlsplit

    from redis.connection import parse_url

    invalid = (
        "REDIS_URL must be redis://[user]:password@host:port/db or rediss://[user]:password@host:port/db with a "
        "password (Redis AUTH); a password with @ / : % # must be percent-encoded."
    )
    try:
        split = urlsplit(redis_url.strip())
        scheme = split.scheme.lower()
        if scheme not in REDIS_URL_SCHEMES or not split.hostname:
            return invalid
        query_keys = {key.strip().casefold() for key in parse_qs(split.query, keep_blank_values=True)}
        if query_keys & REDIS_URL_CREDENTIAL_PARAMS:
            return "REDIS_URL must not set credentials as query parameters (password, username); put them in the URL."
        if scheme == "rediss":
            cert_reqs = [value.strip().casefold() for value in parse_qs(split.query).get("ssl_cert_reqs", [])]
            if any(value != "required" for value in cert_reqs):
                return "REDIS_URL must not turn off TLS certificate checks (ssl_cert_reqs other than required)."
        # M1 follow-up (MS-D132, auditor X N1): ssl_check_hostname=false (or 0, no, f, n, any case, also with a
        # percent-encoded or differently cased key) turned off the host name check of rediss:// (a man in the middle
        # with any valid certificate is accepted). Only "true" is allowed, in any scheme.
        hostname_checks = [
            value.strip().casefold()
            for key, values in parse_qs(split.query, keep_blank_values=True).items()
            if key.strip().casefold() == "ssl_check_hostname"
            for value in values
        ]
        if any(value != "true" for value in hostname_checks):
            return "REDIS_URL must not turn off the TLS host name check (ssl_check_hostname other than true)."
        effective = parse_url(redis_url.strip())
        if effective.get("ssl_check_hostname") is False:  # redis-py's own reading, in case it differs
            return "REDIS_URL must not turn off the TLS host name check (ssl_check_hostname other than true)."
    except (ValueError, TypeError):
        return invalid
    password = effective.get("password")
    if not password or password != unquote(split.password or ""):
        return invalid
    user_inputs = tuple(str(part) for part in (effective.get("username"), effective.get("host")) if part)
    if is_weak_database_password(password, user_inputs):
        return (
            f"REDIS_URL uses a short (under {MIN_DATABASE_PASSWORD_LENGTH} characters) or well-known Redis password "
            "(the same rules as the database password)."
        )
    return None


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


def migrator_credentials_given(settings: Settings) -> list[str]:
    """The migrator's credentials this process was given: DATABASE_URL (explicitly set, not blank) and
    POSTGRES_PASSWORD (the password of the database's owner in Docker Compose). Names only, never values."""
    given = []
    if "database_url" in settings.model_fields_set and settings.database_url.strip():
        given.append("DATABASE_URL")
    if settings.postgres_password is not None and settings.postgres_password.strip():
        given.append("POSTGRES_PASSWORD")
    return given


def _runtime_process_database_problems(settings: Settings, kind: str) -> list[str]:
    """MS-D131 (P6.10): a runtime process outside development holds no migrator credential and has its own login."""
    problems: list[str] = []
    url_name, field = RUNTIME_URL_SETTINGS[kind]
    given = migrator_credentials_given(settings)
    if given:
        problems.append(
            f"{' and '.join(given)} must not be set for the {kind}: they are the credentials of the migrator, the "
            "login that owns the tables and could turn row-level security off (SAI P6.10: the migrator connects only "
            f"for migrations). Run the migrations with python -m app.migrate, which alone gets them; give the {kind} "
            f"only {url_name}."
        )
    if getattr(settings, field) is None:
        problems.append(f"{url_name} is not set: the {kind} connects only with its own runtime login (SAI P6.10).")
    return problems + _runtime_database_url_problems(settings)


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
        _admin_password_problem(
            settings.default_admin_password, (settings.default_admin_email, settings.default_admin_name)
        ),
    ):
        if problem:
            problems.append(problem)

    if is_runtime_process():
        problems.extend(_runtime_process_database_problems(settings, _process_kind))
    else:
        problems.extend(_database_password_problems(settings))

    if settings.jwt_algorithm not in ALLOWED_JWT_ALGORITHMS:
        problems.append(f"JWT_ALGORITHM must be one of {', '.join(ALLOWED_JWT_ALGORITHMS)}.")

    redis_problem = _redis_url_problem(settings.redis_url)
    if redis_problem:
        problems.append(redis_problem)

    if not MIN_JWT_EXPIRE_MINUTES <= settings.jwt_expire_minutes <= MAX_JWT_EXPIRE_MINUTES:
        problems.append(
            f"JWT_EXPIRE_MINUTES must be from {MIN_JWT_EXPIRE_MINUTES} to {MAX_JWT_EXPIRE_MINUTES} (24 hours); an "
            "access token cannot be revoked before it expires except by a credential change."
        )

    cors_problem = _cors_problem(settings.cors_origins)
    if cors_problem:
        problems.append(cors_problem)

    return problems


APP_ENV_NOT_SET = (
    "APP_ENV is not set. Set it explicitly: production or staging for any deployment; development, dev, local "
    "or test only on a developer machine or in CI."
)


def validate_runtime_settings(settings: Settings) -> Settings:
    if "app_env" not in settings.model_fields_set:
        # M1 slice S2 (MS-D37): APP_ENV came from neither the environment, .env nor an argument. Until M0 this
        # meant development with a warning, which skipped every production check (fail open); now the start is
        # refused. The backend container image sets APP_ENV=production, compose and CI set it explicitly.
        raise InsecureConfigurationError("(not set)", [APP_ENV_NOT_SET])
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


def conflicting_setting_names(environ=None, env_file: str | None = ".env") -> list[str]:
    """Settings given twice under names that differ only in case, with different values (round 4, Q9-5). Settings
    are read without regard to case, and when the environment holds APP_ENV=production and app_env=development the
    one that wins depends on the order of the environment: a container started as production ran as development with
    no secrets set. Such a start is refused in every environment, naming the settings, never the values. The process
    environment and the .env file are checked each on its own; between them the documented order holds (the
    environment wins)."""
    import os

    from dotenv import dotenv_values

    fields = {name.casefold(): name.upper() for name in Settings.model_fields}
    sources = [dict(os.environ if environ is None else environ)]
    if env_file and os.path.isfile(env_file):
        sources.append({key: value for key, value in dotenv_values(env_file).items() if key})
    conflicts: set[str] = set()
    for source in sources:
        seen: dict[str, set[str | None]] = {}
        names: dict[str, set[str]] = {}
        for key, value in source.items():
            field = fields.get(key.casefold())
            if field is None:
                continue
            seen.setdefault(field, set()).add(value)
            names.setdefault(field, set()).add(key)
        conflicts |= {field for field, values in seen.items() if len(values) > 1 and len(names[field]) > 1}
    return sorted(conflicts)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    conflicts = conflicting_setting_names()
    if conflicts:
        raise InsecureConfigurationError(
            "(ambiguous)",
            [
                f"{name} is set more than once with different values under names that differ only in case (for "
                "example APP_ENV and app_env); set it once."
                for name in conflicts
            ],
        )
    return validate_runtime_settings(Settings())


def load_settings_or_exit(process: str | None = None) -> Settings:
    """Entry-point guard: on unsafe production settings print only the explanation and exit with code 1.

    process: the kind of this process (declare_process), given by the API ("api"), the worker ("worker"), the
    partition maintenance job ("maintenance") and the migration job ("migrator"); None keeps the declared kind.

    Used before anything else is imported by the API (app/main.py), the worker and Alembic, so a refused
    start shows the list of settings to fix instead of a Python traceback.
    """
    if process is not None:
        declare_process(process)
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
