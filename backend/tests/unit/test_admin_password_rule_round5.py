# File Path: backend/tests/unit/test_admin_password_rule_round5.py
# Timestamp: 2026-12-18T20:30:00+08:00
# Version: v0.1
# Round 5 of the S1 root-cause fix: the Owner decision of 2026-12-18 ("administrator passwords have at least 16
# characters"). The rule is app.core.config.role_password_issue; it is added to every other rule. These tests need no
# services; every path where an ADMIN credential takes effect is tested against PostgreSQL in production mode in
# tests/test_round5_live.py.

import logging
import random
import string
from types import SimpleNamespace

import pytest

from app.api import deps
from app.core import config, credential_provenance
from app.core.config import (
    ADMIN_MIN_LENGTH_ISSUE,
    MIN_ADMIN_ROLE_PASSWORD_LENGTH,
    PASSWORD_POLICY_VERSION,
    password_character_count,
    password_policy_issue,
    password_policy_message,
    role_password_issue,
)
from app.core.credential_provenance import (
    ADMIN_RULE_NOT_VERIFIED,
    admin_rule_attestation,
    admin_rule_attested,
    admin_rule_problem,
    record_admin_rule,
)
from app.core.password_policy import account_password_issue
from app.db import seed

# Built from parts so that no line reads like an assigned secret (gitleaks); random-looking, never a real password.
VALUE15 = "Zt4-9f3a" + "1c7e5b2"
VALUE20 = "Zt4-9f3a" + "1c7e5b2d8a64"
ALPHABET = string.ascii_letters + string.digits + "!#%&*+-.:;=?@^_~"
CTX = dict(email="ops.lead@corp.example", name="Ops Lead")


def _random(rng: random.Random, length: int) -> str:
    return "".join(rng.choice(ALPHABET) for _ in range(length))


def _accepted_for_other_roles(rng: random.Random, length: int, count: int) -> list[str]:
    """count random values of this length that every rule except the administrator rule accepts."""
    values = []
    while len(values) < count:
        value = _random(rng, length)
        if account_password_issue(value, role="EMPLOYEE", **CTX) is None:
            values.append(value)
    return values


# --- the rule and its boundary ----------------------------------------------------------------------------------------
def test_the_owner_rule_is_sixteen_characters_and_the_policy_version_was_raised():
    assert MIN_ADMIN_ROLE_PASSWORD_LENGTH == 16
    assert ADMIN_MIN_LENGTH_ISSUE == "admin_min_length"
    assert PASSWORD_POLICY_VERSION >= 5


def test_fifteen_characters_are_refused_for_an_admin_and_accepted_for_the_other_roles():
    rng = random.Random(20261218)
    for value in _accepted_for_other_roles(rng, 15, 150):
        assert account_password_issue(value, role="ADMIN", **CTX) == "admin_min_length", value
        for role in ("EMPLOYEE", "MANAGER", "FINANCE", "AUDITOR", "SECURITY", None):
            assert account_password_issue(value, role=role, **CTX) is None, (value, role)


def test_sixteen_characters_that_pass_the_other_rules_are_accepted_for_an_admin():
    rng = random.Random(1218)
    for value in _accepted_for_other_roles(rng, 16, 150):
        assert account_password_issue(value, role="ADMIN", **CTX) is None, value


@pytest.mark.parametrize("length", [12, 13, 14, 15])
def test_every_length_below_sixteen_is_refused_and_counted_exactly(length):
    rng = random.Random(length)
    for value in _accepted_for_other_roles(rng, length, 25):
        assert password_character_count(value) == length
        assert role_password_issue(value, "ADMIN") == "admin_min_length"


@pytest.mark.parametrize("value", ["Hbqmwtrzke1!", "hbqmwtrzke1!", "a7aQa!aZa%aK", "Ab-9!2-7#5$8", "Kx9 Qm2 Lp7 Zr"])
def test_the_earlier_twelve_character_boundary_values_stay_accepted_for_other_roles(value):
    # test_config_security.py: these were accepted as DEFAULT_ADMIN_PASSWORD; that assertion is now stricter
    # (admin_min_length). The boundary of the other rules is kept here, for the roles the Owner rule does not cover.
    assert password_policy_issue(value) is None
    assert password_policy_issue(value, role="EMPLOYEE") is None
    assert password_policy_issue(value, role="ADMIN") == "admin_min_length"


@pytest.mark.parametrize("role", ["ADMIN", "admin", " Admin ", "aDmIn\t"])
def test_every_spelling_of_the_admin_role_gets_the_rule(role):
    assert role_password_issue(VALUE15, role) == "admin_min_length"


@pytest.mark.parametrize("role", ["EMPLOYEE", "MANAGER", "FINANCE", "AUDITOR", "SECURITY", None, "", "ADMİN", "ADMINS"])
def test_other_roles_and_unregistered_values_get_no_extra_rule(role):
    assert role_password_issue(VALUE15, role) is None


# --- weak but long: the other rules still run -------------------------------------------------------------------------
WEAK_LONG = [
    "ChangeThisPassword!",  # the public example value, 19 characters
    "ChangeThisPassword!2026",
    "Password1234567890!",
    "Qwertyuiop1234567890",
    "1qaz2wsx3edc4rfv!@#$",
    "Administrator@2026!!",
    "OpsLead-corp-2026!!!",  # the account's own name and email words
    "Guanliyuan@2026!!xyz",  # pinyin of the role word
    "Summer-Sunshine-2026",
    "aaaaaaaaaaaaaaaaaaA1!",
    "Abc!Abc!Abc!Abc!Abc!",
    "Iloveyou-Iloveyou-2026",
]


@pytest.mark.parametrize("value", WEAK_LONG)
def test_weak_values_of_sixteen_characters_or_more_are_still_refused_by_the_other_rules(value):
    assert password_character_count(value) >= 16
    issue = account_password_issue(value, role="ADMIN", **CTX)
    assert issue is not None and issue != "admin_min_length", (value, issue)
    assert account_password_issue(value, role="EMPLOYEE", **CTX) == issue


def test_generated_weak_values_of_sixteen_characters_or_more_are_refused_for_an_admin():
    """Common words, years and separators padded to 16 to 24 characters: the length alone does not admit them."""
    rng = random.Random(77)
    words = ["password", "admin", "welcome", "summer", "dragon", "monkey", "letmein", "qwerty", "secret", "master"]
    refused = 0
    for _ in range(200):
        value = (
            rng.choice(words).capitalize()
            + rng.choice("-_.@#!")
            + rng.choice(words)
            + rng.choice(["2024", "2025", "2026", "1234", "123456"])
            + rng.choice(["!", "!!", "#", "@@"])
        )
        if password_character_count(value) < 16:
            value += "!" * (16 - password_character_count(value))
        issue = account_password_issue(value, role="ADMIN", **CTX)
        assert issue is not None and issue != "admin_min_length", value
        refused += 1
    assert refused == 200


# --- multibyte, normalisation and padding -----------------------------------------------------------------------------
def test_multibyte_characters_count_once_each():
    assert password_character_count("管理系統密碼強度檢查甲乙丙丁戊己") == 16
    assert password_character_count("管理系統密碼強度檢查甲乙丙丁戊") == 15
    assert password_character_count("ＡｂｃＤｅｆ１２３！＃＄ＧｈｉＪ") == 16  # fullwidth (NFKC: ASCII)
    assert password_character_count("\U0001f511" * 16) == 16  # 4-byte emoji, 64 bytes
    assert password_character_count("é" * 16) == 16  # precomposed
    assert password_character_count("e\u0301" * 16) == 16  # decomposed: NFC composes each pair into one


def test_mixed_multibyte_values_at_the_boundary():
    rng = random.Random(4)
    cjk = [chr(code) for code in range(0x4E00, 0x4E00 + 500)]
    checked = 0
    for _ in range(60):
        ascii_part = _random(rng, 12)
        long_value = ascii_part + "".join(rng.choice(cjk) for _ in range(4))
        short_value = ascii_part[:11] + long_value[12:]
        if account_password_issue(long_value, role="EMPLOYEE", **CTX) is not None:
            continue
        assert account_password_issue(long_value, role="ADMIN", **CTX) is None, long_value
        assert role_password_issue(short_value, "ADMIN") == "admin_min_length", short_value
        checked += 1
    assert checked >= 40


@pytest.mark.parametrize(
    "padding, counted",
    [
        ("\u200b", 0),  # zero-width space (Cf)
        ("\u00ad", 0),  # soft hyphen (SASLprep: mapped to nothing)
        ("\u2060", 0),  # word joiner
        ("\ufe0f", 0),  # variation selector (Mn)
        ("\u0332", 0),  # combining low line (Mn), does not compose with the letter before it
        ("\u20dd", 0),  # combining enclosing circle (Me)
        ("\u3000", 0),  # ideographic space: whitespace counts as none since round 6 (was 1; stricter, T10-2)
    ],
)
def test_invisible_characters_and_combining_marks_do_not_reach_the_minimum(padding, counted):
    base = VALUE15  # 15 characters
    padded = base + padding * 4
    assert password_character_count(padded) == 15 + 4 * counted
    expected = None if 15 + 4 * counted >= 16 else "admin_min_length"
    assert role_password_issue(padded, "ADMIN") == expected


def test_a_compatibility_character_that_nfkc_expands_counts_once():
    value = VALUE15[:13] + "\ufb03"  # 13 + the ffi ligature: NFKC makes 16 code points, NFC 14
    assert password_character_count(value) == 14
    assert role_password_issue(value, "ADMIN") == "admin_min_length"


def test_only_the_part_bcrypt_uses_is_counted():
    padded = "\u200b" * 24 + VALUE20  # 72 bytes of zero-width spaces, then 20 characters
    assert password_character_count(padded) == 0
    assert role_password_issue(padded, "ADMIN") == "admin_min_length"
    emoji = "\U0001f511" * 19  # 76 bytes; bcrypt uses the first 18 characters
    assert password_character_count(emoji) == 18


# --- messages ---------------------------------------------------------------------------------------------------------
def test_the_messages_name_the_rule_and_never_the_password():
    for issue in ("admin_min_length", "admin_rule_not_verified"):
        message = password_policy_message(issue, "The password")
        assert "16" in message and "DEFAULT_ADMIN_PASSWORD" not in message
    assert VALUE15 not in password_policy_message(password_policy_issue(VALUE15, role="ADMIN"))


def test_default_admin_password_of_fifteen_characters_is_one_problem_with_the_rule_message(monkeypatch, tmp_path):
    from app.core.config import find_insecure_settings
    from tests.unit.test_config_security import ENV_NAMES, _secure_production

    # Same isolation as test_config_security: Settings also reads the environment and .env, and CI exports database
    # settings (for example POSTGRES_PASSWORD) that would add their own findings to the list compared below.
    monkeypatch.chdir(tmp_path)
    for name in ENV_NAMES:
        monkeypatch.delenv(name, raising=False)
    config.get_settings.cache_clear()
    assert find_insecure_settings(_secure_production(default_admin_password=VALUE20)) == []
    problems = find_insecure_settings(_secure_production(default_admin_password=VALUE15))
    assert problems == [config._ADMIN_PASSWORD_MESSAGES["admin_min_length"]]
    assert VALUE15 not in "\n".join(problems)


# --- the attestation that lets every request check the rule ------------------------------------------------------------
KEY_A = SimpleNamespace(jwt_secret_key="key-a-" + "0" * 40)
KEY_B = SimpleNamespace(jwt_secret_key="key-b-" + "0" * 40)


def _account(role="ADMIN", password_hash="$2b$12$" + "a" * 53, attestation=None):
    return SimpleNamespace(role=role, password_hash=password_hash, admin_rule_attestation=attestation)


def test_the_attestation_is_written_only_for_a_password_that_meets_the_rule(monkeypatch):
    monkeypatch.setattr(credential_provenance, "get_settings", lambda: KEY_A)
    user = _account()
    record_admin_rule(user, VALUE20)
    assert user.admin_rule_attestation == admin_rule_attestation(user.password_hash, KEY_A)
    assert admin_rule_attested(user) and admin_rule_problem(user) is None
    record_admin_rule(user, VALUE15)  # 15 characters
    assert user.admin_rule_attestation is None
    assert admin_rule_problem(user) == ADMIN_RULE_NOT_VERIFIED


def test_the_attestation_matches_only_its_hash_and_its_key(monkeypatch):
    monkeypatch.setattr(credential_provenance, "get_settings", lambda: KEY_A)
    user = _account()
    record_admin_rule(user, VALUE20)
    other_hash = _account(password_hash="$2b$12$" + "b" * 53, attestation=user.admin_rule_attestation)
    assert not admin_rule_attested(other_hash)  # copied onto another hash (for example with SQL)
    assert not admin_rule_attested(user, KEY_B)  # a new JWT_SECRET_KEY ends it
    forged = _account(attestation="0" * 64)
    assert not admin_rule_attested(forged)
    for value in (None, "", 123):
        assert not admin_rule_attested(_account(attestation=value))


def test_only_an_admin_without_an_attestation_has_a_problem(monkeypatch):
    monkeypatch.setattr(credential_provenance, "get_settings", lambda: KEY_A)
    for role in ("EMPLOYEE", "MANAGER", "SECURITY", "", None):
        assert admin_rule_problem(_account(role=role)) is None
    for role in ("ADMIN", " admin "):
        assert admin_rule_problem(_account(role=role)) == ADMIN_RULE_NOT_VERIFIED


def _production(monkeypatch):
    settings = SimpleNamespace(is_production_like=True, jwt_secret_key=KEY_A.jwt_secret_key)
    monkeypatch.setattr(deps, "get_settings", lambda: settings)
    monkeypatch.setattr(credential_provenance, "get_settings", lambda: settings)


def test_a_role_change_to_admin_without_a_verified_password_is_refused(monkeypatch):
    _production(monkeypatch)
    employee = _account(role="EMPLOYEE")
    with pytest.raises(deps.HTTPException) as caught:
        deps.enforce_admin_role_change(employee, "ADMIN", None)
    assert caught.value.status_code == 422
    assert caught.value.detail["reason"] == "admin_rule_not_verified"
    # A new password in the same request is checked for the ADMIN role by enforce_account_password_policy.
    deps.enforce_admin_role_change(employee, "ADMIN", "a new password")
    # A password that was verified in plain text (attested) needs no reset.
    record_admin_rule(employee, VALUE20)
    deps.enforce_admin_role_change(employee, " admin ", None)
    # Not a change to ADMIN.
    deps.enforce_admin_role_change(_account(role="EMPLOYEE"), "MANAGER", None)
    deps.enforce_admin_role_change(_account(role="EMPLOYEE"), None, None)


def test_a_role_change_outside_production_is_not_checked(monkeypatch):
    settings = SimpleNamespace(is_production_like=False, jwt_secret_key=KEY_A.jwt_secret_key)
    monkeypatch.setattr(deps, "get_settings", lambda: settings)
    deps.enforce_admin_role_change(_account(role="EMPLOYEE"), "ADMIN", None)


def test_the_startup_lists_admin_accounts_without_an_attestation(caplog):
    settings = SimpleNamespace(app_env="production", jwt_secret_key=KEY_A.jwt_secret_key)
    attested = _account()
    attested.email = "ok@corp.example"
    record_admin_rule(attested, VALUE20, settings)
    pending = _account()
    pending.email = "short@corp.example"
    employee = _account(role="EMPLOYEE")
    employee.email = "employee@corp.example"
    with caplog.at_level(logging.WARNING, logger=seed.logger.name):
        seed._report_admin_rule_not_verified(settings, [attested, pending, employee])
    text = caplog.text
    assert "short@corp.example (ADMIN)" in text and "1 active ADMIN account" in text
    assert "ok@corp.example" not in text and "employee@corp.example" not in text
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger=seed.logger.name):
        seed._report_admin_rule_not_verified(settings, [attested, employee])
    assert caplog.text == ""
