# File Path: backend/app/core/password_characters.py
# Timestamp: 2026-12-19T02:00:00+08:00
# Version: v0.1
#
# What a "character" of a password is (round 6 of the S1 root-cause fix; M0 audit round 10: T10-1, T10-2, T10-3,
# T10-4, S10-2).
#
# Root cause of T10-1: round 5 counted the code points of a transformed string (NFC and NFKC of the password). A
# transformation can produce more units than the password has: U+1D15E..U+1D164 and U+1D1BB..U+1D1C0 (musical
# symbols, composition exclusions) decompose under NFC into a base and one or two spacing marks (Mc), which were
# counted, so one typed character counted as two or three. Round 5 also left out of the count only Mn, Me, Cf and the
# SASLprep "mapped to nothing" characters, so blank characters of other categories (Hangul fillers, the Braille blank,
# line and paragraph separators) counted (T10-2, S10-2); and every property came from the running Python's Unicode
# database, so the count of an unassigned code point changed with the Python version (T10-3).
#
# Definition (used for the administrator rule, app.core.config.password_character_count):
#   1. Not counted at all: every Default_Ignorable_Code_Point (pinned below from Unicode 15.1 DerivedCoreProperties,
#      with every Cf character and the SASLprep "mapped to nothing" list) and every whitespace or blank character
#      (White_Space, including the ASCII space; the Braille pattern blank U+2800 and the null notehead U+1D159). A
#      password may contain them; they add nothing to the length.
#   2. Counted: extended grapheme clusters (Unicode UAX #29) of what is left, made conservative where a simpler rule
#      can only give a smaller count: a combining or spacing mark (Mn, Mc, Me) and the other Grapheme_Extend and
#      SpacingMark characters never start a character; conjoining Hangul jamo that form one syllable count once; two
#      regional indicators (a flag) count once; a character after a zero-width joiner counts with the one before it
#      (an emoji ZWJ sequence such as a family is one character; stricter than UAX #29 for a joiner between letters);
#      a letter after a virama (canonical combining class 9) counts with the one before it (an Indic conjunct is one
#      character, for every script with a virama, not only the six of Unicode 15.1 rule GB9c); a Prepend character
#      counts with the one after it.
#   3. The count is taken on the password as typed, on its NFC form and on its NFKC form, and the smallest of the
#      three is used, and never more than the number of the password's own code points left after step 1. So no
#      normalisation can add a character (T10-1), and a compatibility character that NFKC expands counts once.
#   4. Refused for every role (rule "invalid_characters", app.core.config.invalid_password_characters): unassigned
#      code points (Cn, including noncharacters), private-use code points (Co) and code points assigned after Unicode
#      14.0, the Unicode version of the oldest supported Python (3.11). A password is then made only of characters
#      whose properties used here are the same in every supported Python (3.11: Unicode 14.0, 3.12: 15.0, 3.13: 15.1;
#      checked over all code points by tests/unit/test_password_characters_round6.py). Normalisation of assigned
#      characters is stable by Unicode policy. Refusing these for every role costs almost nothing: no keyboard types
#      them, and a password with a private-use character means different glyphs on different systems.
#
# Examples: "a", "é" (one or two code points), "管", a fullwidth letter, one emoji, a flag, an emoji with a skin tone,
# a family ZWJ sequence, a keycap "1" + U+FE0F + U+20E3, the Devanagari syllable "कि" and the conjunct "क्ष" each count
# as one character; a space, U+3164 and U+200B count as none.

import unicodedata

# The Unicode versions of the supported Pythons (README support matrix: 3.11, 3.12, 3.13).
SUPPORTED_UNICODE_VERSIONS = ("14.0.0", "15.0.0", "15.1.0")
BASE_UNICODE_VERSION = "14.0.0"

# Code points assigned in Unicode 15.0 or 15.1 (unassigned in 14.0), as inclusive ranges; computed by comparing the
# Unicode databases of Python 3.11 and 3.13 (5,116 code points). Refused, so that a password means the same on every
# supported Python.
ASSIGNED_AFTER_BASE_VERSION = (
    (0x0CF3, 0x0CF3), (0x0ECE, 0x0ECE), (0x2FFC, 0x2FFF), (0x31EF, 0x31EF), (0x10EFD, 0x10EFF), (0x1123F, 0x11241),
    (0x11B00, 0x11B09), (0x11F00, 0x11F10), (0x11F12, 0x11F3A), (0x11F3E, 0x11F59), (0x1342F, 0x1342F),
    (0x13439, 0x13455), (0x1B132, 0x1B132), (0x1B155, 0x1B155), (0x1D2C0, 0x1D2D3), (0x1DF25, 0x1DF2A),
    (0x1E030, 0x1E06D), (0x1E08F, 0x1E08F), (0x1E4D0, 0x1E4F9), (0x1F6DC, 0x1F6DC), (0x1F774, 0x1F776),
    (0x1F77B, 0x1F77F), (0x1F7D9, 0x1F7D9), (0x1FA75, 0x1FA77), (0x1FA87, 0x1FA88), (0x1FAAD, 0x1FAAF),
    (0x1FABB, 0x1FABD), (0x1FABF, 0x1FABF), (0x1FACE, 0x1FACF), (0x1FADA, 0x1FADB), (0x1FAE8, 0x1FAE8),
    (0x1FAF7, 0x1FAF8), (0x2B739, 0x2B739), (0x2EBF0, 0x2EE5D), (0x31350, 0x323AF),
)

# Default_Ignorable_Code_Point, Unicode 15.1 (DerivedCoreProperties.txt), as inclusive ranges.
DEFAULT_IGNORABLE = (
    (0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160), (0x17B4, 0x17B5), (0x180B, 0x180F),
    (0x200B, 0x200F), (0x202A, 0x202E), (0x2060, 0x206F), (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF),
    (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3), (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF),
)
# RFC 3454 table B.1 ("commonly mapped to nothing", SASLprep); U+1806 (Mongolian todo soft hyphen, Pd) is the one entry
# that is neither Cf, Mn nor Default_Ignorable.
SASLPREP_MAPPED_TO_NOTHING = frozenset(
    {0x00AD, 0x034F, 0x1806, 0x180B, 0x180C, 0x180D, 0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF}
    | set(range(0xFE00, 0xFE10))
)
# White_Space (Unicode 15.1 PropList.txt), without the C0 and C1 controls that invalid_password_characters refuses.
WHITE_SPACE = (
    (0x0020, 0x0020), (0x00A0, 0x00A0), (0x1680, 0x1680), (0x2000, 0x200A), (0x2028, 0x2029), (0x202F, 0x202F),
    (0x205F, 0x205F), (0x3000, 0x3000),
)
# Other characters that show nothing although they are neither Default_Ignorable nor White_Space: the Braille pattern
# blank U+2800 (So) and the musical symbol null notehead U+1D159 (So, a notehead drawn as nothing). The Hangul fillers
# U+115F, U+1160, U+3164 and U+FFA0 are Default_Ignorable above.
OTHER_BLANK = ((0x2800, 0x2800), (0x1D159, 0x1D159))

# Characters that never start a character although their general category is not a mark: Grapheme_Extend (halfwidth
# katakana voiced sound marks, emoji modifiers) and SpacingMark (Thai and Lao AM).
EXTEND_NOT_MARK = ((0xFF9E, 0xFF9F), (0x1F3FB, 0x1F3FF), (0x0E33, 0x0E33), (0x0EB3, 0x0EB3))
# Grapheme_Cluster_Break=Prepend (Unicode 15.1) that is not a format character: counted with the character after it.
PREPEND = (
    (0x0D4E, 0x0D4E), (0x111C2, 0x111C3), (0x1193F, 0x1193F), (0x11941, 0x11941), (0x11A3A, 0x11A3A),
    (0x11A84, 0x11A89), (0x11D46, 0x11D46),
)
ZERO_WIDTH_JOINER = 0x200D
REGIONAL_INDICATORS = (0x1F1E6, 0x1F1FF)
VIRAMA_COMBINING_CLASS = 9

# Conjoining Hangul jamo (UAX #29 rules GB6 to GB8).
_HANGUL_L = ((0x1100, 0x115F), (0xA960, 0xA97C))
_HANGUL_V = ((0x1160, 0x11A7), (0xD7B0, 0xD7C6))
_HANGUL_T = ((0x11A8, 0x11FF), (0xD7CB, 0xD7FB))
_HANGUL_SYLLABLES = (0xAC00, 0xD7A3)


def _in(ranges, code: int) -> bool:
    return any(start <= code <= end for start, end in ranges)


def _build_set(*range_lists) -> frozenset[int]:
    return frozenset(code for ranges in range_lists for start, end in ranges for code in range(start, end + 1))


_ASSIGNED_AFTER_BASE = _build_set(ASSIGNED_AFTER_BASE_VERSION)
_NOT_COUNTED_PINNED = _build_set(DEFAULT_IGNORABLE, WHITE_SPACE, OTHER_BLANK) | SASLPREP_MAPPED_TO_NOTHING
_EXTEND_NOT_MARK = _build_set(EXTEND_NOT_MARK)
_PREPEND = _build_set(PREPEND)


def refused_character(char: str) -> bool:
    """True for a code point a password may not contain: unassigned (Cn) or private use (Co) in the running Python's
    Unicode database, or assigned only after Unicode 14.0 (ASSIGNED_AFTER_BASE_VERSION)."""
    code = ord(char)
    return code in _ASSIGNED_AFTER_BASE or unicodedata.category(char) in ("Cn", "Co")


def not_counted(char: str) -> bool:
    """True for a character that adds nothing to the length: Default_Ignorable, format (Cf), SASLprep "mapped to
    nothing", whitespace and other blank characters, and every separator (Zs, Zl, Zp)."""
    code = ord(char)
    return code in _NOT_COUNTED_PINNED or unicodedata.category(char) in ("Cf", "Zs", "Zl", "Zp")


def _extends(char: str) -> bool:
    """True for a character that never starts a character of its own."""
    return unicodedata.category(char) in ("Mn", "Mc", "Me") or ord(char) in _EXTEND_NOT_MARK


def _hangul_kind(code: int) -> str | None:
    if _in(_HANGUL_L, code):
        return "L"
    if _in(_HANGUL_V, code):
        return "V"
    if _in(_HANGUL_T, code):
        return "T"
    if _HANGUL_SYLLABLES[0] <= code <= _HANGUL_SYLLABLES[1]:
        return "LV" if (code - _HANGUL_SYLLABLES[0]) % 28 == 0 else "LVT"
    return None


def _hangul_continues(before: str | None, kind: str | None) -> bool:
    if before is None or kind is None:
        return False
    if before == "L":
        return kind in ("L", "V", "LV", "LVT")
    if before in ("LV", "V"):
        return kind in ("V", "T")
    if before in ("LVT", "T"):
        return kind == "T"
    return False


def cluster_count(text: str) -> int:
    """Characters of text by the conservative grapheme rule of this module (steps 1 and 2 of the definition)."""
    count = 0
    hangul_before: str | None = None
    open_flag = False  # a first regional indicator waits for its pair
    join_next = False  # after a zero-width joiner or a Prepend character
    after_virama = False
    for char in text:
        code = ord(char)
        if code == ZERO_WIDTH_JOINER:
            join_next = join_next or count > 0  # a joiner with nothing before it joins nothing
            continue
        if not_counted(char):
            continue
        if _extends(char):
            if unicodedata.combining(char) == VIRAMA_COMBINING_CLASS:
                after_virama = True
            continue
        kind = _hangul_kind(code)
        regional = REGIONAL_INDICATORS[0] <= code <= REGIONAL_INDICATORS[1]
        conjunct = after_virama and unicodedata.category(char).startswith("L")
        after_virama = False
        if join_next or conjunct or _hangul_continues(hangul_before, kind) or (regional and open_flag):
            join_next = code in _PREPEND
            hangul_before = kind if kind is not None else None
            open_flag = False
            continue
        count += 1
        hangul_before = kind
        open_flag = regional
        join_next = code in _PREPEND
    return count


def character_count(text: str) -> int:
    """How many characters text has (step 3 of the definition): the smallest count of the text as typed, its NFC
    form and its NFKC form, and never more than its own code points that are counted at all."""
    own_code_points = sum(1 for char in text if not not_counted(char))
    counts = [own_code_points, cluster_count(text)]
    counts += [cluster_count(unicodedata.normalize(form, text)) for form in ("NFC", "NFKC")]
    return min(counts)
