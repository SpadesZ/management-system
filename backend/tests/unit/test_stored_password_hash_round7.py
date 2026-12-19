# File Path: backend/tests/unit/test_stored_password_hash_round7.py
# Timestamp: 2026-12-19T23:00:00+08:00
# Version: v0.1
# Round 7 of the S1 follow-up (M0 audit round 11, U11-3): a users.password_hash that this application cannot verify
# (not bcrypt, or a bcrypt string that does not parse) made the login raise inside passlib (HTTP 500 and a traceback).
# security_manager.stored_password_hash_problem says why such a hash cannot be used, never raises, and accepts every
# well-formed bcrypt hash, so a real account is never refused by it. The login itself is tested live in
# tests/test_round7_live.py. All values here are generated; none is a real password or a real hash.

import random
import secrets
import string

import pytest
from passlib.hash import bcrypt as bcrypt_hash

from app.core.security import security_manager

_FAST = bcrypt_hash.using(rounds=4)
_PLAIN = "Rw7-" + secrets.token_hex(8)
_GOOD = _FAST.hash(_PLAIN)


@pytest.mark.parametrize("ident", ["$2b$", "$2a$", "$2y$"])
def test_every_well_formed_bcrypt_hash_is_usable_and_verifies(ident):
    stored = ident + _GOOD[4:]
    assert security_manager.stored_password_hash_problem(stored) is None
    assert security_manager.verify_password(_PLAIN, stored) is True
    assert security_manager.verify_password(_PLAIN + "x", stored) is False


def test_a_hash_written_by_the_application_is_usable():
    stored = security_manager.hash_password(_PLAIN)
    assert security_manager.stored_password_hash_problem(stored) is None
    assert security_manager.verify_password(_PLAIN, stored)


CASES = {
    "none": (None, security_manager.STORED_HASH_MISSING),
    "empty": ("", security_manager.STORED_HASH_MISSING),
    "bytes": (b"x", security_manager.STORED_HASH_MISSING),
    "number": (12, security_manager.STORED_HASH_MISSING),
    "plain_text": ("not-a-password-hash", security_manager.STORED_HASH_UNKNOWN_SCHEME),
    "leading_space": (" " + _GOOD, security_manager.STORED_HASH_UNKNOWN_SCHEME),
    "md5_crypt": ("$1$abcdefgh$" + "A" * 22, security_manager.STORED_HASH_UNKNOWN_SCHEME),
    "sha256_crypt": ("$5$rounds=1000$abc$" + "A" * 43, security_manager.STORED_HASH_UNKNOWN_SCHEME),
    "bcrypt_cut_short": ("$2b$12$" + "A" * 30, security_manager.STORED_HASH_MALFORMED),
    "bcrypt_rounds_99": ("$2b$99$" + _GOOD[7:], security_manager.STORED_HASH_MALFORMED),
    "bcrypt_rounds_03": ("$2b$03$" + _GOOD[7:], security_manager.STORED_HASH_MALFORMED),
    "bcrypt_bad_character": (_GOOD[:-1] + "!", security_manager.STORED_HASH_MALFORMED),
    "bcrypt_2x": ("$2x$" + _GOOD[4:], security_manager.STORED_HASH_MALFORMED),
    # a salt with no checksum (a bcrypt "config string"): it parses, but passlib refuses to verify against it
    "bcrypt_salt_only": (_GOOD[:29], security_manager.STORED_HASH_MALFORMED),
}


@pytest.mark.parametrize("case", sorted(CASES))
def test_a_hash_this_application_cannot_verify_is_named_without_raising(case):
    stored, expected = CASES[case]
    assert security_manager.stored_password_hash_problem(stored) == expected


def test_random_stored_values_never_raise_and_only_parsed_bcrypt_is_usable():
    rng = random.Random(1107)
    alphabet = string.ascii_letters + string.digits + "./$!-_ "
    prefixes = ("", "$2b$", "$2a$", "$2y$", "$2b$04$", "$2b$12$", "$1$", "$5$", "$6$", "$argon2id$")
    for _ in range(3000):
        value = rng.choice(prefixes) + "".join(rng.choice(alphabet) for _ in range(rng.randrange(0, 70)))
        problem = security_manager.stored_password_hash_problem(value)
        assert problem in (
            None,
            security_manager.STORED_HASH_MISSING,
            security_manager.STORED_HASH_UNKNOWN_SCHEME,
            security_manager.STORED_HASH_MALFORMED,
        )
        if problem is None:
            # A value it calls usable is one passlib verifies without raising.
            assert security_manager.verify_password(_PLAIN, value) in (True, False)
