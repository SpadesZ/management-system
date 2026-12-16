# File Path: backend/app/core/config.py
# Timestamp: 2026-12-16T12:00:00+08:00
# Version: v0.7

import base64
import binascii
import logging
import re
import sys
import unicodedata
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


# ---------------------------------------------------------------------------------------------------------------
# Canonical form of a secret before it is compared with example values and common words (repair cycle 4).
# PostgreSQL's SCRAM login runs SASLprep on the password (RFC 4013): characters such as the soft hyphen are
# removed and fullwidth letters become ASCII (NFKC), so "ｌｌｍ＿ｆｉｎｏｐｓ" with two soft hyphens logs in as
# "llm_finops". Every check below therefore looks at this canonical form, not only at the raw value.
# ---------------------------------------------------------------------------------------------------------------
# RFC 3454 table B.1 ("commonly mapped to nothing") as used by SASLprep.
_SASLPREP_MAPPED_TO_NOTHING = frozenset(
    {0x00AD, 0x034F, 0x1806, 0x180B, 0x180C, 0x180D, 0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF}
    | set(range(0xFE00, 0xFE10))
)


def canonical_secret(value: str) -> str:
    """The value as SASLprep would see it: B.1 and other invisible format characters removed, non-ASCII spaces
    read as a space, then NFKC. Used only to compare with example values and common words, never stored."""
    kept = []
    for ch in value:
        if ord(ch) in _SASLPREP_MAPPED_TO_NOTHING or unicodedata.category(ch) == "Cf":
            continue
        kept.append(" " if ch != " " and unicodedata.category(ch) == "Zs" else ch)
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


def _keys_next_to_each_other(left: str, right: str) -> bool:
    a, b = left.casefold().translate(_SHIFTED), right.casefold().translate(_SHIFTED)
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
    """Why a database password is weak ("length", "example", "common_word", "near_common_word", "letter_run",
    "keyboard_walk", "repeated", "repeated_block", "guessable"), or None. The canonical form is checked because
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
    return None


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
# "admin123" 3.9 (refused); "k8#Lq2!vZp9@Rm" 14.0, "Xq7!mR2#wL9$" 12.0 (accepted).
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


def _estimator_inputs(user_inputs) -> list[str]:
    words: list[str] = list(PRODUCT_USER_INPUTS)
    for value in user_inputs or ():
        text = str(value or "").strip()
        if not text:
            continue
        words.append(text)
        # The parts of an email address and of a name are guessable on their own ("ops-admin", "example").
        words.extend(part for part in re.split(r"[^0-9A-Za-z]+", text) if len(part) >= 3)
    return words


def password_guesses_log10(password: str, user_inputs=()) -> float:
    """zxcvbn's estimate (log10 of the number of guesses), with the product words and user_inputs as known words.
    The SASLprep canonical form is estimated, so fullwidth or invisible characters add no strength."""
    from zxcvbn import zxcvbn  # imported here: only production-like checks need it

    value = canonical_secret(password)
    if not value:
        return 0.0
    return float(zxcvbn(value, user_inputs=_estimator_inputs(user_inputs))["guesses_log10"])


def is_guessable_password(password: str, user_inputs=()) -> bool:
    return password_guesses_log10(password, user_inputs) < MIN_PASSWORD_GUESSES_LOG10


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


def password_policy_issue(password: str, user_inputs=()) -> str | None:
    """The one password policy (root-cause fix RC-B/RC-C): why a login password is refused, as one rule name, or
    None. Used for DEFAULT_ADMIN_PASSWORD, for every account password that is set (create, update, register,
    reset) and, in a production-like environment, for every password used to log in. user_inputs are the
    account's email and name.

    Passwords are stored with bcrypt, which uses only the first 72 bytes; a password whose first 72 bytes are weak
    is refused as "bcrypt_prefix", because those bytes alone log in (audit round 5, I-3, J N3).
    """
    effective = bcrypt_effective_part(password)
    issue = _admin_password_rule(effective)
    if issue is None and is_guessable_password(effective, user_inputs):
        issue = "guessable"
    if issue and effective != password:
        return "bcrypt_prefix"
    return issue


def admin_password_issue(password: str, user_inputs=()) -> str | None:
    """Why DEFAULT_ADMIN_PASSWORD (or any account password) is refused; the same rules as password_policy_issue."""
    return password_policy_issue(password, user_inputs)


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
    return problems + _postgres_password_problems(settings)


def _postgres_password_problems(settings: Settings) -> list[str]:
    if settings.postgres_password is not None and is_weak_database_password(
        settings.postgres_password, _database_user_inputs(settings.database_url)
    ):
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
        _admin_password_problem(
            settings.default_admin_password, (settings.default_admin_email, settings.default_admin_name)
        ),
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
