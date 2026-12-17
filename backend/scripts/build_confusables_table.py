# File Path: backend/scripts/build_confusables_table.py
# Timestamp: 2026-12-18T02:00:00+08:00
# Version: v0.1
#
# Rebuilds backend/app/core/data/confusables_latin.tsv, the table of characters of other scripts that look like an
# ASCII letter or digit (round 4 of the S1 root-cause fix, M0 audit round 9: Cherokee "ᏢᎪᏚᏚᎳOᏒᎠ2026!", Lisu
# "PꓮSꓢWꓳRꓓ@2026" were read as random letters).
#
# Source: the confusables data of Unicode UTS #39 (confusables.txt), as shipped in the PyPI package
# confusable-homoglyphs 3.3.1 (licence MIT, Copyright (c) 2016-2018 Victor Felder, 2024 Elena Grandi), file
# confusable_homoglyphs/confusables.json. The data itself is Unicode's (Copyright (c) Unicode, Inc., Unicode License
# v3, https://www.unicode.org/license.txt). Both files are pinned:
#   confusable_homoglyphs-3.3.1-py2.py3-none-any.whl  84c92cb79dc7f55aa290d0762b2349abd8dee4c16fbe6f99eac978d394e2e6a1
#   confusable_homoglyphs/confusables.json            2d8b4774cd9dc6f233a18681bc00423ae270037437f276fc6a8b80630941fe7d
#
# Usage (download the wheel from PyPI first; nothing is fetched by this script):
#   python scripts/build_confusables_table.py confusable_homoglyphs-3.3.1-py2.py3-none-any.whl
#
# Output: one line per non-ASCII character that Unicode lists as confusable with exactly one ASCII letter or digit
# group, "<code point hex>\t<ASCII character>", sorted by code point. For the group 1 / I / l (vertical strokes) the
# letter "l" is used, for 0 / O the letter "o" ("O" for a capital), so that the rules read a word, not a digit.
# Update CONFUSABLES_TABLE_SHA256 in app/core/password_forms.py with the printed hash.

import hashlib
import json
import sys
import unicodedata
import zipfile
from pathlib import Path

WHEEL_SHA256 = "84c92cb79dc7f55aa290d0762b2349abd8dee4c16fbe6f99eac978d394e2e6a1"
JSON_SHA256 = "2d8b4774cd9dc6f233a18681bc00423ae270037437f276fc6a8b80630941fe7d"
OUTPUT = Path(__file__).resolve().parents[1] / "app" / "core" / "data" / "confusables_latin.tsv"
_MARKS = str.maketrans("", "", "\u200e\u200f")


def _choose(char: str, targets: set[str]) -> str:
    letters = sorted(target for target in targets if target.isalpha())
    if not letters:
        return sorted(targets)[0]
    if len(letters) == 1:
        return letters[0]
    upper = unicodedata.category(char) == "Lu"
    lowered = {letter.lower() for letter in letters}
    if lowered <= {"i", "l"}:
        return "I" if upper and "I" in letters else "l"
    for letter in letters:
        if letter.isupper() == upper:
            return letter
    return letters[0]


def main(argv: list[str]) -> int:
    wheel = Path(argv[0])
    raw = wheel.read_bytes()
    if hashlib.sha256(raw).hexdigest() != WHEEL_SHA256:
        print("the wheel does not match its pinned SHA-256", file=sys.stderr)
        return 1
    with zipfile.ZipFile(wheel) as archive:
        data = archive.read("confusable_homoglyphs/confusables.json")
    if hashlib.sha256(data).hexdigest() != JSON_SHA256:
        print("confusables.json does not match its pinned SHA-256", file=sys.stderr)
        return 1
    groups = json.loads(data)
    targets: dict[str, set[str]] = {}
    for key, members in groups.items():
        group = [key.translate(_MARKS)] + [member["c"].translate(_MARKS) for member in members]
        ascii_members = {item for item in group if len(item) == 1 and item.isascii() and item.isalnum()}
        for item in group:
            if len(item) == 1 and not item.isascii() and ascii_members:
                targets.setdefault(item, set()).update(ascii_members)
    lines = []
    for char in sorted(targets, key=ord):
        chosen = _choose(char, targets[char])
        if chosen in "0O" and len(targets[char]) > 1:
            chosen = "O" if unicodedata.category(char) == "Lu" else "o"
        lines.append(f"{ord(char):04X}\t{chosen}\n")
    text = "".join(lines).encode("ascii")
    OUTPUT.write_bytes(text)
    print(f"{len(lines)} entries, sha256 {hashlib.sha256(text).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
