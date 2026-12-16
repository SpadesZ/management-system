# File Path: backend/tests/unit/test_docs_publish_no_accepted_password.py
# Timestamp: 2026-12-16T20:00:00+08:00
# Version: v0.1
# Round 2 of the S1 root-cause fix, N7-6: a value printed in the documentation is public, so the documentation must
# not show any value that the password policy accepts. Examples of accepted values are written as placeholders
# ("a random 14-character value"). The scan covers README.md, .env.example, docs/ and the comments of backend/app.

import re
from pathlib import Path

from app.core.config import password_policy_issue

REPO = Path(__file__).resolve().parents[3]
# Strings that look like passwords but are not offered as one; each with the reason.
NOT_PASSWORDS = {
    "TokenButler-Postgres-Backup-15m": "name of the scheduled backup task",
    "replace-with-a-very-strong-secret-2026!": "shown as a JWT secret that is refused",
}
CANDIDATE = re.compile(r"""[`"']([^`"'\s]{12,72})[`"']""")


def _looks_like_a_password(value: str) -> bool:
    """A typed secret: ASCII, 3 of the 4 character classes, a symbol such as ! # @, and none of the characters that
    mark a path, a call, a variable or a setting. Values made only of words and hyphens (names, branch names) are not
    counted; a test fixture of that form is not printed in the documentation either."""
    if not value.isascii() or any(ch in value for ch in "/(){}:=,"):
        return False
    classes = sum(
        bool(re.search(pattern, value)) for pattern in (r"[a-z]", r"[A-Z]", r"[0-9]", r"[^A-Za-z0-9]")
    )
    return classes >= 3 and any(ch in value for ch in "!@#%^&*?~+")


def _documents():
    for path in [REPO / "README.md", REPO / ".env.example", *sorted((REPO / "docs").rglob("*.md"))]:
        yield path, path.read_text(encoding="utf-8")
    for path in sorted((REPO / "backend" / "app").rglob("*.py")):
        comments = [line.split("#", 1)[1] for line in path.read_text(encoding="utf-8").splitlines() if "#" in line]
        yield path, "\n".join(comments)


def test_no_document_or_comment_shows_a_password_the_policy_accepts():
    published = sorted(
        {
            (str(path.relative_to(REPO)), value)
            for path, text in _documents()
            for value in CANDIDATE.findall(text)
            if value not in NOT_PASSWORDS and _looks_like_a_password(value) and password_policy_issue(value) is None
        }
    )
    assert published == []
