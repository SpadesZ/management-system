# File Path: backend/app/core/password_composition.py
# Timestamp: 2026-12-19T23:00:00+08:00
# Version: v0.3
#
# Round 3 of the S1 root-cause fix (M0 audit round 8: O8-2, P8-1, P8-2, P8-3, P8-4).
#
# Root cause found in round 8: every rule of the password policy compared the password as typed (SASLprep canonical
# form, case-folded) and the strength estimate was zxcvbn's. Both missed the same thing an attacker does not miss:
#   1. Other spellings of the same words. "Coração2026!!" is "Coracao2026!!" (on the breached list) with accents;
#      "Pаsswоrd2026!" uses two Cyrillic letters that look like Latin ones; "nimdA-metsyS-2026" is DEFAULT_ADMIN_NAME
#      reversed. A person reads them as the common word, and so does a guessing tool.
#   2. Passwords built only from common parts. zxcvbn multiplies its estimate by the factorial of the number of parts
#      and counts every separator as brute force, so "Default-Pass-2026" (two words from its own lists, a separator
#      and a year) is estimated above 10^12 although every such combination of the 100 most common words can be
#      tried in about 10^5.4 guesses (O8-2: 94-97 % of them were accepted).
#
# This module gives (a) the other spellings every rule must also see (matching_forms) and (b) a second estimate for
# passwords made of common parts (composition_guesses_log10). The policy in app.core.config refuses a password when
# any spelling breaks a rule or when either estimate is under 10^12; nothing here can make a password pass that an
# earlier rule refuses.

import gzip
import hashlib
import math
import re
import unicodedata
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path


class PasswordDataError(RuntimeError):
    """A data file of the password policy is missing or does not match its pinned SHA-256; the policy then refuses
    every password (fail closed, like the breached list)."""

# ---------------------------------------------------------------------------------------------------------------
# Other spellings (P8-1, P8-3, P8-4).
# ---------------------------------------------------------------------------------------------------------------
# Latin letters that Unicode does not decompose into a base letter and a mark, written as the letters people type
# instead ("ß" is "ss" in German, "ł" is "l" in Polish). ß, ẞ and similar letters change the length of the text when
# case-folded (P8-3: "ß".casefold() == "ss" broke a per-character comparison), so every spelling below is built
# character by character and never assumes that one character stays one character.
# Capitals stay capitals, so that a word in capitals keeps one case ("ŁÓDŹ" -> "LODZ", not "lODZ").
_LATIN_LETTERS = {
    "ß": "ss", "ẞ": "SS", "ı": "i", "ĸ": "k", "ł": "l", "Ł": "L", "ŀ": "l", "Ŀ": "L", "ø": "o", "Ø": "O",
    "đ": "d", "Đ": "D", "ð": "d", "Ð": "D", "þ": "th", "Þ": "TH", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE",
    "ħ": "h", "Ħ": "H", "ŧ": "t", "Ŧ": "T", "ſ": "s", "ƒ": "f", "ɑ": "a", "ɡ": "g",
}

# Letters of other scripts that look like Latin letters (P8-4). Taken from the Unicode confusables data
# (UTS #39, confusables.txt) for the scripts a keyboard offers next to Latin: Cyrillic, Greek and Armenian, plus the
# Latin small capitals and a few IPA letters. Each maps to the Latin letter it is mistaken for. Only the look-alike
# letters are listed, so a real Cyrillic or Greek word keeps its own spelling (it is also checked as typed).
_CONFUSABLES = {
    # Cyrillic
    "а": "a", "А": "A", "в": "B", "В": "B", "с": "c", "С": "C", "е": "e", "Е": "E", "ё": "e", "Ё": "E",
    "һ": "h", "Һ": "H", "н": "H", "Н": "H", "і": "i", "І": "I", "ї": "i", "Ї": "I", "ј": "j", "Ј": "J",
    "к": "K", "К": "K", "м": "M", "М": "M", "о": "o", "О": "O", "р": "p", "Р": "P", "ѕ": "s", "Ѕ": "S",
    "т": "T", "Т": "T", "у": "y", "У": "Y", "х": "x", "Х": "X", "ԁ": "d", "ԛ": "q", "Ԛ": "Q", "ԝ": "w",
    "Ԝ": "W", "ӏ": "l", "Ӏ": "I", "ь": "b", "Ь": "b", "ɡ": "g", "ԍ": "G", "ү": "y", "Ү": "Y", "ӧ": "o",
    "ӓ": "a", "ӱ": "y", "ҫ": "c", "Ҫ": "C", "ԃ": "d", "ʏ": "y", "п": "n", "г": "r", "ш": "w", "Ш": "W",
    # Greek
    "α": "a", "Α": "A", "β": "B", "Β": "B", "ε": "e", "Ε": "E", "ζ": "Z", "Ζ": "Z", "η": "n", "Η": "H",
    "ι": "i", "Ι": "I", "κ": "k", "Κ": "K", "μ": "u", "Μ": "M", "ν": "v", "Ν": "N", "ο": "o", "Ο": "O",
    "ρ": "p", "Ρ": "P", "τ": "t", "Τ": "T", "υ": "u", "Υ": "Y", "χ": "x", "Χ": "X", "γ": "y", "ω": "w",
    "ϲ": "c", "Ϲ": "C", "ϳ": "j", "ϒ": "Y", "ς": "s", "σ": "o", "δ": "d", "ϵ": "e", "ϱ": "p", "ɩ": "i",
    # Armenian
    "օ": "o", "Օ": "O", "ս": "u", "Ս": "U", "ց": "g", "հ": "h", "ո": "n", "զ": "q", "ա": "w", "ե": "t",
    "Լ": "L", "Տ": "S", "Ց": "G", "ւ": "L",
    # Latin small capitals and IPA letters
    "ᴀ": "a", "ʙ": "b", "ᴄ": "c", "ᴅ": "d", "ᴇ": "e", "ɢ": "g", "ʜ": "h", "ɪ": "i", "ᴊ": "j", "ᴋ": "k",
    "ʟ": "l", "ᴍ": "m", "ɴ": "n", "ᴏ": "o", "ᴘ": "p", "ʀ": "r", "ꜱ": "s", "ᴛ": "t", "ᴜ": "u", "ᴠ": "v",
    "ᴡ": "w", "ᴢ": "z", "ɒ": "a", "ɛ": "e", "ɔ": "c", "ɐ": "a",
}
# A lowercase look-alike is read as a lowercase letter even where it looks like a small capital (Cyrillic "к", "н",
# "т"), so that a word written in lowercase keeps one case and is not counted as mixed case.
_CONFUSABLES = {key: (value.lower() if key.islower() else value) for key, value in _CONFUSABLES.items()}


def fold_accents(value: str) -> str:
    """The value with accents and other combining marks removed (NFKD, marks dropped) and the Latin letters that do
    not decompose written as plain letters: "Coração" -> "Coracao", "Fenerbahçe" -> "Fenerbahce", "Straße" ->
    "Strasse", "Zażółć" -> "Zazolc"."""
    out = []
    for ch in value:
        ch = _LATIN_LETTERS.get(ch, ch)
        decomposed = unicodedata.normalize("NFKD", ch)
        out.append("".join(part for part in decomposed if not unicodedata.combining(part)))
    return "".join(out)


def fold_confusables(value: str) -> str:
    """The value with letters of other scripts that look like Latin letters replaced by those Latin letters
    ("Pаsswоrd" with a Cyrillic а and о -> "Password"). The table is applied before fold_accents as well as after it,
    because NFKD itself turns some look-alikes into other letters ("Ϲ", which looks like "C", into "Σ")."""
    before = "".join(_CONFUSABLES.get(ch, ch) for ch in value)
    return "".join(_CONFUSABLES.get(ch, ch) for ch in fold_accents(before))


def matching_forms(canonical: str, typed_folded: str | None = None) -> list[str]:
    """Every spelling of a password that the rules must check: the canonical form itself, then (only when they
    differ) the form without accents and the form with look-alike letters read as Latin. typed_folded is the
    look-alike form of the password as typed, put through the same canonical form: the canonical form (NFKC) itself
    turns some look-alikes into other letters first ("ϲ", a Greek letter that looks like "c", becomes the final
    sigma "ς"), so the look-alike reading has to start from the typed text too. Reversed text is checked by the
    rules that match words (context words, the composition estimate, the breached list), not here."""
    forms = [canonical]
    for form in (fold_accents(canonical), fold_confusables(canonical), typed_folded):
        if form and form not in forms:
            forms.append(form)
    return forms


# ---------------------------------------------------------------------------------------------------------------
# Composition estimate (O8-2). A password is split into parts: runs of letters (also split where a lowercase letter
# is followed by an uppercase one, "HelloWorld" -> Hello, World), runs of digits and runs of other characters. The
# estimate is the number of guesses an attacker needs who builds passwords from ranked word lists, years, short
# numbers and separators, in the zxcvbn manner but without zxcvbn's factorial multiplier:
#   - letters: the cheapest way to write the run as a sequence of words, each costing its rank in the zxcvbn
#     frequency lists (passwords, English Wikipedia, names, surnames, TV and film), or rank 1 for a word the attacker
#     knows here (context words: account email and name, admin name and email, role and product names, example
#     values) or the word "password" in another language; a word written backwards costs twice its rank; a letter
#     that is no word costs 26 (another script: 100). A whole run on the breached list costs at most the list's size.
#     Capitals: first letter or all letters x2, other mixes as zxcvbn counts them; when every word has the same
#     capitals ("Hello-World", "HELLO-WORLD") the x2 is counted once, as one rule;
#   - digits: a year max(|year - this year|, 20) (zxcvbn's rule), two digits 100, otherwise 10 per digit;
#   - other characters: a common separator 10, any other symbol 33, a symbol already used in the password 2;
#   - look-alike digits and symbols inside a word ("P@ssw0rd", "Tr4il") are also read as letters, x2 each;
#   - the product is multiplied by TEMPLATE_GUESSES for the choice of pattern.
# Random passwords are unaffected (letters, digits and symbols each keep their brute-force cost); measured rates are
# in tests/unit/test_password_policy_round3.py.
# ---------------------------------------------------------------------------------------------------------------
COMMON_SEPARATORS = frozenset(" -_.!@#$%*&+=/~,:;?")
COMMON_SEPARATOR_GUESSES = 10
OTHER_SYMBOL_GUESSES = 33
REPEATED_SYMBOL_GUESSES = 2
ASCII_LETTER_GUESSES = 26
OTHER_LETTER_GUESSES = 100
TWO_DIGIT_GUESSES = 100
MIN_YEAR_SPACE = 20
REVERSED_WORD_FACTOR = 2
L33T_FACTOR = 2
TEMPLATE_GUESSES = 10
MAX_WORD_LENGTH = 24
KNOWN_WORD_RANK = 1
SHORT_WORD_GUESSES = 2000

# Round 7 (M0 audit round 11, U11-1): the value is split into runs by one class per character, decided once here:
# a decimal digit (str.isdecimal(), Unicode category Nd: exactly the characters int() reads), a letter
# (str.isalpha()), or anything else (a symbol). Before, the split was the regular expression
# [^\W\d_]+|\d+|[\W_]+ and the digit branch was chosen by str.isdigit(): 128 characters such as U+2783 (a circled
# digit four) are isdigit() but not decimal, matched the letter class of the expression, and a run that started with
# one went to the digit branch, where int() raised ValueError ("check_failed": strong passwords refused). Numeric
# characters that are neither decimal nor letters (Unicode No and Nl without a letter property: circled digits,
# superscripts, Roman numerals, Ethiopic numbers) are now symbols, so a run of letters next to one is read as the
# letters it is.
DIGIT_CLASS = "digit"
LETTER_CLASS = "letter"
SYMBOL_CLASS = "symbol"


def character_class(ch: str) -> str:
    if ch.isdecimal():
        return DIGIT_CLASS
    if ch.isalpha():
        return LETTER_CLASS
    return SYMBOL_CLASS


def split_runs(value: str) -> list[tuple[str, str]]:
    """value as (class, run) pairs, each run the longest stretch of characters of one class."""
    runs: list[tuple[str, str]] = []
    for ch in value:
        kind = character_class(ch)
        if runs and runs[-1][0] == kind:
            runs[-1] = (kind, runs[-1][1] + ch)
        else:
            runs.append((kind, ch))
    return runs


_CASE_BOUNDARY = re.compile(r"(?<=[a-z])(?=[A-Z])")
# Look-alike digits and symbols read as letters inside a word (the same table as app.core.config._LOOKALIKES).
_L33T = {"@": "a", "4": "a", "0": "o", "1": "i", "!": "i", "3": "e", "$": "s", "5": "s", "7": "t"}


# Round 4 (M0 audit round 9, Q9-2, R9-1): words beyond English. zxcvbn's lists are English, so "Sommer.Schatz.2024!!",
# "Gwanrija#2026!" (관리자, "admin", romanised) or "Laogong520@1314" were priced as random letters. Two more ranked lists
# are used: (1) the multilingual word list derived from the breached list (scripts/build_password_lexicon.py: every
# run of letters of a listed password that at least two listed passwords use, most frequent first; the rank is what
# an attacker who tries the most common password words first pays), (2) common Chinese password words and the
# most common Taiwan surnames (app.core.password_multilingual).
PASSWORD_LEXICON = Path(__file__).resolve().parent / "data" / "password_lexicon.txt.gz"
LEXICON_FILE_SHA256 = "a1ef4064d00a8e548fc3a12f313442906338e37f977c18850f44c52645e2ad66"


@lru_cache(maxsize=1)
def password_lexicon() -> dict[str, int]:
    try:
        raw = PASSWORD_LEXICON.read_bytes()
    except OSError as exc:
        raise PasswordDataError(f"{PASSWORD_LEXICON.name} is missing") from exc
    if hashlib.sha256(raw).hexdigest() != LEXICON_FILE_SHA256:
        raise PasswordDataError(f"{PASSWORD_LEXICON.name} does not match its pinned SHA-256")
    words = gzip.decompress(raw).decode("utf-8").split("\n")
    return {word: rank for rank, word in enumerate((word for word in words if word), start=1)}


@lru_cache(maxsize=1)
def _ranked_dictionaries() -> tuple[dict, ...]:
    from zxcvbn import matching

    return tuple(matching.RANKED_DICTIONARIES.values())


@lru_cache(maxsize=1)
def _added_dictionaries() -> tuple[tuple[dict, int], ...]:
    """The round-4 ranked lists, each marked True when it is the curated table whose short entries keep their rank."""
    from app.core.password_multilingual import multilingual_word_ranks

    return ((password_lexicon(), False), (multilingual_word_ranks(), True))


# A word of the round-4 lists (the breached-list lexicon and the Chinese words and surnames) shorter than
# MIN_ADDED_PIECE letters is used only when it is the whole run of letters ("Sky", "Hsu"): inside a longer run or as a
# piece split off at a capital, short entries ("nat", "hsu", "YUe") turn random letters into cheap words (round 4
# measured random passwords refused).
MIN_ADDED_PIECE = 4
# ... and a short entry of the breached-list lexicon costs at least SHORT_ADDED_WORD_GUESSES: the lexicon holds
# thousands of two- and three-letter fragments ("xq", "zzb"), and ranked by position every two- or three-letter run
# between symbols of a random password was almost free. The curated Taiwan surname and Chinese word table keeps its
# own ranks (about 70 surnames, most common first) when the run is written as a name is ("lin", "Lin", "LIN"): a floor
# there priced "Lin" like a random syllable and let "Lin_Shuhui-1998!" (the auditors' Taiwan-name class) through
# again (round 4 measured 13 of 300). Odd capitals ("cAI") keep the floor: random passwords are full of them.
SHORT_ADDED_WORD_GUESSES = 200  # the same as SYLLABLE_GUESSES below


def _word_rank(word: str, known: frozenset[str], whole: bool = True, name_case: bool = False) -> int | None:
    if word in known:
        return KNOWN_WORD_RANK
    best = None
    for ranked in _ranked_dictionaries():
        rank = ranked.get(word)
        if rank is not None and (best is None or rank < best):
            best = rank
    if whole or len(word) >= MIN_ADDED_PIECE:
        for ranked, curated in _added_dictionaries():
            rank = ranked.get(word)
            if rank is not None and len(word) < MIN_ADDED_PIECE and not (curated and name_case):
                rank = max(rank, SHORT_ADDED_WORD_GUESSES)
            if rank is not None and (best is None or rank < best):
                best = rank
    return best


def _case_factor(run: str) -> float:
    letters = [ch for ch in run if ch.isalpha()]
    upper = sum(1 for ch in letters if ch.isupper())
    lower = sum(1 for ch in letters if ch.islower())
    if upper == 0:
        return 1.0
    if lower == 0 or (upper == 1 and letters[0].isupper()):
        return 2.0
    # zxcvbn's uppercase variations: choose which of the letters are capitals (the smaller group).
    total = len(letters)
    return float(sum(math.comb(total, k) for k in range(1, min(upper, lower) + 1)))


# Round 4 (Q9-2, R9-1): a run of letters made only of romanised Mandarin syllables ("Guanliyuan", "Chihwei",
# "Wangxiaoming") is pinyin or a Taiwan name, and an attacker builds it from syllables, not letters: each syllable
# costs SYLLABLE_GUESSES. There are about 410 syllables without tones, far from equally frequent; 200 (about 7.6 bits)
# is charged per syllable. Only runs that are wholly syllables are read this way, so a random run of letters keeps its
# brute-force price.
SYLLABLE_GUESSES = 200


def _letter_run_guesses(run: str, known: frozenset[str], on_common_list, whole_run: bool = True) -> float:
    """whole_run: run is a whole run of letters of the password (not a piece split off at a capital)."""
    from app.core.password_multilingual import ROMANIZED_SYLLABLES, syllables_of

    low = run.lower()
    size = len(low)
    syllable_run = low.isascii() and syllables_of(low) is not None
    name_case = run.islower() or run.isupper() or (run[:1].isupper() and run[1:].islower())
    best = [1.0] + [math.inf] * size
    for end in range(1, size + 1):
        for start in range(max(0, end - MAX_WORD_LENGTH), end):
            piece = low[start:end]
            if len(piece) == 1:
                cost = ASCII_LETTER_GUESSES if piece.isascii() else OTHER_LETTER_GUESSES
            else:
                cost = math.inf
            if syllable_run and piece in ROMANIZED_SYLLABLES:
                cost = min(cost, SYLLABLE_GUESSES)
            whole = whole_run and start == 0 and end == size
            rank = _word_rank(piece, known, whole, whole and name_case)
            if rank is not None:
                cost = min(cost, rank)
            if len(piece) >= 3:
                reversed_rank = _word_rank(piece[::-1], known, whole)
                if reversed_rank is not None:
                    cost = min(cost, REVERSED_WORD_FACTOR * reversed_rank)
            if best[start] * cost < best[end]:
                best[end] = best[start] * cost
    guesses = best[size]
    if size == 3 and low.isascii():
        # A whole three-letter word ("Sky", "Tea", "Pro"): the zxcvbn lists leave most of them out, and there are
        # only about SHORT_WORD_GUESSES three-letter words and abbreviations in common use.
        guesses = min(guesses, float(SHORT_WORD_GUESSES))
    if on_common_list is not None and size >= 4:
        size_bound = on_common_list(low) or on_common_list(low[::-1])
        if size_bound:
            guesses = min(guesses, float(size_bound))
    return guesses * _case_factor(run)


def _year_guesses(digits: str, reference_year: int) -> float | None:
    if len(digits) == 4 and 1900 <= int(digits) <= 2099:
        return float(max(abs(int(digits) - reference_year), MIN_YEAR_SPACE))
    return None


# Round 4 (Q9-2, R9-1): digits are read as an attacker writes them, not only as years. A run of digits is split into
# the cheapest sequence of: years, numbers that mean something ("520" and "1314" are "I love you" and "for a lifetime"
# in Chinese, "5201314" both; lucky numbers; keypad patterns), one digit repeated, digits in order, dates (MMDD,
# YYMMDD, YYYYMMDD in the usual orders, and the Taiwan (ROC) calendar yyyMMDD), Taiwan mobile numbers (09 and 8 digits),
# and single digits (10 each). Before, every run that was not a year cost 10 per digit: "19900101" 10^8 instead of
# about 2 x 10^5.
KNOWN_NUMBERS = (
    "520", "521", "1314", "5201314", "1314520", "5211314", "584520", "9420", "7758521", "3344", "168", "1688", "518",
    "5418", "530", "1711", "2580", "147258369", "159357", "147258", "258369", "963852741", "741852963", "007", "911",
    "101", "1111", "1212", "2468", "13579", "0000",
)
KNOWN_NUMBER_GUESSES = 50
DIGIT_RUN_GUESSES_PER_LENGTH = 10  # one digit repeated: which digit, and how many times
SEQUENCE_GUESSES_PER_LENGTH = 20  # digits in order: start, direction, length
DATE_DAYS = 366
DATE_ORDERS = 3
CENTURY_YEARS = 100
TWO_CENTURY_YEARS = 200
ROC_YEARS = 130
TAIWAN_MOBILE_GUESSES = 10**8
MAX_DIGIT_PIECE = 12


def _valid_month_day(month: int, day: int) -> bool:
    return 1 <= month <= 12 and 1 <= day <= 31


def _date_guesses(piece: str) -> float | None:
    size = len(piece)
    if size == 4 and (_valid_month_day(int(piece[:2]), int(piece[2:])) or _valid_month_day(int(piece[2:]), int(piece[:2]))):
        return float(DATE_DAYS * 2)
    if size == 6:
        a, b, c = int(piece[:2]), int(piece[2:4]), int(piece[4:])
        if _valid_month_day(b, c) or _valid_month_day(b, a) or _valid_month_day(a, b):
            return float(CENTURY_YEARS * DATE_DAYS * DATE_ORDERS)
    if size == 7 and 1 <= int(piece[:3]) <= ROC_YEARS and _valid_month_day(int(piece[3:5]), int(piece[5:])):
        return float(ROC_YEARS * DATE_DAYS)
    if size == 8:
        head, tail = int(piece[:4]), int(piece[4:])
        if (1900 <= head <= 2099 and _valid_month_day(int(piece[4:6]), int(piece[6:]))) or (
            1900 <= tail <= 2099
            and (_valid_month_day(int(piece[2:4]), int(piece[:2])) or _valid_month_day(int(piece[:2]), int(piece[2:4])))
        ):
            return float(TWO_CENTURY_YEARS * DATE_DAYS * DATE_ORDERS)
    return None


def _digit_piece_guesses(piece: str, reference_year: int) -> float:
    size = len(piece)
    costs = [10.0**size]
    year = _year_guesses(piece, reference_year)
    if year is not None:
        costs.append(year)
    if size == 2:
        costs.append(float(TWO_DIGIT_GUESSES))
    if piece in KNOWN_NUMBERS:
        costs.append(float(KNOWN_NUMBER_GUESSES))
    if size >= 3 and len(set(piece)) == 1:
        costs.append(float(DIGIT_RUN_GUESSES_PER_LENGTH * size))
    if size >= 3:
        steps = {(int(b) - int(a)) % 10 for a, b in zip(piece, piece[1:])}
        if steps in ({1}, {9}):
            costs.append(float(SEQUENCE_GUESSES_PER_LENGTH * size))
    date = _date_guesses(piece)
    if date is not None:
        costs.append(date)
    if (size == 10 and piece.startswith("09")) or (size == 12 and piece.startswith("8869")):
        costs.append(float(TAIWAN_MOBILE_GUESSES))
    return min(costs)


def _digit_guesses(digits: str, reference_year: int) -> float:
    """The cheapest way to write a run of digits as the pieces above."""
    size = len(digits)
    best = [1.0] + [math.inf] * size
    for end in range(1, size + 1):
        for start in range(max(0, end - MAX_DIGIT_PIECE), end):
            cost = best[start] * _digit_piece_guesses(digits[start:end], reference_year)
            if cost < best[end]:
                best[end] = cost
    return best[size]


def _read_l33t(value: str) -> tuple[str, int]:
    """The value with look-alike digits and symbols read as letters where they stand between two letters (or between
    a letter and another look-alike inside the same word), and how many were read."""
    chars = list(value)
    count = 0
    index = 0
    while index < len(chars):
        if chars[index] in _L33T:
            end = index
            while end < len(chars) and chars[end] in _L33T:
                end += 1
            before = index > 0 and chars[index - 1].isalpha()
            after = end < len(chars) and chars[end].isalpha()
            if before and after:
                for position in range(index, end):
                    chars[position] = _L33T[chars[position]]
                    count += 1
            index = end
        else:
            index += 1
    return "".join(chars), count


def _one_case_pattern(words: list[str]) -> bool:
    """True when every word has the same capitals: all lowercase, all capitalised ("Hello", "World") or all in
    capitals. One rule ("capitalise every word") then covers them all and is counted once."""
    patterns = set()
    for word in words:
        if word.islower():
            patterns.add("lower")
        elif word.isupper():
            patterns.add("upper")
        elif word[:1].isupper() and word[1:].islower():
            patterns.add("title")
        else:
            return False
    return len(patterns) == 1


def _composition_guesses(value: str, known: frozenset[str], on_common_list, reference_year: int) -> float:
    guesses = float(TEMPLATE_GUESSES)
    seen_symbols: set[str] = set()
    words: list[str] = []
    for kind, part in split_runs(value):
        if kind == DIGIT_CLASS:
            guesses *= _digit_guesses(part, reference_year)
        elif kind == LETTER_CLASS:
            # A run of letters is read either whole ("nimdA" is "Admin" backwards) or split where a lowercase letter
            # is followed by a capital ("HelloWorld"), whichever is cheaper.
            split = [word for word in _CASE_BOUNDARY.sub(" ", part).split(" ") if word]
            whole = _letter_run_guesses(part, known, on_common_list)
            pieces = math.prod(_letter_run_guesses(word, known, on_common_list, len(split) == 1) for word in split)
            if len(split) > 1 and pieces < whole:
                guesses *= pieces
                words.extend(split)
            else:
                guesses *= whole
                words.append(part)
        else:
            for ch in part:
                if ch in seen_symbols:
                    guesses *= REPEATED_SYMBOL_GUESSES
                else:
                    seen_symbols.add(ch)
                    guesses *= COMMON_SEPARATOR_GUESSES if ch in COMMON_SEPARATORS else OTHER_SYMBOL_GUESSES
    if len(words) > 1 and _one_case_pattern(words):
        # Each word was charged its own capitals factor; one pattern for all of them is one choice.
        guesses /= math.prod(_case_factor(word) for word in words[1:])
    return guesses


def composition_guesses_log10(value: str, known_words=(), on_common_list=None, reference_year: int | None = None) -> float:
    """log10 of the composition estimate of value (see above). known_words: words the attacker knows here (compared
    in lower case). on_common_list: a function that returns a rank bound (the list size) for a lowercase word on the
    breached list, or 0/None."""
    if not value:
        return 0.0
    known = frozenset(word.lower() for word in known_words if word)
    year = reference_year if reference_year is not None else datetime.now(UTC).year
    plain = _composition_guesses(value, known, on_common_list, year)
    read, count = _read_l33t(value)
    if count:
        plain = min(plain, _composition_guesses(read, known, on_common_list, year) * (L33T_FACTOR ** count))
    return math.log10(max(plain, 1.0))
