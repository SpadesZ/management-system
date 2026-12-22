# File Path: backend/tests/unit/test_password_policy_round3.py
# Timestamp: 2026-12-19T23:00:00+08:00
# Version: v0.2 (round 7, M0 audit round 11: U11-1 digit-like characters added to the MS-D86 fuzz)
# Round 3 of the S1 root-cause fix (M0 audit round 8): other spellings of weak words (accents P8-1, look-alike
# letters of other scripts P8-4, words written backwards P8-2), passwords built only from common parts (O8-2), and
# characters that change length when case-folded (P8-3). Each class is tested with the auditors' exact inputs and
# with generated variants (fixed seeds, so a failure names a reproducible value). Needs no services.

import logging
import random
import string
import time
import unicodedata

import pytest
from zxcvbn import matching

from app.core import config
from app.core.config import (
    _password_policy_issue,
    _round3_issue,
    admin_password_issue,
    database_password_issue,
    password_policy_issue,
)
from app.core.password_composition import (
    DIGIT_CLASS,
    LETTER_CLASS,
    SYMBOL_CLASS,
    character_class,
    composition_guesses_log10,
    split_runs,
    fold_accents,
    fold_confusables,
    matching_forms,
)
from app.core.password_policy import account_password_issue, account_password_message

ADMIN_INPUTS = ("admin@example.com", "System Admin")
DICTIONARIES = matching.RANKED_DICTIONARIES


def _top_words(name: str, count: int, min_length: int = 4) -> list[str]:
    ranked = sorted(DICTIONARIES[name].items(), key=lambda item: item[1])
    return [word for word, _ in ranked if len(word) >= min_length and word.isascii() and word.isalpha()][:count]


COMMON_WORDS = _top_words("passwords", 300) + _top_words("english_wikipedia", 300)
NAMES = _top_words("female_names", 100) + _top_words("male_names", 100) + _top_words("surnames", 100)
SEPARATORS = list("-_.!@#$ ")


def _cap(word: str) -> str:
    return word[:1].upper() + word[1:]


def _weak_base(rng: random.Random) -> str:
    """A weak password of the shapes the auditors used: common word(s), a separator, a year."""
    year = str(rng.randrange(1950, 2031))
    kind = rng.randrange(4)
    if kind == 0:
        return _cap(rng.choice(COMMON_WORDS)) + year + "!!"
    if kind == 1:
        return _cap(rng.choice(COMMON_WORDS)) + rng.choice(SEPARATORS) + _cap(rng.choice(COMMON_WORDS)) + rng.choice(
            SEPARATORS
        ) + year
    if kind == 2:
        return _cap(rng.choice(NAMES)) + rng.choice(SEPARATORS) + _cap(rng.choice(COMMON_WORDS)) + year
    return rng.choice(COMMON_WORDS).upper() + rng.choice(SEPARATORS) + year + rng.choice(SEPARATORS) + _cap(
        rng.choice(COMMON_WORDS)
    )


ACCENTS = {
    "a": "áàâäãåą", "e": "éèêëę", "i": "íìîï", "o": "óòôöõ", "u": "úùûü", "c": "çć", "n": "ñń", "s": "śšş",
    "z": "žźż", "y": "ý", "l": "ł",
}
# Look-alike letters of other scripts (Cyrillic, Greek, Armenian) for Latin letters.
CONFUSABLES = {
    "a": "аα", "e": "еε", "o": "оοօ", "p": "рρ", "c": "сϲ", "x": "хχ", "i": "іι", "y": "у", "k": "κк", "s": "ѕ",
    "j": "ј", "h": "һ",
}


def _substitute(rng: random.Random, value: str, table: dict[str, str]) -> str:
    """Replace about half of the replaceable letters (at least one) by a variant from table, keeping the case."""
    out, done = [], False
    for ch in value:
        options = table.get(ch.lower())
        if options and (not done or rng.random() < 0.5):
            variant = rng.choice(options)
            out.append(variant.upper() if ch.isupper() and len(variant.upper()) == 1 else variant)
            done = True
        else:
            out.append(ch)
    return "".join(out)


def _generated(seed: int, count: int, make) -> list[str]:
    rng = random.Random(seed)
    return [make(rng) for _ in range(count)]


def _accepted(passwords: list[str]) -> list[str]:
    return [password for password in passwords if password_policy_issue(password) is None]


# --- the auditors' exact inputs ----------------------------------------------------------------------------------
AUDITOR_INPUTS = [
    # P8-1: accents
    "Coração2026!!", "Heslíčko2026!!", "Fenerbahçe2026!!", "Şifrem2026!!", "Mãezinha2026!!",
    # P8-2: DEFAULT_ADMIN_NAME backwards
    "nimdA-metsyS-2026",
    # P8-4: look-alike letters
    "Pаsswоrd2026!", "ChаngeThisPаsswоrd!",
    # O8-2: common parts
    "Default-Pass-2026", "Superman-Matrix-2027!", "Ranger-Smokey-2026!", "Temp-Pass-2026!!", "Hello-World-2026!",
    "Happy-Birthday-2026", "Mima-Woaini-2026", "Summer-Winter-2026", "Taipei101@2026", "Welcome-Home-2026!",
    # P8-3: ß
    "Straße2026!!",
]


@pytest.mark.parametrize("password", AUDITOR_INPUTS)
def test_round8_inputs_are_refused_for_the_admin_accounts_and_the_database(password):
    assert admin_password_issue(password, ADMIN_INPUTS) is not None
    assert password_policy_issue(password) is not None
    assert account_password_issue(password, email="someone@example.com", name="Some One") is not None
    assert database_password_issue(password) is not None


@pytest.mark.parametrize(
    "password",
    ["Default-Pass-2026", "Superman-Matrix-2027!", "Hello-World-2026!", "Happy-Birthday-2026", "Summer-Winter-2026"],
)
def test_o8_2_common_parts_are_refused_by_the_composition_estimate(password):
    # Round 4 (R9-2): the breached-list rule, which runs first, now also looks values up with separators taken out
    # ("helloworld"), so some of these are refused as "breached". The composition estimate itself must still put
    # every one of them below 10**12.
    assert password_policy_issue(password) in {"common_words", "breached"}
    assert composition_guesses_log10(password, config._composition_known_words(()), config._common_list_rank) < 12
    assert "10^12" in account_password_message("common_words")


# --- P8-1: accents -----------------------------------------------------------------------------------------------
def test_fold_accents_removes_marks_and_writes_undecomposed_letters_plainly():
    assert fold_accents("Coração") == "Coracao"
    assert fold_accents("Zażółć") == "Zazolc"
    assert fold_accents("Straße") == "Strasse"
    assert fold_accents("Şifrem") == "Sifrem"
    assert fold_accents("plain-ASCII-1") == "plain-ASCII-1"


def test_p8_1_generated_accent_variants_of_weak_passwords_are_refused():
    bases = _generated(81, 400, _weak_base)
    assert _accepted(bases) == []  # control: the plain spellings are refused
    variants = _generated(811, 400, lambda rng: _substitute(rng, _weak_base(rng), ACCENTS))
    assert all(any(ord(ch) > 127 for ch in value) for value in variants)
    assert _accepted(variants) == []


# --- P8-4: look-alike letters ------------------------------------------------------------------------------------
def test_fold_confusables_reads_look_alike_letters_as_latin():
    assert fold_confusables("Pаsswоrd") == "Password"  # Cyrillic а and о
    assert fold_confusables("Ϲhriѕtοpher") == "Christopher"  # Greek lunate sigma (NFKD makes it Σ), Cyrillic ѕ
    assert fold_confusables("Пароль") != "Пароль".lower()  # a real Cyrillic word keeps letters that look like none


def test_look_alike_form_starts_from_the_typed_text_because_nfkc_changes_some_look_alikes():
    canonical = config.canonical_secret("Ϲhriѕtοpher Αzеrtу2025")
    assert "Christopher Azerty2025" not in matching_forms(canonical)  # NFKC already made "Ϲ" a "Σ"
    assert "Christopher Azerty2025" in matching_forms(
        canonical, config.canonical_secret(fold_confusables("Ϲhriѕtοpher Αzеrtу2025"))
    )
    assert password_policy_issue("Ϲhriѕtοpher Αzеrtу2025") is not None


def test_p8_4_generated_look_alike_variants_of_weak_passwords_are_refused():
    variants = _generated(84, 400, lambda rng: _substitute(rng, _weak_base(rng), CONFUSABLES))
    assert all(any(ord(ch) > 127 for ch in value) for value in variants)
    assert _accepted(variants) == []


def test_p8_4_example_password_with_several_look_alike_letters_is_refused():
    rng = random.Random(841)
    for _ in range(50):
        value = _substitute(rng, config.DEFAULT_ADMIN_PASSWORD, CONFUSABLES)
        assert admin_password_issue(value, ADMIN_INPUTS) is not None, value


# --- P8-2: words written backwards -------------------------------------------------------------------------------
def test_p8_2_reversed_context_words_with_a_year_are_refused():
    words = ["System", "Admin", "Finops", "TokenButler", "Example", "Security", "Auditor", "Manager", "Employee"]
    rng = random.Random(82)
    for _ in range(300):
        first, second = rng.sample(words, 2)
        value = first[::-1] + rng.choice(SEPARATORS) + second[::-1] + rng.choice(SEPARATORS) + str(
            rng.randrange(1990, 2031)
        )
        assert admin_password_issue(value, ADMIN_INPUTS) is not None, value


def test_p8_2_reversed_common_words_and_reversed_breached_passwords_are_refused():
    reversed_words = _generated(
        821, 300, lambda rng: _cap(rng.choice(COMMON_WORDS)[::-1]) + rng.choice(SEPARATORS) + str(
            rng.randrange(1950, 2031)
        ) + "!"
    )
    assert _accepted(reversed_words) == []
    reversed_whole = _generated(
        822, 300, lambda rng: (_cap(rng.choice(COMMON_WORDS)) + str(rng.randrange(1950, 2031)) + "!!")[::-1]
    )
    assert _accepted(reversed_whole) == []


def test_reversed_context_words_are_taken_out_by_the_context_rule_itself():
    # Pins the context-word path on its own (the composition estimate would also refuse these values).
    rest, removed = config.context_word_cover("nimdA-metsyS-Xq7", ADMIN_INPUTS)
    assert removed == len("nimdA") + len("metsyS")
    assert rest == "--Xq7"


@pytest.mark.parametrize("listed", ["tpkrda6b1.71982", "fengshamiyan_123-1121985"])
def test_a_breached_entry_written_backwards_is_refused_by_the_breached_list_itself(listed):
    # Entries whose reversed spelling every other rule accepts: only the reversed breached-list check refuses them.
    assert config.is_common_list_password(listed)
    assert password_policy_issue(listed[::-1]) == "breached"


def test_reversed_account_name_with_a_year_is_refused_for_that_account():
    email, name = "alice.chen@example.com", "Alice Chen"
    assert account_password_issue("nehC-ecilA-2026", email=email, name=name) is not None


# --- O8-2: passwords built from common parts ---------------------------------------------------------------------
@pytest.mark.parametrize("dictionary", ["passwords", "english_wikipedia"])
@pytest.mark.parametrize("size", [100, 1000])
def test_o8_2_two_common_words_a_separator_and_a_year_are_refused(dictionary, size):
    words = _top_words(dictionary, size, min_length=3)
    rng = random.Random(size)
    values = []
    for _ in range(500):
        value = _cap(rng.choice(words)) + rng.choice(SEPARATORS) + _cap(rng.choice(words)) + rng.choice(
            SEPARATORS
        ) + str(rng.randrange(1990, 2031))
        values.append(value + rng.choice(["", "!", "!!"]))
    accepted = _accepted(values)
    if size <= 100:
        assert accepted == []  # the auditors' space (O8-2: 94.5 % and 97.2 % accepted before round 3)
    else:
        # Words ranked up to 1,000 bring the estimate near 10**12 (two ranks near 1,000, two separators, a year, a
        # suffix and the pattern choice); measured 0.9 % (passwords) and 0.3 % (Wikipedia) of 2,000 accepted. The
        # remaining boundary is recorded in docs/Known_Defects.md (MS-D82).
        assert len(accepted) <= len(values) * 0.02, accepted[:5]


def test_o8_2_names_and_words_in_other_patterns_are_refused():
    values = _generated(
        822,
        300,
        lambda rng: rng.choice(
            [
                _cap(rng.choice(NAMES)) + _cap(rng.choice(COMMON_WORDS)) + str(rng.randrange(10, 100)) + "!",
                rng.choice(COMMON_WORDS) + "." + rng.choice(NAMES) + "@" + str(rng.randrange(1950, 2031)),
                _cap(rng.choice(COMMON_WORDS)) + str(rng.randrange(100, 1000)) + "@" + str(rng.randrange(1990, 2031)),
            ]
        ),
    )
    assert _accepted(values) == []


def test_composition_estimate_counts_random_parts_at_brute_force_cost():
    assert composition_guesses_log10("Default-Pass-2026") < 12
    assert composition_guesses_log10("nimdA-metsyS-2026", known_words=("system", "admin")) < 12
    rng = random.SystemRandom()
    alphabet = string.ascii_letters + string.digits + string.punctuation
    for _ in range(50):
        value = "".join(rng.choice(alphabet) for _ in range(16))
        assert composition_guesses_log10(value) >= 12


# --- false positives: random passwords and passphrases of uncommon words ------------------------------------------
@pytest.mark.parametrize("length", [12, 14, 16, 20])
def test_random_passwords_are_never_refused_by_the_round3_rules(length):
    rng = random.Random(length)
    alphabet = string.ascii_letters + string.digits + string.punctuation
    refused = [
        value
        for value in ("".join(rng.choice(alphabet) for _ in range(length)) for _ in range(1000))
        if _round3_issue(value) is not None
    ]
    assert refused == []


@pytest.mark.parametrize("words", [4, 5])
def test_passphrases_of_less_common_words_are_accepted(words):
    pool = sorted(
        word
        for word, rank in DICTIONARIES["english_wikipedia"].items()
        if 2000 <= rank <= 20000 and word.isascii() and word.isalpha() and 4 <= len(word) <= 8
    )
    rng = random.Random(words)
    values = [
        "-".join(_cap(rng.choice(pool)) for _ in range(words)) + "-" + str(rng.randrange(10)) for _ in range(300)
    ]
    refused = [value for value in values if password_policy_issue(value) is not None]
    assert len(refused) <= 3, refused[:5]  # measured: 0 of 500 refused for 4 and for 5 words


# --- P8-3: characters that change length when case-folded --------------------------------------------------------
LENGTH_CHANGING = "ßẞİŉǰΐΰﬀﬁﬂﬃﬄﬅﬆẖẗẘẙẚ"


def test_p8_3_keyboard_rule_takes_any_character():
    for left in LENGTH_CHANGING + "aA1!ä":
        for right in LENGTH_CHANGING + "sS2@ö":
            config._keys_next_to_each_other(left, right)  # must not raise


@pytest.mark.parametrize("password", ["Straße-Qv7#Lr4x-long", "ẞtraße2026!!Kq", "İstanbul-2026!x", "ﬀﬁﬂ-Zq8#Lr2v-Wm"])
def test_p8_3_passwords_with_such_characters_get_a_rule_answer_not_an_error(password):
    issue = _password_policy_issue(password)  # the inner function: an exception would fail the test
    assert issue != "check_failed"
    assert config._database_password_issue(password) != "check_failed"


def test_p8_3_unicode_fuzz_never_raises_in_any_rule():
    pool = (
        LENGTH_CHANGING
        + "".join(CONFUSABLES.values())
        + "".join(ACCENTS.values())
        + string.ascii_letters
        + string.digits
        + string.punctuation
        + "\u0301\u0308\u200b\u00a0\u3000中文密碼한국어😀\U0001f9d1\u200d\U0001f4bb"
    )
    rng = random.Random(83)
    for _ in range(1500):
        value = "".join(rng.choice(pool) for _ in range(rng.randrange(1, 40)))
        _password_policy_issue(value)
        config._database_password_issue(value)
        assert password_policy_issue(value) != "check_failed", value


# Round 7 (M0 audit round 11, U11-1): the fuzz above drew from a pool with no digit other than 0-9. 128 characters are
# str.isdigit() but not decimal (U+2783, a circled digit four; superscripts; Ethiopic digits): next to a letter or in
# a run of three they reached int() in the digit estimate and the password was refused as "check_failed". Every
# digit-like character of this Python's Unicode database (categories Nd, Nl, No, and any other character with a
# numeric value, such as CJK numerals) is now tried in every position class, through every inner rule.
def _digit_like_characters() -> list[str]:
    out = []
    for code in range(0x110000):
        if 0xD800 <= code <= 0xDFFF:
            continue
        ch = chr(code)
        if ch.isdigit() or ch.isnumeric() or ch.isdecimal() or unicodedata.category(ch) in ("Nd", "Nl", "No"):
            out.append(ch)
    return out


DIGIT_LIKE = _digit_like_characters()
NOT_DECIMAL_DIGITS = [ch for ch in DIGIT_LIKE if ch.isdigit() and not ch.isdecimal()]


def test_u11_1_the_digit_like_characters_are_all_found():
    # A floor, not the exact count: the Unicode database grows with the Python version (3.11: 14.0, 3.13: 15.1).
    assert len(NOT_DECIMAL_DIGITS) >= 128
    assert "\u2783" in NOT_DECIMAL_DIGITS and "\u00b2" in NOT_DECIMAL_DIGITS and "\u1369" in NOT_DECIMAL_DIGITS
    assert {unicodedata.category(ch) for ch in DIGIT_LIKE} >= {"Nd", "Nl", "No", "Lo"}


def test_u11_1_every_digit_like_character_in_every_position_never_raises_in_the_estimate():
    for ch in DIGIT_LIKE:
        for value in (ch, ch * 3, "7" + ch + "Tz", ch + "Tz9", "12" + ch + "34", "ab" + ch + "cd" + ch * 2,
                      ch + "2026", "1" + ch + "0101", ch * 8, "Admin" + ch + ch + ch + "!"):
            composition_guesses_log10(value)
            composition_guesses_log10(value, ADMIN_INPUTS, None, 2026)


def test_u11_1_every_digit_like_character_next_to_an_ascii_digit_never_fails_any_rule():
    rng = random.Random(1101)
    alphabet = string.ascii_letters + string.digits + "#-!$%"
    for ch in DIGIT_LIKE:
        base = [rng.choice(alphabet) for _ in range(19)]
        position = rng.randrange(19)
        base[position] = rng.choice(string.digits)
        value = "".join(base[: position + 1]) + ch + "".join(base[position + 1 :])
        # The inner rules are called directly: an error raises here (with its traceback) instead of being turned into
        # "check_failed" by the fail-closed wrappers.
        _password_policy_issue(value)
        config.role_password_issue(value, "ADMIN")
        config._database_password_issue(value)


def test_u11_1_strong_values_with_a_digit_that_is_not_decimal_are_accepted():
    """The auditor's reproduction (U: 179 of 384 refused as check_failed): random 20-character values with an ASCII
    digit and, next to it, one character that is a digit but not decimal. The values are random, so every one must
    be accepted for every role (seeded, so a failure names a reproducible value)."""
    rng = random.Random(1102)
    alphabet = string.ascii_letters + string.digits + "#-!$%"
    for _ in range(384):
        base = [rng.choice(alphabet) for _ in range(19)]
        position = rng.randrange(19)
        base[position] = rng.choice(string.digits)
        base.insert(position + 1, rng.choice(NOT_DECIMAL_DIGITS))
        value = "".join(base)
        assert password_policy_issue(value, role="ADMIN") is None, [hex(ord(c)) for c in value]
        assert password_policy_issue(value, role="EMPLOYEE") is None


def test_u11_1_unicode_fuzz_with_digit_like_characters_never_raises_in_any_rule():
    pool = (
        "".join(DIGIT_LIKE)
        + string.ascii_letters
        + string.digits * 20
        + string.punctuation
        + LENGTH_CHANGING
        + "中文密碼한국어"
    )
    rng = random.Random(1103)
    for _ in range(1500):
        value = "".join(rng.choice(pool) for _ in range(rng.randrange(1, 40)))
        _password_policy_issue(value)  # direct: an error raises here
        config._database_password_issue(value)


def test_u11_1_runs_are_split_by_one_class_per_character():
    """int() is only ever given decimal digits; a numeric character that is neither decimal nor a letter is a symbol,
    so the letters next to it are read as the letters they are (stricter, never looser)."""
    assert split_runs("ab12\u2783Tz#\u0663\u0664") == [
        (LETTER_CLASS, "ab"), (DIGIT_CLASS, "12"), (SYMBOL_CLASS, "\u2783"), (LETTER_CLASS, "Tz"),
        (SYMBOL_CLASS, "#"), (DIGIT_CLASS, "\u0663\u0664"),
    ]
    for ch in DIGIT_LIKE:
        kind = character_class(ch)
        if kind == DIGIT_CLASS:
            int(ch)  # every character the digit estimate sees is one int() reads
            assert ch.isdecimal()
        else:
            assert not ch.isdecimal()
    # A common word next to such a character is still priced as the word.
    assert composition_guesses_log10("\u2783password") < composition_guesses_log10("\u2783" + "qzjxkvwp")


def test_an_error_inside_a_rule_refuses_the_password_without_logging_it(monkeypatch, caplog):
    def broken(*_args, **_kwargs):
        raise TypeError("boom")

    # MS-D143: the random value must pass every rule before the broken one is put in; an 18-character draw without
    # enough character classes (or matching another early rule) used to end in "classes" instead (flaky in CI).
    alphabet = string.ascii_letters + string.digits + "#-!"
    for _ in range(1000):
        value = "".join(random.SystemRandom().choice(alphabet) for _ in range(18))
        if password_policy_issue(value) is None and database_password_issue(value) is None:
            break
    else:  # pragma: no cover - the draw passes in almost every try
        raise AssertionError("no random value passed the password policy in 1000 tries")
    monkeypatch.setattr(config, "_round3_issue", broken)
    with caplog.at_level(logging.ERROR):
        assert password_policy_issue(value) == "check_failed"
        assert database_password_issue(value) == "check_failed"
    assert "TypeError" in caplog.text
    assert value not in caplog.text
    assert "could not be checked" in account_password_message("check_failed")


# --- cost ----------------------------------------------------------------------------------------------------------
def test_worst_case_check_time_stays_bounded():
    rng = random.Random(9)
    adversarial = [
        "".join(rng.choice("аеорсхіуα" + "áéíóú" + "ab") for _ in range(256)),
        ("password" * 40)[::-1],
        "-".join(rng.choice(COMMON_WORDS) for _ in range(40)),
        ("ß" * 200) + "2026!",
        "a1" * 128,
    ]
    for value in adversarial:
        start = time.perf_counter()
        password_policy_issue(value)
        assert time.perf_counter() - start < 2.0, value[:20]
