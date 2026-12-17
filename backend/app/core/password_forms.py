# File Path: backend/app/core/password_forms.py
# Timestamp: 2026-12-18T02:00:00+08:00
# Version: v0.1
#
# The one normaliser of the password policy (round 4 of the S1 root-cause fix, M0 audit round 9: R9-2, Q9-2, R9-1).
#
# Root cause found in round 9: each rule normalised the password in its own way. The breached-list rule removed digits
# and symbols only at the start and the end, so a listed password with a separator inside ("Wo-ai-ni-5201314" is the
# listed "woaini5201314", "Correct.Horse.Battery.Staple" is the listed "correcthorsebatterystaple") was accepted; the
# look-alike table covered Cyrillic, Greek and Armenian but not Cherokee or Lisu ("ᏢᎪᏚᏚᎳOᏒᎠ2026!"); l33t was read only
# one character at a time between two letters ("p/\s5\/\/0|2|)"); text typed on a Zhuyin keyboard or pinyin with tone
# numbers was not read at all. Each round fixed the rule the auditors had used, and the next round used another one.
#
# Now every rule gets its spellings from here:
#   spellings(password)  every reading of the password (as typed; accents removed; look-alike letters of any script
#                        read as Latin; l33t read, also several characters for one letter; Zhuyin keystrokes read as
#                        pinyin; tone numbers removed), each with the factor an attacker pays to try that reading;
#   lookup_keys(text)    the keys under which one spelling is looked up in a list or dictionary: lower case, and with
#                        every character that is not a letter or digit removed, each also written backwards;
#   cover(text, words)   which characters of a spelling belong to a word of a list, found with and without separators.
# The breached list, the "password" word list, the context words and the composition estimate all use these, so a new
# spelling is added once, here, for every rule.

import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from app.core.password_composition import PasswordDataError, fold_accents, fold_confusables
from app.core.password_multilingual import read_tone_numbers, read_zhuyin, romanise

READING_FACTOR = 2  # an attacker who tries Zhuyin keystrokes or tone numbers as well pays at least twice
L33T_FACTOR = 2  # per character or sequence read as a letter, as in app.core.password_composition

# ---------------------------------------------------------------------------------------------------------------
# Look-alike letters of every script (Unicode UTS #39 confusables; scripts/build_confusables_table.py).
# ---------------------------------------------------------------------------------------------------------------
CONFUSABLES_TABLE = Path(__file__).resolve().parent / "data" / "confusables_latin.tsv"
CONFUSABLES_TABLE_SHA256 = "201c1b38db60cd8cacdb95d6aae2ee2193ec7a1a84e9873eac369fef2be5d160"


@lru_cache(maxsize=1)
def unicode_confusables() -> dict[str, str]:
    import hashlib

    try:
        raw = CONFUSABLES_TABLE.read_bytes()
    except OSError as exc:
        raise PasswordDataError(f"{CONFUSABLES_TABLE.name} is missing") from exc
    if hashlib.sha256(raw).hexdigest() != CONFUSABLES_TABLE_SHA256:
        raise PasswordDataError(f"{CONFUSABLES_TABLE.name} does not match its pinned SHA-256")
    table = {}
    for line in raw.decode("ascii").splitlines():
        code, target = line.split("\t")
        table[chr(int(code, 16))] = target
    return table


# Latin letters with a hook, stroke, bar, tail or curl ("ʂ", "ɍ", "ɗ", "ⱳ", "ɵ"): read from the character's Unicode
# name, so every such letter is covered, not only the ones in a table.
_LATIN_NAME = re.compile(
    r"LATIN (SMALL|CAPITAL) LETTER (?:(?:BARRED|DOTLESS|SMALL CAPITAL|SCRIPT|CLOSED|LONG|BELTED|TAILED|"
    r"MIDDLE-TILDE) )?([A-Z])(?: WITH .*)?"
)


@lru_cache(maxsize=4096)
def _latin_base(ch: str) -> str | None:
    match = _LATIN_NAME.fullmatch(unicodedata.name(ch, ""))
    if not match:
        return None
    letter = match.group(2)
    return letter if match.group(1) == "CAPITAL" else letter.lower()


def read_lookalikes(value: str) -> str:
    """Every character of another script that looks like an ASCII letter or digit, written as that letter: the hand
    table of app.core.password_composition first (it keeps lower and upper case apart), then the Unicode confusables
    and the Latin letters with hooks or strokes."""
    folded = fold_confusables(value)
    table = unicode_confusables()
    out = []
    for ch in folded:
        if ch.isascii():
            out.append(ch)
            continue
        out.append(table.get(ch) or _latin_base(ch) or ch)
    return "".join(out)


# ---------------------------------------------------------------------------------------------------------------
# l33t: single characters and sequences that stand for a letter.
# ---------------------------------------------------------------------------------------------------------------
_L33T_SEQUENCES = {
    "|\\/|": "m", "/\\/\\": "m", "|\\|": "n", "/\\/": "n", "\\/\\/": "w", "\\^/": "w", "|_|": "u", "(_)": "u",
    "\\_/": "u", "|-|": "h", "]-[": "h", "}{": "h", "|)": "d", "[)": "d", "|>": "pd", "|2": "r", "|?": "r", "|<": "k",
    "|{": "k", "|_": "l", "()": "o", "[]": "o", "<>": "o", "><": "x", "`/": "y", "'/": "y", "|3": "b", "|=": "f",
    "|*": "p", "|o": "p", "_|": "j", "\\/": "v", "/\\": "a", "^": "a",
}
_L33T_SINGLE = {
    "@": "a", "4": "a", "0": "o", "1": "il", "!": "il", "|": "li", "3": "e", "$": "s", "5": "s", "7": "t", "+": "t",
    "(": "c", "<": "c", "{": "c", "[": "c", "6": "g", "9": "g", "8": "b", "2": "z", "#": "h", "%": "x", "&": "e",
}
# A token that stands for more than one letter ("|>" is "p" or "d", "|" and "1" are "l" or "i") lists them all, the
# most common first; l33t_readings gives every combination, at most MAX_L33T_READINGS.
_SEQUENCE_LENGTHS = sorted({len(key) for key in _L33T_SEQUENCES}, reverse=True)
MAX_L33T_READINGS = 8
# The price of reading a token, as a power of L33T_FACTOR: the common substitutions of the round-3 reader cost 1, a
# sequence of symbols ("|\\/|") 2, a rarer single symbol ("{" for "c", "#" for "h") 3. A random password holds many
# symbols next to letters; priced low, their readings turned it into words (round 4 measured it).
_COMMON_L33T = frozenset("@4013!$57")
SEQUENCE_PRICE = 2
RARE_PRICE = 3


def _token_price(token: str) -> int:
    if len(token) > 1:
        return SEQUENCE_PRICE
    return 1 if token in _COMMON_L33T else RARE_PRICE
MIN_NUMBER_DIGITS = 3


def _l33t_tokens(value: str) -> list[tuple[str, str | None]]:
    """The value as tokens: (text, letter it stands for or None). Longest sequences first."""
    tokens: list[tuple[str, str | None]] = []
    index = 0
    while index < len(value):
        for length in _SEQUENCE_LENGTHS:
            piece = value[index : index + length]
            if len(piece) == length and piece in _L33T_SEQUENCES:
                tokens.append((piece, _L33T_SEQUENCES[piece]))
                index += length
                break
        else:
            ch = value[index]
            tokens.append((ch, _L33T_SINGLE.get(ch)))
            index += 1
    return tokens


def read_l33t(value: str) -> tuple[str, int]:
    """The first of l33t_readings (each token read as its most common letter)."""
    return l33t_readings(value)[0]


def l33t_readings(value: str) -> list[tuple[str, int]]:
    """The value with l33t read as letters, and the price of the reading (the sum of _token_price of every token read,
    a power of L33T_FACTOR); one entry for each combination of the
    letters an ambiguous token stands for (at most MAX_L33T_READINGS, the most common letters first). A run of l33t
    tokens is read when it stands between two letters; a run between a letter and the start or end of the password is
    read from the letter up to a number ("@dmin", "Admin!2026"; see below)."""
    tokens = _l33t_tokens(value)
    out: list[str | tuple[str, ...]] = [text for text, _ in tokens]
    count = 0
    index = 0
    while index < len(tokens):
        if tokens[index][1] is None:
            index += 1
            continue
        end = index
        while end < len(tokens) and tokens[end][1] is not None:
            end += 1
        before = index > 0 and tokens[index - 1][0].isalpha()
        after = end < len(tokens) and tokens[end][0].isalpha()
        run = tokens[index:end]
        first, last = 0, len(run)
        if not (before and after):
            # one side only: the other side must be the start or end of the password ("@dmin2026", "Admin!"); a run
            # between a letter and another symbol is far more often random symbols than l33t (round 4 measured it).
            at_edge = (before and end == len(tokens)) or (after and index == 0)
            if not at_edge:
                index = end
                continue
            # one side only: a run of digits alone is a number or a year ("Password2026") and is kept; otherwise the run
            # is read from the letter's side up to the first MIN_NUMBER_DIGITS digits in a row ("Admin!2026" reads
            # "Admini2026", "f()()78^|12026" reads "footbal12026").
            if all(text.isdigit() for text, _ in run):
                index = end
                continue
            order = range(len(run)) if before else range(len(run) - 1, -1, -1)
            stop = None
            streak = 0
            for position in order:
                streak = streak + 1 if run[position][0].isdigit() else 0
                if streak >= MIN_NUMBER_DIGITS:
                    # the number takes the MIN_NUMBER_DIGITS positions ending (or, read backwards, starting) here
                    stop = position - MIN_NUMBER_DIGITS + 1 if before else position + MIN_NUMBER_DIGITS
                    break
            if stop is not None:
                if before:
                    last = stop
                else:
                    first = stop
            if first >= last:
                index = end
                continue
        for position in range(first, last):
            out[index + position] = tuple(run[position][1])
            count += _token_price(run[position][0])
        index = end
    readings = [""]
    for piece in out:
        options = piece if isinstance(piece, tuple) else (piece,)
        readings = [reading + option for reading in readings for option in options][:MAX_L33T_READINGS]
    return [(reading, count) for reading in readings]


# ---------------------------------------------------------------------------------------------------------------
# Spellings.
# ---------------------------------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Spelling:
    text: str
    kind: str  # typed, accents, lookalikes, l33t, zhuyin, tones, romanised
    factor: float  # guesses an attacker pays for choosing this reading (1 for the plain foldings)


def spellings(canonical: str, typed: str | None = None) -> list[Spelling]:
    """Every reading of a password that the rules check. canonical is the password in its SASLprep canonical form (as
    every rule compares it); typed is the password as typed, because the canonical form (NFKC) itself turns some
    look-alikes into other letters first ("ϲ", a Greek letter that looks like "c", becomes the final sigma "ς").
    The first spelling is always the canonical form itself; the others follow only when they differ."""
    found: dict[str, Spelling] = {}

    def add(text: str | None, kind: str, factor: float = 1.0) -> None:
        if text and (text not in found or factor < found[text].factor):
            found[text] = Spelling(text, kind, factor)

    add(canonical, "typed")
    add(fold_accents(canonical), "accents")
    lookalike = read_lookalikes(canonical)
    add(lookalike, "lookalikes")
    if typed is not None:
        add(read_lookalikes(typed), "lookalikes")
    for base in (canonical, lookalike):
        for read, count in l33t_readings(base):
            if count:
                add(read, "l33t", float(L33T_FACTOR**count))
    zhuyin, segments = read_zhuyin(canonical)
    if segments:
        add(zhuyin, "zhuyin", READING_FACTOR)
    toneless, tones = read_tone_numbers(fold_accents(canonical))
    if tones:
        add(toneless, "tones", READING_FACTOR)
    roman, runs = romanise(canonical)
    if runs:
        add(roman, "romanised", READING_FACTOR)
    ordered = [found[canonical]] if canonical in found else []
    return ordered + [spelling for text, spelling in found.items() if text != canonical]


# ---------------------------------------------------------------------------------------------------------------
# Lookup keys and word cover.
# ---------------------------------------------------------------------------------------------------------------
# Separators a person types into a word ("Ad-min", "p.a.s.s", "Minecraft-1234") are taken out before a word or list
# lookup. A word found only that way must have at least MIN_SQUEEZED_WORD letters, at most MAX_SEPARATOR_GAP characters
# between two of its letters and at most MAX_SEPARATOR_KINDS different separators: a short word strung across a run of
# different symbols is found in random passwords by chance (round 4 measured it), not typed as a word.
MIN_SQUEEZED_WORD = 4
MAX_SEPARATOR_GAP = 2
MAX_SEPARATOR_KINDS = 2


def squeeze(text: str) -> str:
    """The text without the characters that are not letters or digits (separators, symbols, spaces)."""
    return "".join(ch for ch in text if ch.isalnum())


def _typed_separators(text: str, positions: list[int]) -> bool:
    """Whether the characters between the letters and digits at positions look like separators a person typed into a
    word: at most MAX_SEPARATOR_GAP characters between two of them and at most MAX_SEPARATOR_KINDS different ones
    ("Ad-min", "p.a.s.s", "Minecraft-1234"). A random password strings letters across many different symbols; read
    with those symbols removed, it would match short list entries by chance (round 4 measured it)."""
    kinds: set[str] = set()
    for a, b in zip(positions, positions[1:]):
        gap = text[a + 1 : b]
        if len(gap) > MAX_SEPARATOR_GAP:
            return False
        kinds.update(gap)
    return len(kinds) <= MAX_SEPARATOR_KINDS


def separated_key(text: str) -> str | None:
    """The text without separators, when the separators inside it look typed (_typed_separators); else None."""
    positions = [index for index, ch in enumerate(text) if ch.isalnum()]
    if len(positions) < 2 or len(positions) == len(text):
        return None
    return squeeze(text) if _typed_separators(text, positions) else None


def lookup_keys(text: str) -> list[str]:
    """The keys under which a spelling is looked up in a list: case-folded and, when its separators look typed, without
    them (separated_key); each also backwards. Decoration around the word (a symbol or digits at either end) is the
    list rule's own business (app.core.config._undecorated_forms)."""
    keys: list[str] = []
    squeezed = separated_key(text)
    for key in (text.casefold(),) + ((squeezed.casefold(),) if squeezed else ()):
        for candidate in (key, key[::-1]):
            if candidate and candidate not in keys:
                keys.append(candidate)
    return keys


def cover(text: str, words, min_length: int) -> list[bool]:
    """For each character of text, whether it belongs to one of words (compared in lower case), found in the text as it
    is and in the text without separators ("Ad-min" contains "admin"); a separator inside a found word is covered."""
    low = text.lower()
    covered = [False] * len(text)
    kept = [index for index, ch in enumerate(text) if ch.isalnum()]
    squeezed = "".join(low[index] for index in kept)
    for word in words:
        if len(word) < min_length:
            continue
        start = low.find(word)
        while start != -1:
            for index in range(start, start + len(word)):
                covered[index] = True
            start = low.find(word, start + 1)
        if len(word) < MIN_SQUEEZED_WORD:
            continue
        start = squeezed.find(word)
        while start != -1:
            positions = kept[start : start + len(word)]
            if _typed_separators(text, positions):
                for index in range(positions[0], positions[-1] + 1):
                    covered[index] = True
            start = squeezed.find(word, start + 1)
    return covered
