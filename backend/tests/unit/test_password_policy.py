# File Path: backend/tests/unit/test_password_policy.py
# Timestamp: 2026-12-16T12:00:00+08:00
# Version: v0.1
# The one password policy (root-cause fixes RC-B and RC-C, 2026-12-16): every earlier rule plus the zxcvbn
# estimate (at least 10**12 guesses), the same function for DEFAULT_ADMIN_PASSWORD, account passwords and the
# login check. Needs no services.

import random
import secrets
import string

import pytest
from cryptography.fernet import Fernet

from app.core import config
from app.core.config import (
    MIN_PASSWORD_GUESSES_LOG10,
    Settings,
    admin_password_issue,
    database_password_issue,
    find_insecure_settings,
    password_guesses_log10,
    password_policy_issue,
)
from app.core.password_policy import PUBLIC_EXAMPLE_PASSWORDS, account_password_issue, account_password_message

ADMIN_INPUTS = ("admin@example.com", "System Admin")


@pytest.mark.parametrize(
    ("password", "measured"),
    [
        # Values measured when the estimator was chosen (task RC-C); refused.
        ("Batman-2026!", 8.2),
        ("Summer2026!!", 8.4),
        ("Welcome@2026x", 8.7),
        ("ChangeThisPassword!", 10.0),
        ("admin123", 3.9),
        # Accepted.
        ("k8#Lq2!vZp9@Rm", 14.0),
        ("Xq7!mR2#wL9$", 12.0),
    ],
)
def test_estimate_matches_the_measured_values(password, measured):
    from zxcvbn import zxcvbn

    # The plain zxcvbn 4.5.0 estimate, as measured; the product words and the account's email and name can only
    # make the estimate lower ("ChangeThisPassword!" is itself a known word: 10**4.0).
    assert zxcvbn(password)["guesses_log10"] == pytest.approx(measured, abs=0.06)
    assert password_guesses_log10(password, ADMIN_INPUTS) <= measured + 0.06
    assert (password_guesses_log10(password, ADMIN_INPUTS) < MIN_PASSWORD_GUESSES_LOG10) == (measured < 12)


@pytest.mark.parametrize("password", ["Batman-2026!", "Summer2026!!", "Welcome@2026x", "admin123", "Password!Password!"])
def test_weak_passwords_are_refused_by_the_policy(password):
    assert password_policy_issue(password, ADMIN_INPUTS) is not None
    assert admin_password_issue(password) is not None


@pytest.mark.parametrize("password", ["k8#Lq2!vZp9@Rm", "Xq7!mR2#wL9$", "Tr4il-Mix-Orbit-91", "A-long-admin-passphrase-2026"])
def test_strong_passwords_pass_the_policy(password):
    assert password_policy_issue(password, ADMIN_INPUTS) is None


def test_ms_d47_common_words_outside_the_short_list_are_refused():
    """Regression test for MS-D47 (was the known-defect test test_kd_ms_d47_common_word_not_on_the_short_list_is_
    accepted until 2026-12-16): a frequent word that is not on the built-in list, with digits and symbols, is
    refused for the admin and the database password. No built-in rule catches it; the estimate does."""
    for password in ("Batman-2026!", "Summer2026!!"):
        assert admin_password_issue(password) == "guessable", password
        assert database_password_issue(password) == "guessable", password
        assert config._admin_password_rule(password) is None  # only the estimate refuses it


def test_every_earlier_rule_still_runs_before_the_estimate():
    """The estimate is an extra rule: each earlier rule keeps its own reason (nothing was removed or loosened)."""
    cases = {
        "ChangeThisPassword!": "example_exact",
        "ChangeThisPassw0rd!": "example",
        "Password2024!": "common_word",
        "Welcome@2026x": "near_common_word",
        "Qwer-9!2-7#5-8": "letter_run",
        "1qaz@WSX3edc": "keyboard_walk",
        "Hbq-7wtz!Ke": "length",
        "hbqmwtrzkexv": "classes",
        "aaaaaaaQb1!z": "repeated",
        "Password!Password!": "repeated_block",
    }
    for password, rule in cases.items():
        assert password_policy_issue(password) == rule, password


def test_bcrypt_prefix_rule_still_applies():
    assert password_policy_issue("a" * 72 + "Kx9-Qm2_Lp7!Zr4") == "bcrypt_prefix"
    assert password_policy_issue("Batman-2026!" + "密" * 20 + "Kx9-Qm2_Lp7!Zr4") == "bcrypt_prefix"


def test_the_account_email_and_name_count_as_known_words():
    password = "Quintrellvasquez!7"
    assert password_policy_issue(password) is None  # strong for anyone else
    assert account_password_issue(password, email="q.vasquez@corp.example", name="Quintrell Vasquez") == "guessable"
    assert account_password_issue("zorbaxtel-Quimby#4", email="zorbaxtel@corp.example", name="Ann Quimby") == "guessable"
    assert account_password_issue("zorbaxtel-Quimby#4", email="other@corp.example", name="Other Person") is None


@pytest.mark.parametrize("password", ["Tokenbutler#2026!", "LlmFinops#Prod-77"])
def test_product_names_count_as_known_words(password):
    assert password_policy_issue(password) == "guessable"


def test_fullwidth_and_invisible_characters_add_no_strength():
    assert password_policy_issue("Ｂａｔｍａｎ－２０２６！") is not None
    assert password_policy_issue("Bat­man-2026!") is not None


def test_public_example_passwords_fail_the_policy():
    for password in PUBLIC_EXAMPLE_PASSWORDS:
        assert password_policy_issue(password) is not None, password


def test_database_password_uses_the_estimate_with_the_url_words():
    assert database_password_issue("Summer2026!!") == "guessable"
    assert database_password_issue("S3cure-db-pass") == "guessable"
    assert database_password_issue("S3cure-db-pass-Qv7Lr4x") is None
    # The database user and name of the URL are known words.
    assert database_password_issue("Fennimore-Quell-8#") is None
    assert database_password_issue("Fennimore-Quell-8#", ("fennimore_quell", "fennimore_quell", "db")) == "guessable"


def test_settings_check_refuses_a_guessable_admin_password_and_names_only_the_setting():
    settings = Settings(
        app_env="production",
        debug=False,
        jwt_secret_key=secrets.token_urlsafe(48),
        master_encryption_key=Fernet.generate_key().decode(),
        default_admin_password="Batman-2026!",
        database_url="postgresql+psycopg2://llm_finops:S3cure-db-pass-Qv7Lr4x@db:5432/llm_finops",
        cors_allowed_origins="https://finops.example.com",
    )
    problems = [problem for problem in find_insecure_settings(settings) if "DEFAULT_ADMIN_PASSWORD" in problem]
    assert problems == [config._ADMIN_PASSWORD_MESSAGES["guessable"]]
    assert "Batman" not in problems[0]


def test_settings_check_counts_the_admin_email_and_name():
    base = dict(
        app_env="production",
        debug=False,
        jwt_secret_key=secrets.token_urlsafe(48),
        master_encryption_key=Fernet.generate_key().decode(),
        default_admin_password="Quintrellvasquez!7",
        database_url="postgresql+psycopg2://llm_finops:S3cure-db-pass-Qv7Lr4x@db:5432/llm_finops",
        cors_allowed_origins="https://finops.example.com",
    )
    assert not [p for p in find_insecure_settings(Settings(**base)) if "DEFAULT_ADMIN_PASSWORD" in p]
    named = Settings(**base, default_admin_email="q.vasquez@corp.example", default_admin_name="Quintrell Vasquez")
    assert [p for p in find_insecure_settings(named) if "DEFAULT_ADMIN_PASSWORD" in p]


def test_messages_never_contain_the_password():
    for issue in config._ADMIN_PASSWORD_MESSAGES:
        message = account_password_message(issue)
        assert "DEFAULT_ADMIN_PASSWORD" not in message
        assert message.startswith("The password") or "The password" in message


def test_random_16_character_passwords_are_not_refused_by_the_estimate():
    rng = random.Random(20261216)
    alphabet = string.ascii_letters + string.digits + string.punctuation
    refused = sum(
        1
        for _ in range(3000)
        if password_guesses_log10("".join(rng.choice(alphabet) for _ in range(16))) < MIN_PASSWORD_GUESSES_LOG10
    )
    assert refused == 0  # measured: 0 of 3000 (a 16-character random value is estimated at about 10**16)


def test_policy_is_the_same_function_for_settings_accounts_and_login():
    """One definition: the settings check, account passwords and the login check all reach password_policy_issue."""
    import inspect

    from app.api import deps
    from app.api.routers import auth

    assert "account_password_issue" in inspect.getsource(auth.login)
    assert "account_password_issue" in inspect.getsource(deps.enforce_account_password_policy)
    assert "password_policy_issue" in inspect.getsource(config.admin_password_issue)
