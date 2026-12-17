# File Path: backend/tests/unit/test_password_policy_round2.py
# Timestamp: 2026-12-16T20:00:00+08:00
# Version: v0.1
# Round 2 of the S1 root-cause fix (M0 audit round 7): complete context words (M-N1), other-language "password"
# words and the offline common-password list (N7-1), and the bounded estimator (N7-2). The auditors' exact inputs are
# used. Needs no services.

import gzip
import hashlib
import itertools
import random
import secrets
import string
import threading
import time
from importlib.metadata import version

import pytest
from cryptography.fernet import Fernet

from app.core import config
from app.core.config import (
    COMMON_PASSWORD_LIST,
    COMMON_PASSWORD_LIST_SHA256,
    MAX_ESTIMATED_CHARS,
    MAX_L33T_TABLES,
    ROLE_CONTEXT_WORDS,
    Settings,
    admin_password_issue,
    context_word_parts,
    database_password_issue,
    find_insecure_settings,
    password_guesses_log10,
    password_policy_issue,
)
from app.core.password_policy import account_password_context, account_password_issue
from app.models.enums import RoleCode

ADMIN_INPUTS = ("admin@example.com", "System Admin")
STRONG_SETTINGS = dict(
    app_env="production",
    debug=False,
    jwt_secret_key=secrets.token_urlsafe(48),
    master_encryption_key=Fernet.generate_key().decode(),
    database_url="postgresql+psycopg2://llm_finops:S3cure-db-pass-Qv7Lr4x@db:5432/llm_finops",
    cors_allowed_origins="https://finops.example.com",
)


# --- M-N1: context words -----------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "password",
    ["System-Admin-2026", "Finops-Admin-2026", "TokenButler-Admin-2026", "Example-Admin-2026"],
)
def test_m_n1_default_admin_name_and_product_words_with_a_year_are_refused(password):
    # Round 4 (R9-2): the breached-list rule, which runs first, now also looks the value up with its separators taken
    # out ("systemadmin"), so some of these are refused as "breached". The context rule itself must still refuse
    # every one of them, and the value must be refused for one of the two reasons.
    assert admin_password_issue(password, ADMIN_INPUTS) in {"context_words", "breached"}
    assert config.is_context_word_password(password, ADMIN_INPUTS)


def test_m_n1_settings_check_refuses_the_default_admin_name_with_a_year():
    settings = Settings(**STRONG_SETTINGS, default_admin_password="System-Admin-2026")
    problems = [problem for problem in find_insecure_settings(settings) if "DEFAULT_ADMIN_PASSWORD" in problem]
    # Round 4 (R9-2): "System-Admin-2026" is now first refused by the breached-list rule (with separators taken out);
    # exactly one problem is still reported, and it is one of the two messages.
    assert len(problems) == 1
    assert problems[0] in {config._ADMIN_PASSWORD_MESSAGES["context_words"], config._ADMIN_PASSWORD_MESSAGES["breached"]}
    assert config.is_context_word_password("System-Admin-2026", (settings.default_admin_email, settings.default_admin_name))


@pytest.mark.parametrize(
    ("email", "name", "password"),
    [
        ("alice.chen@corp.example", "Alice Chen", "Alice-Chen-2026"),
        ("bob.wang@corp.example", "Bob Wang", "Bob.Wang.2026!"),
        ("q.vasquez@corp.example", "Quintrell Vasquez", "Quintrell-Vasquez-2026"),
    ],
)
def test_m_n1_the_account_name_with_a_year_is_refused_only_for_that_account(email, name, password):
    assert account_password_issue(password, email=email, name=name) == "context_words"
    # For an unrelated account the context rule does not apply; the value is only an estimate question. Round 3
    # (O8-2): a common first name, a common surname and a year are refused by the composition estimate for every
    # account ("common_words"); a name that is on no list (Quintrell) is still accepted for an unrelated account.
    assert password_policy_issue(password, ADMIN_INPUTS) == UNRELATED_ACCOUNT_RESULT[password]


UNRELATED_ACCOUNT_RESULT = {
    "Alice-Chen-2026": "common_words",
    "Bob.Wang.2026!": "common_words",
    "Quintrell-Vasquez-2026": None,
}


def test_m_n1_auditor_battery_of_product_and_role_words_is_refused_completely():
    """The auditor's 9504 combinations (12 product or role words, 6 separators, 3 years, 4 orders): 5635 were
    accepted at efe857e; none may be accepted now."""
    words = ["Finops", "FinOps", "LLM-Finops", "TokenButler", "Token-Butler", "Management", "System", "Admin", "Root",
             "Ops", "Budget", "Gateway"]
    accepted = []
    total = 0
    for first, second in itertools.permutations(words, 2):
        for sep in "-!@#_.":
            for year in ("2026", "2027", "2025"):
                for form in (f"{first}{sep}{second}{sep}{year}", f"{first}{sep}{year}{sep}{second}",
                             f"{year}{sep}{first}{sep}{second}", f"{first}{second}{sep}{year}{sep}"):
                    total += 1
                    if password_policy_issue(form, ADMIN_INPUTS) is None:
                        accepted.append(form)
    assert total == 9504
    assert accepted == []


def test_context_word_parts_split_emails_and_names():
    parts = context_word_parts("q.vasquez+ops_team-1@mail.corp.example")
    for expected in ("q", "vasquez", "ops", "team", "1", "mail", "corp", "example"):
        assert expected in parts
    assert {"Quintrell", "Vasquez"} <= set(context_word_parts("Quintrell Vasquez"))
    assert {"Token", "Butler"} <= set(context_word_parts("TokenButler"))


def test_account_context_includes_the_configured_admin_email_and_name():
    context = account_password_context("someone@corp.example", "Some One")
    settings = config.get_settings()
    assert context == ("someone@corp.example", "Some One", settings.default_admin_email, settings.default_admin_name)


def test_role_context_words_are_the_registered_roles():
    assert {role.value for role in RoleCode} <= set(ROLE_CONTEXT_WORDS)


def test_a_random_rest_after_the_context_words_is_still_accepted():
    # The context words add no strength, but they do not make a strong password weak either.
    assert account_password_issue("Alice-Hq7#vR2!mZp9@Lx", email="alice.chen@corp.example", name="Alice Chen") is None


# --- N7-1: other languages, keyboard transliterations, breached list ---------------------------------------------
@pytest.mark.parametrize(
    ("password", "rule"),
    [
        ("Ji32k7au4a83", "password_word"),
        ("Пароль2026!!", "password_word"),
        ("Contraseña2026!", "password_word"),
        ("CorrectHorseBatteryStaple1", "breached"),
    ],
)
def test_n7_1_auditor_inputs_are_refused_for_admin_accounts_and_the_database(password, rule):
    assert admin_password_issue(password, ADMIN_INPUTS) == rule
    assert account_password_issue(password, email="x.y@corp.example", name="X Y") == rule
    assert database_password_issue(password) is not None


def test_n7_1_settings_check_refuses_the_zhuyin_password():
    settings = Settings(**STRONG_SETTINGS, default_admin_password="Ji32k7au4a83")
    problems = [problem for problem in find_insecure_settings(settings) if "DEFAULT_ADMIN_PASSWORD" in problem]
    assert problems == [config._ADMIN_PASSWORD_MESSAGES["password_word"]]


@pytest.mark.parametrize(
    "password",
    ["Passwort-2026!!", "Wachtwoord#2026", "MotDePasse!2026", "Senha2026!!X", "密碼Qx2026!!", "パスワード2026!!",
     "비밀번호2026!!a", "Gfhjkm-2026!!", "P@r0la-2026!!", "Salasana_2026!", "qlalfqjsgh2026!", "My-au4a83-Key!"],
)
def test_password_in_other_languages_and_scripts_is_refused(password):
    assert password_policy_issue(password) is not None, password


def test_common_list_file_is_pinned_sorted_and_large():
    raw = COMMON_PASSWORD_LIST.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == COMMON_PASSWORD_LIST_SHA256
    entries = gzip.decompress(raw).split(b"\n")[:-1]
    assert len(entries) > 900_000
    assert entries == sorted(set(entries))
    for word in ("ji32k7au4a83", "correcthorsebatterystaple", "contraseña", "batman"):
        assert config._on_common_list(word), word


@pytest.mark.parametrize("password", ["Batman-2026!", "batman2026!!", "!!Monkey123456", "SuperUser!2026"])
def test_listed_values_with_a_few_digits_or_symbols_are_on_the_list(password):
    assert config.is_common_list_password(password)


def test_a_missing_or_altered_list_refuses_every_password(monkeypatch, tmp_path):
    altered = tmp_path / "common_passwords.txt.gz"
    altered.write_bytes(gzip.compress(b"x\n"))
    monkeypatch.setattr(config, "COMMON_PASSWORD_LIST", altered)
    monkeypatch.setattr(config, "_common_list_blob", None)
    assert password_policy_issue("Hq7#vR2!mZp9@Lx-Kd") == "common_list_unavailable"
    monkeypatch.setattr(config, "COMMON_PASSWORD_LIST", tmp_path / "missing.gz")
    monkeypatch.setattr(config, "_common_list_blob", None)
    assert password_policy_issue("Hq7#vR2!mZp9@Lx-Kd") == "common_list_unavailable"


def test_random_passwords_are_rarely_refused_by_the_new_rules():
    rng = random.Random(20261216)
    alphabet = string.ascii_letters + string.digits + string.punctuation
    for length, allowed in ((16, 0), (14, 10)):
        new_rule_refusals = 0
        for _ in range(1000):
            password = "".join(rng.choice(alphabet) for _ in range(length))
            if password_policy_issue(password, ADMIN_INPUTS) in {"password_word", "breached", "context_words"}:
                new_rule_refusals += 1
        assert new_rule_refusals <= allowed, (length, new_rule_refusals)


# --- N7-2: bounded estimator ---------------------------------------------------------------------------------------
# Measured on the development machine: the auditor's input took 1.4 to 1.9 s with zxcvbn 4.5.0 as shipped and takes
# about 30 ms now; the worst of the adversarial set below about 80 ms. The bound checked here is 0.5 s per check,
# which leaves room for a slower CI machine.
WORST_CASE_SECONDS = 0.5
AUDITOR_SLOW_INPUT = "]9&$]@){+$}56496})l+'=)98$k[wl'%x)7x2(|&<|86'&w6W&6%6x=4]$|1110>3!>4|}4!"


def test_zxcvbn_is_the_pinned_version_and_the_bounded_l33t_matcher_is_used():
    from zxcvbn import matching

    assert version("zxcvbn") == "4.5.0"  # the bounded matcher replaces a function of this version; review on upgrade
    password_guesses_log10("warm-up")
    assert matching.l33t_match is config._bounded_l33t_match


def test_at_most_eight_l33t_tables_each_mapping_every_l33t_character():
    from zxcvbn import matching

    everything = "".join(sorted({char for chars in matching.L33T_TABLE.values() for char in chars}))
    tables = config._bounded_l33t_tables(matching.relevant_l33t_subtable(everything, matching.L33T_TABLE))
    assert 1 <= len(tables) <= MAX_L33T_TABLES
    assert all(set(table) == set(everything) for table in tables)


def _adversarial_inputs():
    from zxcvbn import matching

    l33t = "".join(sorted({char for chars in matching.L33T_TABLE.values() for char in chars}))
    rng = random.Random(3)
    inputs = [AUDITOR_SLOW_INPUT, (l33t * 4)[:72]]
    for _ in range(20):
        pool = rng.choice([l33t, l33t + string.ascii_lowercase, "passwordadmin" + l33t])
        inputs.append("".join(rng.choice(pool) for _ in range(72)))
    return inputs


def test_n7_2_worst_case_check_stays_under_the_bound():
    password_policy_issue("warm-up-Hq7#vR2!mZp9")
    timings = []
    for candidate in _adversarial_inputs():
        start = time.perf_counter()
        password_policy_issue(candidate, ADMIN_INPUTS)
        timings.append(time.perf_counter() - start)
    assert max(timings) < WORST_CASE_SECONDS, max(timings)


def test_only_the_first_72_characters_are_estimated_and_long_database_passwords_do_not_crash():
    long_value = "Hq7#vR2!mZp9@Lx-Kd" * 10
    assert password_guesses_log10(long_value) == password_guesses_log10(long_value[:MAX_ESTIMATED_CHARS])
    assert database_password_issue("Kq7-" + "9f3b2a7c" * 12 + "-Vx") is None  # 104 characters, before: ValueError


def test_estimate_does_not_write_user_inputs_into_the_shared_dictionaries():
    from zxcvbn import matching

    before = matching.RANKED_DICTIONARIES.get("user_inputs")
    password_guesses_log10("Quintrellvasquez!7", ("q.vasquez@corp.example", "Quintrell Vasquez"))
    assert matching.RANKED_DICTIONARIES.get("user_inputs") is before


def test_concurrent_estimates_keep_their_own_user_inputs():
    results = {}

    def estimate(key, inputs):
        results[key] = [password_guesses_log10("Quintrellvasquez!7", inputs) for _ in range(20)]

    threads = [
        threading.Thread(target=estimate, args=("named", ("q.vasquez@corp.example", "Quintrell Vasquez"))),
        threading.Thread(target=estimate, args=("other", ("other@corp.example", "Other Person"))),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(set(results["named"])) == 1 and len(set(results["other"])) == 1
    assert results["named"][0] < 12 <= results["other"][0]
