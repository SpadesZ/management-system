# File Path: backend/app/core/password_composition.py
# Timestamp: 2026-12-17T22:00:00+08:00
# Version: v0.1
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

import math
import re
import unicodedata
from datetime import UTC, datetime
from functools import lru_cache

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

_PARTS = re.compile(r"[^\W\d_]+|\d+|[\W_]+")
_CASE_BOUNDARY = re.compile(r"(?<=[a-z])(?=[A-Z])")
# Look-alike digits and symbols read as letters inside a word (the same table as app.core.config._LOOKALIKES).
_L33T = {"@": "a", "4": "a", "0": "o", "1": "i", "!": "i", "3": "e", "$": "s", "5": "s", "7": "t"}


@lru_cache(maxsize=1)
def _ranked_dictionaries() -> tuple[dict, ...]:
    from zxcvbn import matching

    return tuple(matching.RANKED_DICTIONARIES.values())


def _word_rank(word: str, known: frozenset[str]) -> int | None:
    if word in known:
        return KNOWN_WORD_RANK
    best = None
    for ranked in _ranked_dictionaries():
        rank = ranked.get(word)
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


def _letter_run_guesses(run: str, known: frozenset[str], on_common_list) -> float:
    low = run.lower()
    size = len(low)
    best = [1.0] + [math.inf] * size
    for end in range(1, size + 1):
        for start in range(max(0, end - MAX_WORD_LENGTH), end):
            piece = low[start:end]
            if len(piece) == 1:
                cost = ASCII_LETTER_GUESSES if piece.isascii() else OTHER_LETTER_GUESSES
            else:
                cost = math.inf
            rank = _word_rank(piece, known)
            if rank is not None:
                cost = min(cost, rank)
            if len(piece) >= 3:
                reversed_rank = _word_rank(piece[::-1], known)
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


def _digit_guesses(digits: str, reference_year: int) -> float:
    year = _year_guesses(digits, reference_year)
    if year is not None:
        return year
    if len(digits) == 2:
        return float(TWO_DIGIT_GUESSES)
    return 10.0 ** len(digits)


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
    for part in _PARTS.findall(value):
        if part[0].isdigit():
            guesses *= _digit_guesses(part, reference_year)
        elif part[0].isalpha():
            # A run of letters is read either whole ("nimdA" is "Admin" backwards) or split where a lowercase letter
            # is followed by a capital ("HelloWorld"), whichever is cheaper.
            split = [word for word in _CASE_BOUNDARY.sub(" ", part).split(" ") if word]
            whole = _letter_run_guesses(part, known, on_common_list)
            pieces = math.prod(_letter_run_guesses(word, known, on_common_list) for word in split)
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
