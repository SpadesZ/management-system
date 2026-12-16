# File Path: backend/scripts/build_common_password_list.py
# Timestamp: 2026-12-16T20:00:00+08:00
# Version: v0.1
#
# Rebuilds backend/app/core/data/common_passwords.txt.gz, the offline list of common and breached passwords used by
# the password policy (app.core.config, rule "breached").
#
# Source: SecLists (https://github.com/danielmiessler/SecLists), commit c1c46f91759826d6a5f67871525e662a2f3817e8,
# licence MIT (Copyright (c) 2018 Daniel Miessler; LICENSE sha256 3dbdc93d5f8829de0941744841730a09c106d0732e5ae0e98ca1d77be7ded66c).
# Files (Passwords/Common-Credentials/), each checked against its pinned SHA-256 before use:
#   Pwdb_top-1000000.txt               e9a88f67aafe65496682dc374559ee714e978bee50314767494c3e37a18c9fc8
#   100k-most-used-passwords-NCSC.txt  c2e5696882c603b76bb67a47ee970897e5a76fc4c3f5547abe3d0ca340c576e0
#
# Usage (download the two files from the commit above first; nothing is fetched by this script):
#   python scripts/build_common_password_list.py Pwdb_top-1000000.txt 100k-most-used-passwords-NCSC.txt
#
# Each line is put in the form the policy compares (app.core.config.common_list_form: SASLprep canonical form,
# case-folded); lines shorter than 4 characters, longer than 72, or with control characters are left out; the
# result is sorted by UTF-8 bytes, de-duplicated and written with gzip (no timestamp, so the output is
# reproducible). Update COMMON_PASSWORD_LIST_SHA256 in app/core/config.py with the printed hash.

import gzip
import hashlib
import sys
import unicodedata
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app.core.config import COMMON_LIST_MAX_CHARS, COMMON_LIST_MIN_CHARS, common_list_form  # noqa: E402

PINNED_SOURCES = {
    "Pwdb_top-1000000.txt": "e9a88f67aafe65496682dc374559ee714e978bee50314767494c3e37a18c9fc8",
    "100k-most-used-passwords-NCSC.txt": "c2e5696882c603b76bb67a47ee970897e5a76fc4c3f5547abe3d0ca340c576e0",
}
OUTPUT = BACKEND / "app" / "core" / "data" / "common_passwords.txt.gz"


def main(paths: list[str]) -> int:
    entries: set[bytes] = set()
    seen = set()
    for raw_path in paths:
        path = Path(raw_path)
        expected = PINNED_SOURCES.get(path.name)
        data = path.read_bytes()
        actual = hashlib.sha256(data).hexdigest()
        if expected is None or actual != expected:
            print(f"{path.name}: not a pinned source or SHA-256 mismatch ({actual})", file=sys.stderr)
            return 1
        seen.add(path.name)
        for line in data.decode("utf-8", errors="replace").splitlines():
            if "�" in line or any(unicodedata.category(ch) == "Cc" for ch in line):
                continue
            form = common_list_form(line)
            if COMMON_LIST_MIN_CHARS <= len(form) <= COMMON_LIST_MAX_CHARS and "\n" not in form:
                entries.add(form.encode("utf-8"))
    if seen != set(PINNED_SOURCES):
        print("give both pinned source files", file=sys.stderr)
        return 1
    body = b"\n".join(sorted(entries)) + b"\n"
    with OUTPUT.open("wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=9) as gz:
        gz.write(body)
    print(f"{len(entries)} entries, {OUTPUT.stat().st_size} bytes, sha256 {hashlib.sha256(OUTPUT.read_bytes()).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
