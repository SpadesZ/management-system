# File Path: backend/tests/unit/test_password_policy_round4.py
# Timestamp: 2026-12-18T12:00:00+08:00
# Version: v0.1
# Round 4 of the S1 root-cause fix (M0 audit round 9: Q9-2, R9-1, R9-2, R9-5, R9-7). One class per section; every
# class is tested with values generated from the class (seeded), not only with the auditors' examples:
#   1. R9-2: separators inside a listed value ("Minecraft-123456789!"), through the one normaliser.
#   2. Q9-2, R9-1: role and common words in Chinese: Zhuyin keystrokes, pinyin with and without tone numbers.
#   3. Q9-2: Taiwan surnames and given-name syllables with years or dates.
#   4. R9-1: numbers that mean something (520, 1314), dates (also the ROC calendar), repeats and sequences.
#   5. Q9-2: look-alike letters of any script (Unicode confusables), romanised Cyrillic and Greek, advanced l33t.
#   6. Q9-2: role words in other languages and their keyboard spellings.
#   7. Random passwords are not refused by the new readings (negative controls of the classes above).
#   8. R9-7: the word rules on other spellings have a test of their own (mutation M17).
#   9. R9-5: control characters and lone surrogates; the role hook; the data files.

import gzip
import hashlib
import inspect
import random
import string
import time

import pytest

from app.core import config, password_composition, password_forms, password_multilingual
from app.core.config import (
    DEFAULT_ADMIN_PASSWORD,
    _round3_issue,
    canonical_secret,
    invalid_password_characters,
    password_policy_issue,
)
from app.core.password_forms import l33t_readings, lookup_keys, read_lookalikes, spellings
from app.core.password_multilingual import (
    CHINESE_COMMON_WORDS,
    CHINESE_ROLE_WORDS,
    TAIWAN_SURNAMES,
    hangul_keystrokes,
    pinyin_to_zhuyin,
    read_tone_numbers,
    read_zhuyin,
    romanise,
    russian_keystrokes,
    syllables_of,
    zhuyin_keystrokes,
)
from app.core.password_policy import account_password_issue

SEPARATORS = "-._!@#"
YEARS = ("1988", "1995", "2000", "2024", "2025", "2026", "2027")


def _decorate(rng: random.Random, word: str) -> str:
    """A word as people decorate it: capitalised or not, a separator, a year, a symbol at the end."""
    word = word.capitalize() if rng.random() < 0.6 else word
    parts = [word, rng.choice(SEPARATORS), rng.choice(YEARS)]
    if rng.random() < 0.3:
        parts.reverse()
    return "".join(parts) + rng.choice(("", "!", "!!", "."))


def _accepted(values) -> list[str]:
    return [value for value in values if password_policy_issue(value) is None]


# --- 1. R9-2: separators inside a listed value ---------------------------------------------------------------------
def _listed_letters_digits(count: int, seed: int) -> list[str]:
    raw = gzip.decompress(config.COMMON_PASSWORD_LIST.read_bytes()).decode("utf-8", "ignore").split("\n")
    candidates = [e for e in raw if len(e) >= 10 and e[:5].isalpha() and e.isalnum() and any(c.isdigit() for c in e)]
    return random.Random(seed).sample(sorted(set(candidates)), count)


def test_r9_2_listed_values_with_separators_inside_are_refused():
    rng = random.Random(9201)
    values = []
    for entry in _listed_letters_digits(150, 9201):
        letters = entry.rstrip("0123456789")
        digits = entry[len(letters):]
        separator = rng.choice("-._ ")
        style = rng.randrange(3)
        if style == 0:  # the auditors' form: Word-1234!
            value = letters.capitalize() + separator + digits + "!"
        elif style == 1:  # a separator between every letter of the word
            value = separator.join(letters) + digits
        else:  # the word split in two
            cut = max(1, len(letters) // 2)
            value = letters[:cut] + separator + letters[cut:] + separator + digits
        values.append(value)
    assert _accepted(values) == []


def test_r9_2_lookup_keys_are_the_one_normaliser_for_every_list():
    assert lookup_keys("Mine-craft-123") == ["mine-craft-123", "321-tfarc-enim", "minecraft123", "321tfarcenim"]
    # random symbols are not separators: no squeezed key
    assert lookup_keys("a;'&*w-%;D[S") == ["a;'&*w-%;d[s", "s[d;%-w*&';a"]
    source = inspect.getsource(config.is_common_list_password)
    assert "lookup_keys(" in source
    assert "cover(" in inspect.getsource(config.context_word_cover)
    assert "squeeze(" in inspect.getsource(config.is_password_word_password)


# --- 2. Chinese role and common words -------------------------------------------------------------------------------
def _pinyin_entries():
    return CHINESE_ROLE_WORDS + CHINESE_COMMON_WORDS[:30]


@pytest.mark.parametrize("form", ["zhuyin", "pinyin", "tones"])
def test_q9_2_chinese_words_in_every_spelling_are_refused(form):
    rng = random.Random(f"q92-{form}")
    values = []
    for _, _, pinyin in _pinyin_entries():
        if form == "zhuyin":
            word = zhuyin_keystrokes(pinyin)
        elif form == "pinyin":
            word = "".join(token.rstrip("012345") for token in pinyin.split())
        else:
            word = "".join(pinyin.split())
        values.append(_decorate(rng, word))
    assert _accepted(values) == []


def test_zhuyin_reading_and_keystrokes_reproduce_the_known_transliterations():
    assert zhuyin_keystrokes("wo3 de5 mi4 ma3") == "ji32k7au4a83"  # PASSWORD_WORDS_ANYWHERE since round 2
    assert zhuyin_keystrokes("mi4 ma3") == "au4a83"
    assert zhuyin_keystrokes("guan3 li3 yuan2") == "ej03xu3m06"
    assert russian_keystrokes("пароль") == "gfhjkm"
    assert hangul_keystrokes("비밀번호") == "qlalfqjsgh"
    assert read_zhuyin("Ej03xu3m06@2026") == ("Guanliyuan@2026", 1)
    assert read_zhuyin("Vu4wj/3ej03xu3m06!2026") == ("Xitongguanliyuan!2026", 1)
    assert read_tone_numbers("guan3li3yuan2") == ("guanliyuan", 3)
    assert pinyin_to_zhuyin("lve") == pinyin_to_zhuyin("lue") == "ㄌㄩㄝ"
    for keys in ("ji32k7au4a83", "au4a83", "gfhjkm", "qlalfqjsgh"):
        assert keys in config.PASSWORD_WORDS_ANYWHERE


def test_every_hanyu_syllable_round_trips_through_the_zhuyin_keyboard():
    for syllable in sorted(password_multilingual.PINYIN_SYLLABLES):
        keys = zhuyin_keystrokes(f"{syllable}3 {syllable}4")
        assert read_zhuyin(keys)[0] == syllable + syllable, (syllable, keys)


# --- 3. Taiwan names ------------------------------------------------------------------------------------------------
# Given-name syllables common in Taiwan (Wade-Giles / passport spellings and pinyin), the auditors' class (Q9-2
# "Chen-Chihwei-2026!"). A name made of rare syllables with a full date can still reach 10**12 (Known_Defects.md).
GIVEN_NAME_SYLLABLES = (
    "chih", "wei", "hsin", "yi", "ting", "ya", "chun", "hui", "mei", "ling", "chia", "hao", "yu", "jung", "cheng",
    "hung", "kuan", "tzu", "hsuan", "pei", "shu", "wen", "chen", "yen", "fang", "ming", "chieh", "han", "an", "hua",
    "jie", "jia", "hong", "zhi", "xin", "yun", "chi", "li", "ping", "kai", "chien", "tsung", "yao", "po", "yung",
    "hsiang", "ching", "ju", "en", "yin", "lin", "che", "jen", "kang", "hsien", "lung", "feng", "tai", "sheng", "chiao",
)


# The auditors' Taiwan-name class (Q9-2 battery "tw_name+year": 20 surnames x 15 given names, a year) with love numbers
# added and ten generated variants of every name: 250 of the auditors' 300 were accepted before round 4.
AUDITOR_SURNAMES = ("chen", "lin", "huang", "chang", "lee", "wang", "wu", "liu", "tsai", "yang", "hsu", "cheng",
                    "hsieh", "kuo", "hung", "chiu", "tseng", "liao", "lai", "chou")
AUDITOR_GIVEN_NAMES = ("yating", "zhihao", "chihwei", "shuhui", "yuting", "chiahao", "weiting", "jiahui", "minghua",
                       "yichen", "pinyu", "tzuyu", "kuanyu", "hsinyi", "chunhui")
# More given names common in Taiwan, with every surname spelling of the round-4 table.
MORE_GIVEN_NAMES = AUDITOR_GIVEN_NAMES + ("yuhsuan", "chiahui", "shuting", "yijun", "chengen", "junhao", "yuchen",
                                          "hsinyu", "peiyu", "tingyu", "weichen", "chihhao", "yuhan", "tzuhan", "chiayi")
NAME_TAILS = ("1985", "1990", "1995", "1998", "2000", "2026", "520", "1314")


def test_q9_2_the_auditors_taiwan_name_class_is_refused():
    rng = random.Random(9203)
    values = [
        f"{surname.capitalize()}{rng.choice(('',) + tuple(SEPARATORS))}{given.capitalize()}"
        f"{rng.choice(('', '@', '-'))}{rng.choice(NAME_TAILS)}{rng.choice(('', '!'))}"
        for _ in range(10) for surname in AUDITOR_SURNAMES for given in AUDITOR_GIVEN_NAMES
    ]
    assert _accepted(values) == []


def test_q9_2_every_surname_spelling_with_a_common_given_name_is_almost_always_refused():
    rng = random.Random(9206)
    surnames = sorted({spelling for group in TAIWAN_SURNAMES for spelling in group})
    values = [
        f"{rng.choice(surnames).capitalize()}{rng.choice(SEPARATORS)}{rng.choice(MORE_GIVEN_NAMES).capitalize()}"
        f"{rng.choice(('',) + tuple(SEPARATORS))}{rng.choice(NAME_TAILS + YEARS)}{rng.choice(('', '!'))}"
        for _ in range(600)
    ]
    accepted = _accepted(values)
    # Measured: 545 of 600 accepted before round 4, 26 after (a surname past the 40 most common with three different
    # symbols, 10**12 to 10**12.5; Known_Defects.md MS-D101). With the short-word floor on surnames: 68 of 600.
    assert len(accepted) <= 30, accepted


def test_q9_2_known_residual_rare_given_names_with_a_full_date_stay_bounded():
    # Known_Defects.md MS-D101: two random name syllables with a month-day or a full date and two symbols cost
    # 10**12 to 10**14 in the composition estimate and are accepted; this bounds the residual so it cannot grow.
    rng = random.Random(9203)
    values = []
    for _ in range(300):
        surname = rng.choice(rng.choice(TAIWAN_SURNAMES[:40]))
        name = rng.choice(GIVEN_NAME_SYLLABLES) + rng.choice(GIVEN_NAME_SYLLABLES)
        tail = rng.choice(YEARS + ("0512", "1225", "1314", "520", "19900101"))
        value = f"{surname.capitalize()}{rng.choice(SEPARATORS)}{name.capitalize()}{rng.choice(SEPARATORS)}{tail}"
        values.append(value + rng.choice(("", "!")))
    accepted = _accepted(values)
    assert len(accepted) <= 55, accepted  # measured 51 of 300 (all with a month-day or full date, 1 with "520")
    assert all(not value.rstrip("!")[-4:].isdigit() or value.rstrip("!")[-4:] not in YEARS for value in accepted)


def test_syllable_runs_are_read_only_when_the_whole_run_is_syllables():
    assert syllables_of("chihwei") == ["chih", "wei"]
    assert syllables_of("guanliyuan") == ["guan", "li", "yuan"]
    assert syllables_of("hsuheat") is None


# --- 4. numbers that mean something, dates --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "digits",
    ["520", "1314", "5201314", "1314520", "19900101", "900101", "0750118", "1131225", "0101", "111111", "13579",
     "246810", "8888"],
)
def test_r9_1_meaningful_numbers_are_cheap_in_the_composition_estimate(digits):
    assert password_composition._digit_guesses(digits, 2026) <= 10 ** max(3, len(digits) - 1)


def test_r9_1_words_with_love_numbers_or_dates_are_refused():
    rng = random.Random(9204)
    words = ["Laogong", "Baobei", "Woaini", "Taiwan", "Summer", "Dragon", "Mickey", "Monkey", "Jessica", "Taipei"]
    numbers = ["520", "1314", "5201314", "1314520", "19900101", "0750118", "1131225", "0912", "1225"]
    values = [f"{rng.choice(words)}{rng.choice(SEPARATORS)}{rng.choice(numbers)}{rng.choice(('', '!', '@'))}"
              for _ in range(150)]
    assert _accepted(values) == []


# --- 5. look-alike letters, romanisation, l33t ----------------------------------------------------------------------
_CONFUSABLE_SCRIPTS = {
    "cyrillic": {"a": "а", "c": "с", "e": "е", "o": "о", "p": "р", "s": "ѕ", "x": "х", "y": "у", "i": "і"},
    "greek": {"a": "α", "o": "ο", "p": "ρ", "i": "ι", "k": "κ", "n": "η", "t": "τ", "u": "υ"},
    "cherokee": {"P": "Ꮲ", "A": "Ꭺ", "S": "Ꮪ", "W": "Ꮃ", "R": "Ꮢ", "D": "Ꭰ", "T": "Ꭲ"},
    "math": {ch: chr(0x1D41A + ord(ch) - ord("a")) for ch in string.ascii_lowercase},
    "fullwidth": {ch: chr(0xFF41 + ord(ch) - ord("a")) for ch in string.ascii_lowercase},
}


@pytest.mark.parametrize("script", sorted(_CONFUSABLE_SCRIPTS))
def test_q9_2_listed_words_in_look_alike_letters_of_any_script_are_refused(script):
    rng = random.Random(f"look-{script}")
    table = _CONFUSABLE_SCRIPTS[script]
    words = ["password", "PASSWORD", "dragon", "princess", "monkey", "sunshine", "starwars", "qwerty", "shadow"]
    values = []
    for _ in range(40):
        word = rng.choice(words)
        swapped = "".join(table.get(ch, ch) if rng.random() < 0.7 else ch for ch in word)
        if swapped == word:
            swapped = "".join(table.get(ch, ch) for ch in word)
        values.append(swapped + rng.choice(SEPARATORS) + rng.choice(YEARS))
    assert _accepted(values) == []


def test_the_confusables_table_reads_the_auditors_examples():
    assert read_lookalikes("ᏢᎪᏚᏚᎳOᏒᎠ").lower() == "password"
    assert read_lookalikes("Ρаѕѕwоrd").lower() == "password"


@pytest.mark.parametrize("word", ["Секрет", "Доступ", "Привет", "Любовь", "καλημερα", "Ελλαδα", "αγαπη", "Пароль"])
def test_q9_2_cyrillic_and_greek_words_are_read_in_latin_letters(word):
    roman, runs = romanise(word)
    assert runs == 1 and roman.isascii()
    assert password_policy_issue(f"{word}-2026!!") is not None


def test_q9_2_advanced_l33t_is_read():
    # the second number is the price of the reading (a power of 2): 1 per common token, 2 per sequence, 3 per rare one
    assert ("princess2026!", 7) in l33t_readings("|>r|nc3s$2026!")
    assert ("password", 10) in l33t_readings("p/\\s5\\/\\/0|2|)")
    assert ("finance2026!", 6) in l33t_readings("f||\\|@nce2026!")
    assert l33t_readings("@dmin2026") == [("admin2026", 1)]
    assert l33t_readings("Admin1990") == [("Admin1990", 0)]  # a number after a word stays a number
    rng = random.Random(9205)
    table = {"a": ["4", "@", "/\\"], "e": ["3"], "i": ["1", "!"], "o": ["0", "()"], "s": ["5", "$"], "t": ["7", "+"],
             "l": ["|_", "1"], "d": ["|)"], "n": ["|\\|"], "m": ["|\\/|"], "w": ["\\/\\/"], "k": ["|<"]}
    words = ["password", "princess", "monkey", "dragon", "football", "michael", "starwars", "shadow", "master"]
    values = []
    for _ in range(80):
        word = rng.choice(words)
        values.append("".join(rng.choice(table[ch]) if ch in table and rng.random() < 0.6 else ch for ch in word)
                      + rng.choice(("2026!", "!2025", "#2027")))
    refused = _accepted(values)
    assert len(refused) <= 4, refused


# --- 6. role words in other languages -------------------------------------------------------------------------------
def test_q9_2_role_words_in_other_languages_and_their_keystrokes_are_refused():
    rng = random.Random(9206)
    words = list(password_multilingual.multilingual_role_words())
    values = [_decorate(rng, word) for word in words if len(word) >= 3]
    refused = _accepted(values)
    assert refused == []


# --- 7. random passwords --------------------------------------------------------------------------------------------
@pytest.mark.parametrize("length", [12, 14, 16, 20])
def test_random_passwords_are_not_refused_by_the_readings(length):
    """The readings (l33t, Zhuyin, tone numbers, romanisation) and the new word lists add no refusal of random
    passwords: _round3_issue (every rule that uses them) refuses none of 1000 at each length (another seed than the
    round-3 test of the same rule)."""
    rng = random.Random(4000 + length)
    alphabet = string.ascii_letters + string.digits + string.punctuation
    values = ["".join(rng.choice(alphabet) for _ in range(length)) for _ in range(1000)]
    assert [value for value in values if _round3_issue(value) is not None] == []


def test_random_letters_and_digits_are_not_refused_by_the_readings():
    rng = random.Random(4100)
    alphabet = string.ascii_letters + string.digits
    values = ["".join(rng.choice(alphabet) for _ in range(16)) for _ in range(1000)]
    assert [value for value in values if _round3_issue(value) is not None] == []


def test_new_dictionaries_cannot_cut_a_random_run_into_short_words():
    known = frozenset()
    assert password_composition._word_rank("hsu", known, whole=True) is not None
    assert password_composition._word_rank("hsu", known, whole=False) is None
    assert password_composition._word_rank("heat", known, whole=False) is not None


# --- 8. R9-7: the word rules on other spellings -------------------------------------------------------------------
def test_r9_7_the_word_rules_run_on_every_other_spelling():
    """Mutation M17 (the word rules no longer run on other spellings) passed every test in round 3, because the
    composition estimate and the breached list refused the same values. Here the typed value passes the rules of
    rounds 1 and 2 only through the look-alike letters, and its strong random tail keeps the estimate and the list
    quiet: only the word rules on the look-alike spelling ("example") refuse it in _round3_issue."""
    rng = random.Random(9207)
    table = _CONFUSABLE_SCRIPTS["cyrillic"]
    checked = 0
    for _ in range(25):
        swapped = "".join(table.get(ch, ch) if rng.random() < 0.8 else ch for ch in DEFAULT_ADMIN_PASSWORD)
        tail = "".join(rng.choice(string.ascii_letters + string.digits + "#%^") for _ in range(10))
        value = swapped + tail
        if swapped == DEFAULT_ADMIN_PASSWORD:
            continue
        assert _round3_issue(value) == "example", value
        checked += 1
    assert checked >= 20


# --- 9. control characters, the role hook, the data files -----------------------------------------------------------
@pytest.mark.parametrize("value", ["Abc\x00defgh1!", "Abc\ud800defgh1!", "Tab\tTab-2026!xyz", "Del\x7fdel-2026!", "\x85Next-2026!"])
def test_r9_5_control_characters_and_lone_surrogates_are_refused_by_the_policy(value):
    assert invalid_password_characters(value)
    assert password_policy_issue(value) == "invalid_characters"
    assert value not in config.password_policy_message("invalid_characters")


def test_the_role_hook_is_the_one_place_for_a_role_rule_and_every_call_site_passes_the_role(monkeypatch):
    seen = []
    monkeypatch.setattr(config, "role_password_issue", lambda password, role: seen.append(role))
    strong = "Zt4-" + "9f3a1c7e5b2d8a64" + "-Pm"
    assert account_password_issue(strong, email="a@example.com", name="A", role="SECURITY") is None
    assert config.admin_password_issue(strong) is None
    assert seen == ["SECURITY", "ADMIN"]
    from pathlib import Path

    backend = Path(config.__file__).resolve().parents[2]
    for path, needle in [
        ("app/api/routers/auth.py", "role=user.role"),
        ("app/api/routers/auth.py", "role=RoleCode.EMPLOYEE.value"),
        ("app/api/routers/users.py", "role=payload.role"),
        ("app/api/routers/users.py", "role=entity.role"),
        ("app/cli.py", "role=user.role"),
        ("app/api/deps.py", "role=role"),
    ]:
        assert needle in (backend / path).read_text(encoding="utf-8"), (path, needle)


@pytest.mark.parametrize(
    ("module", "path_name", "loader"),
    [
        (password_composition, "PASSWORD_LEXICON", password_composition.password_lexicon),
        (password_forms, "CONFUSABLES_TABLE", password_forms.unicode_confusables),
    ],
)
def test_an_altered_data_file_refuses_every_password(module, path_name, loader, tmp_path, monkeypatch):
    original = getattr(module, path_name)
    altered = tmp_path / original.name
    altered.write_bytes(original.read_bytes() + b"\n")
    loader.cache_clear()
    password_composition._added_dictionaries.cache_clear()
    monkeypatch.setattr(module, path_name, altered)
    try:
        assert _round3_issue("Zt4-9f3a1c7e5b2d8a64-Pm") == "common_list_unavailable"
    finally:
        monkeypatch.setattr(module, path_name, original)
        loader.cache_clear()
        password_composition._added_dictionaries.cache_clear()


def test_the_data_files_match_their_pinned_hashes_and_build_scripts():
    lexicon = password_composition.PASSWORD_LEXICON.read_bytes()
    assert hashlib.sha256(lexicon).hexdigest() == password_composition.LEXICON_FILE_SHA256
    table = password_forms.CONFUSABLES_TABLE.read_bytes()
    assert hashlib.sha256(table).hexdigest() == password_forms.CONFUSABLES_TABLE_SHA256
    licence = (password_forms.CONFUSABLES_TABLE.parent / "THIRD_PARTY_DATA.md").read_text(encoding="utf-8")
    assert "Unicode" in licence and "confusable_homoglyphs" in licence


def test_worst_case_time_of_the_new_readings():
    values = [
        "ej03" * 30,
        "|\\/|" * 25 + "|" * 20,
        "|1!" * 40,
        "".join(chr(0x13A0 + i % 80) for i in range(120)),
        "Ж" * 60 + "ψ" * 60,
        "guan3li3" * 15,
        "5201314" * 17,
    ]
    for value in values:
        start = time.perf_counter()
        password_policy_issue(value)
        assert time.perf_counter() - start < 2.0, value[:20]


def test_every_spelling_starts_with_the_canonical_form():
    for value in ["Ej03xu3m06@2026", "P@ssw0rd", "Секрет-2026", "guan3li3yuan2"]:
        forms = spellings(canonical_secret(value), value)
        assert forms[0].text == canonical_secret(value) and forms[0].factor == 1.0
        assert all(form.factor >= 1.0 for form in forms)
