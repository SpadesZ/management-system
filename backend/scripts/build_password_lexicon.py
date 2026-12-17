# File Path: backend/scripts/build_password_lexicon.py
# Timestamp: 2026-12-18T02:00:00+08:00
# Version: v0.1
#
# Rebuilds backend/app/core/data/password_lexicon.txt.gz, the multilingual word list of the composition estimate
# (round 4 of the S1 root-cause fix, M0 audit round 9: "Sommer.Schatz.2024!!", "Gwanrija#2026!" and pinyin words were
# estimated as random letters because the zxcvbn dictionaries are English only).
#
# Source: the offline list of common and breached passwords already shipped with the application
# (app/core/data/common_passwords.txt.gz, SecLists, MIT; see scripts/build_common_password_list.py), checked against
# its pinned SHA-256. Nothing else is read and nothing is fetched.
#
# Every run of letters in a listed password (any script, accents removed by app.core.password_composition.fold_accents,
# lowercase, 3 to 24 letters) is a word people really use in passwords, in whatever language. A word is kept when it
# appears in at least MIN_ENTRIES listed passwords (one-off random strings are left out). Words are written one per
# line, most frequent first (ties in UTF-8 order); the line number is the word's rank, which is what an attacker who
# tries the most common password words first pays for it. The file is written with gzip without a timestamp, so the
# output is reproducible. Update LEXICON_FILE_SHA256 in app/core/password_composition.py with the printed hash.

import gzip
import hashlib
import re
import sys
from collections import Counter
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.core.config import COMMON_PASSWORD_LIST, COMMON_PASSWORD_LIST_SHA256  # noqa: E402
from app.core.password_composition import fold_accents  # noqa: E402

OUTPUT = BACKEND / "app" / "core" / "data" / "password_lexicon.txt.gz"
MIN_ENTRIES = 2
MIN_LETTERS = 3
MAX_LETTERS = 24
_RUN = re.compile(r"[^\W\d_]+")


def main() -> int:
    raw = COMMON_PASSWORD_LIST.read_bytes()
    if hashlib.sha256(raw).hexdigest() != COMMON_PASSWORD_LIST_SHA256:
        print("the common-password list does not match its pinned SHA-256", file=sys.stderr)
        return 1
    counts: Counter[str] = Counter()
    for entry in gzip.decompress(raw).decode("utf-8").split("\n"):
        words = set()
        for run in _RUN.findall(entry):
            word = fold_accents(run).lower()
            if MIN_LETTERS <= len(word) <= MAX_LETTERS and word.isalpha():
                words.add(word)
        counts.update(words)
    ranked = sorted((word for word, count in counts.items() if count >= MIN_ENTRIES), key=lambda w: (-counts[w], w.encode()))
    data = gzip.compress("".join(f"{word}\n" for word in ranked).encode("utf-8"), mtime=0)
    OUTPUT.write_bytes(data)
    print(f"{len(ranked)} words, sha256 {hashlib.sha256(data).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
