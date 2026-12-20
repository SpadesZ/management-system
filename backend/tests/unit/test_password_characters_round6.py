# File Path: backend/tests/unit/test_password_characters_round6.py
# Timestamp: 2026-12-20T12:00:00+08:00
# Version: v0.2
# Round 6 of the S1 root-cause fix (M0 audit round 10): what a character of an administrator password is
# (app.core.password_characters). T10-1: one typed character counted as two or three (musical symbols that NFC
# decomposes into a base and spacing marks); T10-2 and S10-2: blank characters counted (Hangul fillers, the Braille
# blank, line and paragraph separators); T10-3: the count depended on the Python's Unicode version, and unassigned
# and private-use code points were accepted; T10-4: the definition (flags, ZWJ sequences); S10-4 and T10-5: mutants
# that no test killed (the attestation counted with len(), U+1806 not removed). No services needed.

import hashlib
import random
import string
import unicodedata
from types import SimpleNamespace

import pytest

from app.core import credential_provenance
from app.core import password_characters as pc
from app.core.config import (
    admin_password_issue,
    canonical_secret,
    invalid_password_characters,
    password_character_count,
    password_policy_issue,
    role_password_issue,
)
from app.core.credential_provenance import admin_rule_attestation, admin_rule_attested, record_admin_rule
from app.core.password_policy import account_password_issue

ALPHABET = string.ascii_letters + string.digits + "!#%&*+-.:;=?@^_~"
CTX = dict(email="ops.lead@corp.example", name="Ops Lead")
ROLES = ("ADMIN", "EMPLOYEE", "MANAGER", "FINANCE", "AUDITOR", "SECURITY", None)
MUSICAL = [chr(code) for code in range(0x1D15E, 0x1D165)] + [chr(code) for code in range(0x1D1BB, 0x1D1C1)]


@pytest.fixture(autouse=True)
def _isolated_settings(monkeypatch, tmp_path):
    """Settings also read the environment and .env; CI exports database settings (for example POSTGRES_PASSWORD)."""
    from app.core import config
    from tests.unit.test_config_security import ENV_NAMES

    monkeypatch.chdir(tmp_path)
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    # These tests ran on the development default; since M1 slice S2 (MS-D37) APP_ENV must be set to get it.
    monkeypatch.setenv("APP_ENV", "development")
    config.get_settings.cache_clear()
    yield
    config.get_settings.cache_clear()


def _random_accepted(rng: random.Random, length: int, role: str = "EMPLOYEE") -> str:
    """A random value of length ASCII characters that every rule but the administrator length accepts."""
    while True:
        value = "".join(rng.choice(ALPHABET) for _ in range(length))
        if account_password_issue(value, role=role, **CTX) is None:
            return value


# --- T10-1: no character counts more than once ------------------------------------------------------------------------
@pytest.mark.parametrize("symbol", MUSICAL, ids=[f"U+{ord(c):04X}" for c in MUSICAL])
def test_a_musical_symbol_that_nfc_decomposes_counts_once(symbol):
    assert len(unicodedata.normalize("NFC", symbol)) >= 2  # the cause: a base and one or two spacing marks (Mc)
    assert password_character_count(symbol) == 1
    assert password_character_count(symbol * 6) == 6  # round 5 counted 16 or more


def test_the_auditor_values_with_a_musical_symbol_are_refused_for_an_admin():
    rng = random.Random(10)
    for base in [_random_accepted(rng, 14) for _ in range(20)]:
        for symbol in MUSICAL:
            assert role_password_issue(base + symbol, "ADMIN") == "admin_min_length", (base, symbol)
    ten = _random_accepted(rng, 12)[:10]  # only the policy for 12 or more characters accepts a value
    assert role_password_issue(ten + chr(0x1D164) * 2, "ADMIN") == "admin_min_length"  # 12 typed characters
    # 16 typed characters, one of them a musical symbol: accepted by the length rule.
    assert role_password_issue(_random_accepted(rng, 15) + chr(0x1D164), "ADMIN") is None


def test_every_code_point_counts_at_most_once():
    for code in range(0x110000):
        if 0xD800 <= code <= 0xDFFF:
            continue
        char = chr(code)
        if pc.refused_character(char):
            continue
        assert pc.character_count(char) <= 1, f"U+{code:04X}"


def test_a_count_never_exceeds_the_counted_code_points_of_the_password():
    rng = random.Random(6)
    pool = [chr(code) for code in range(0x20, 0x30000) if not (0xD800 <= code <= 0xDFFF)]
    pool = [char for char in pool if not pc.refused_character(char) and not invalid_password_characters(char)]
    for _ in range(3000):
        value = "".join(rng.choice(pool) for _ in range(rng.randint(1, 20)))
        own = sum(1 for char in value if not pc.not_counted(char))
        counted = pc.character_count(value)
        assert counted <= own, value.encode("unicode_escape")
        for form in ("NFC", "NFKC"):
            assert counted <= pc.cluster_count(unicodedata.normalize(form, value))


# --- T10-2, S10-2: blank and invisible characters do not count ---------------------------------------------------------
BLANKS = [
    "\u3164", "\u115f", "\u1160", "\uffa0",  # Hangul fillers (Default_Ignorable, Lo)
    "\u2800", "\U0001d159",  # Braille pattern blank, musical symbol null notehead (So)
    "\u2028", "\u2029",  # line and paragraph separator
    " ", "\u00a0", "\u1680", "\u2003", "\u202f", "\u205f", "\u3000",  # whitespace, the ASCII space included
    "\u180e", "\u061c", "\u17b4", "\u2065", "\U0001d173", "\U000e0001", "\U000e0100",  # other Default_Ignorable
    "\u200b", "\u200d", "\u00ad", "\u034f", "\u1806", "\ufe0f",  # zero-width, joiner, SASLprep mapped to nothing
]


@pytest.mark.parametrize("blank", BLANKS, ids=[f"U+{ord(c):04X}" for c in BLANKS])
def test_a_blank_or_invisible_character_counts_as_none(blank):
    base = _random_accepted(random.Random(ord(blank)), 15)
    for padded in (base + blank * 4, base[:7] + blank * 4 + base[7:], blank + base):
        # A zero-width joiner between two letters also joins them (one character, documented definition).
        joined = blank == "\u200d" and padded == base[:7] + blank * 4 + base[7:]
        assert password_character_count(padded) == (14 if joined else 15)
        assert role_password_issue(padded, "ADMIN") == "admin_min_length"


def test_the_mongolian_todo_soft_hyphen_does_not_count():
    """T10-5 (mutant T-M07): U+1806 is Pd, neither Cf nor Mn nor Default_Ignorable; only the SASLprep list removes it."""
    assert unicodedata.category("\u1806") == "Pd"
    base = _random_accepted(random.Random(1806), 15)
    assert password_character_count(base + "\u1806") == 15
    assert role_password_issue(base + "\u1806", "ADMIN") == "admin_min_length"


def test_the_example_value_with_invisible_fillers_is_the_example_value():
    """T10-2: three U+3164 inside the public example made it pass as DEFAULT_ADMIN_PASSWORD."""
    example = "ChangeThis" + "Password!"
    for blank in ("\u3164", "\u115f", "\u1160", "\uffa0", "\u2800", "\u2028"):
        for count in (1, 2, 3, 6):
            value = "ChangeThis" + blank * count + "Password!"
            assert canonical_secret(value).replace(" ", "") == example
            assert admin_password_issue(value) in ("example_exact", "example"), (blank, count)


# --- T10-4: the definition, as documented ------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "text, expected",
    [
        ("a", 1),
        ("e\u0301", 1),  # decomposed accent
        ("\u00e9", 1),
        ("\u7ba1", 1),  # CJK
        ("\uff21", 1),  # fullwidth A
        ("\U0001f511", 1),  # one emoji
        ("\U0001f1f9\U0001f1fc", 1),  # a flag: two regional indicators
        ("\U0001f1f9\U0001f1fc\U0001f1ef", 2),  # a flag and a lone regional indicator
        ("\U0001f44d\U0001f3fd", 1),  # emoji with a skin tone
        ("\U0001f3fd" * 3, 0),  # skin tones alone start nothing
        ("\U0001f468\u200d\U0001f469\u200d\U0001f467", 1),  # family ZWJ sequence
        ("1\ufe0f\u20e3", 1),  # keycap
        ("\u0915\u093f", 1),  # Devanagari ki (spacing vowel sign, Mc)
        ("\u0915\u094d\u0937", 1),  # Devanagari conjunct kssa (virama)
        ("\u0915\u0903" * 6, 6),  # visarga (Mc) never counts on its own
        ("\u1100\u1161\u11a8", 1),  # conjoining jamo: one syllable
        ("\u1100\u119e\u11a8", 1),  # archaic jamo (no precomposed form)
        ("\uac01", 1),  # precomposed syllable
        ("\u0e01\u0e33", 1),  # Thai SARA AM (SpacingMark)
        ("\uff76\uff9e", 1),  # halfwidth katakana with voiced sound mark
        ("\ufb03", 1),  # ffi ligature (NFKC: three letters)
        ("\ufdfa", 1),  # an Arabic ligature NFKC expands to 18 letters
        ("\u0d4e\u0d15", 1),  # Malayalam dot reph (Prepend) and a letter
        ("a\u200db", 1),  # a joiner between letters: stricter than UAX #29 (2)
        ("\u200da", 1),  # a joiner with nothing before it joins nothing
        ("a b", 2),  # spaces do not count
        ("\u3164\u2800\u2028", 0),
    ],
)
def test_the_documented_definition(text, expected):
    assert pc.character_count(text) == expected, text.encode("unicode_escape")


# --- T10-3: the same answer on every supported Python ------------------------------------------------------------------
# Digest over every code point of what this module and the normaliser decide (refused, not counted, extends, the
# combining class, the Hangul kind, the general category's first letter, the NFC and NFKC forms, the count). Computed
# on Python 3.11 (Unicode 14.0), 3.12 (15.0) and 3.13 (15.1): the same value. A Python with another Unicode database,
# or a change of the tables, changes it; then re-check that every supported Python gives one value and record it here.
UNICODE_TABLE_DIGEST = "f1e01db734423274a597c29fd7564fca9c8f5fb0b183a1b797453498874ab53f"


def _table_digest() -> str:
    digest = hashlib.sha256()
    for code in range(0x110000):
        if 0xD800 <= code <= 0xDFFF:
            continue
        char = chr(code)
        if pc.refused_character(char):
            digest.update(b"R")
            continue
        row = (
            pc.not_counted(char), pc._extends(char), unicodedata.combining(char), pc._hangul_kind(code),
            unicodedata.category(char)[0], unicodedata.normalize("NFC", char), unicodedata.normalize("NFKC", char),
            pc.character_count(char),
        )
        digest.update(repr(row).encode("utf-8", "surrogatepass"))
    return digest.hexdigest()


def test_the_running_python_has_a_supported_unicode_database():
    assert unicodedata.unidata_version in pc.SUPPORTED_UNICODE_VERSIONS


def test_every_code_point_is_classified_and_normalised_the_same_on_every_supported_python():
    assert _table_digest() == UNICODE_TABLE_DIGEST


@pytest.mark.parametrize(
    "char",
    [
        "\u0378",  # unassigned (Cn) in every supported version
        "\ufdd0", "\uffff", "\U0001fffe",  # noncharacters (Cn)
        "\ue000", "\uf8ff", "\U000f0000", "\U0010fffd",  # private use (Co)
        "\u0ece", "\U00010efd", "\U0001e4ec", "\U00011f00", "\U00031350",  # assigned after Unicode 14.0
    ],
    ids=lambda char: f"U+{ord(char):04X}",
)
def test_unassigned_private_use_and_post_14_code_points_are_refused_for_every_role(char):
    value = _random_accepted(random.Random(ord(char)), 20, role="ADMIN") + char
    for role in ROLES:
        assert account_password_issue(value, role=role, **CTX) == "invalid_characters", role
    assert password_policy_issue(value) == "invalid_characters"


def test_the_pinned_tables_are_consistent_with_the_running_database():
    for start, end in pc.ASSIGNED_AFTER_BASE_VERSION:
        for code in range(start, end + 1):
            if unicodedata.unidata_version == pc.BASE_UNICODE_VERSION:
                assert unicodedata.category(chr(code)) == "Cn", f"U+{code:04X}"
    for start, end in pc.DEFAULT_IGNORABLE + pc.WHITE_SPACE:
        for code in range(start, end + 1):
            assert pc.not_counted(chr(code)), f"U+{code:04X}"
    for code in range(0x110000):
        if 0xD800 <= code <= 0xDFFF or pc.refused_character(chr(code)):
            continue
        if unicodedata.category(chr(code)) in ("Cf", "Zs", "Zl", "Zp"):
            assert pc.not_counted(chr(code)), f"U+{code:04X}"


# --- S10-4 (mutant M8): the attestation uses the rule's count, not len() -----------------------------------------------
KEY = SimpleNamespace(jwt_secret_key="key-r6-" + "0" * 40)


@pytest.mark.parametrize(
    "padding", ["\u200b" * 4, "\u0332" * 4, "\u0903" * 4, "\u3164" * 4, "\u2800" * 4, " " * 4, "\u1806"],
    ids=["zero_width", "combining", "spacing_marks", "hangul_filler", "braille_blank", "spaces", "mongolian_todo"],
)
def test_no_attestation_for_a_password_that_reaches_sixteen_only_by_code_points(monkeypatch, padding):
    monkeypatch.setattr(credential_provenance, "get_settings", lambda: KEY)
    base = _random_accepted(random.Random(len(padding)), 12 if len(padding) >= 4 else 15)
    value = base + padding
    assert len(value) >= 16 > password_character_count(value)
    user = SimpleNamespace(role="EMPLOYEE", password_hash="$2b$12$" + "c" * 53, admin_rule_attestation="stale")
    record_admin_rule(user, value)
    assert user.admin_rule_attestation is None
    assert not admin_rule_attested(user)
    record_admin_rule(user, base + _random_accepted(random.Random(4), 16))
    assert user.admin_rule_attestation == admin_rule_attestation(user.password_hash, KEY)


def test_a_round_5_attestation_no_longer_matches():
    """ADMIN_RULE_ATTESTATION_VERSION 2: an attestation written by round 5 (version 1) may belong to a password that
    round 5 overcounted; it is not accepted, so every ADMIN signs in once more."""
    import hmac

    password_hash = "$2b$12$" + "d" * 53
    message = f"v1|min16|{password_hash}".encode("utf-8")
    round5 = hmac.new(credential_provenance._attestation_key(KEY), message, hashlib.sha256).hexdigest()
    user = SimpleNamespace(role="ADMIN", password_hash=password_hash, admin_rule_attestation=round5)
    assert credential_provenance.ADMIN_RULE_ATTESTATION_VERSION == 2
    assert not admin_rule_attested(user, KEY)
