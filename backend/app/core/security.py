# File Path: backend/app/core/security.py
# Timestamp: 2026-12-19T23:00:00+08:00
# Version: v0.5

import base64
import hashlib
import logging
import os
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from cryptography.fernet import Fernet, InvalidToken
from jose import JWTError, jwt
from passlib.context import CryptContext

from app.core.config import InsecureConfigurationError, get_settings

logger = logging.getLogger(__name__)

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")


@dataclass
class EncryptedSecretBundle:
    encrypted_secret: str
    encrypted_dek: str


class SecurityManager:
    def __init__(self) -> None:
        self.settings = get_settings()
        self.master_cipher = self._build_master_cipher(
            self.settings.master_encryption_key,
            allow_derived_key=not self.settings.is_production_like,
            app_env=self.settings.app_env,
        )

    @staticmethod
    def _build_master_cipher(raw_key: str, *, allow_derived_key: bool = False, app_env: str | None = None) -> Fernet:
        try:
            return Fernet(raw_key.encode("utf-8"))
        except ValueError:
            if not allow_derived_key:
                raise InsecureConfigurationError(
                    app_env if app_env is not None else get_settings().app_env,
                    ["MASTER_ENCRYPTION_KEY must be a 32-byte url-safe base64 key (Fernet.generate_key())."],
                ) from None
            logger.warning(
                "MASTER_ENCRYPTION_KEY is not a valid Fernet key; deriving one. Development only."
            )
            derived_key = base64.urlsafe_b64encode(hashlib.sha256(raw_key.encode("utf-8")).digest())
            return Fernet(derived_key)

    def hash_password(self, password: str) -> str:
        return pwd_context.hash(password)

    def verify_password(self, plain_password: str, hashed_password: str) -> bool:
        return pwd_context.verify(plain_password, hashed_password)

    # Round 7 (M0 audit round 11, U11-3): a users.password_hash this application did not write (not bcrypt, or a
    # bcrypt string that does not parse, e.g. written by SQL) made passlib raise UnknownHashError or ValueError inside
    # the login: HTTP 500 and a traceback in the log. The login now asks first whether the stored hash can be
    # verified at all, and refuses such an account like a wrong password (401, no token, audited).
    STORED_HASH_MISSING = "missing"
    STORED_HASH_UNKNOWN_SCHEME = "unknown_scheme"
    STORED_HASH_MALFORMED = "malformed"

    def stored_password_hash_problem(self, hashed_password: Any) -> str | None:
        """Why a stored password hash cannot be verified by this application, or None for a well-formed hash of a
        scheme it uses (bcrypt). Never raises; the hash is not logged."""
        if not isinstance(hashed_password, str) or not hashed_password:
            return self.STORED_HASH_MISSING
        try:
            scheme = pwd_context.identify(hashed_password, required=False)
        except (TypeError, ValueError):
            return self.STORED_HASH_UNKNOWN_SCHEME
        if scheme is None:
            return self.STORED_HASH_UNKNOWN_SCHEME
        try:
            parsed = pwd_context.handler(scheme).from_string(hashed_password)
        except (TypeError, ValueError):
            return self.STORED_HASH_MALFORMED
        if getattr(parsed, "checksum", None) is None:
            # A salt with no checksum (a bcrypt "config string") parses, but passlib refuses to verify against it.
            return self.STORED_HASH_MALFORMED
        return None

    def create_access_token(self, subject: str, additional_claims: dict[str, Any] | None = None) -> str:
        expires_delta = timedelta(minutes=self.settings.jwt_expire_minutes)
        expire = datetime.now(UTC) + expires_delta
        payload: dict[str, Any] = {"sub": subject, "exp": expire}
        if additional_claims:
            payload.update(additional_claims)
        return jwt.encode(payload, self.settings.jwt_secret_key, algorithm=self.settings.jwt_algorithm)

    # Access tokens are bound to where and for which credential they were issued (round 2, M0 audit round 7:
    # M-N2, M-N3, N7-5). Before, a token named only the user id and its expiry, so a token issued by a development
    # run (where the seed admin still had the example password) kept admin rights after the same database was
    # started in production, and tokens survived a password change, a reset and an upgrade.
    #   "env": the normalised APP_ENV of the process that issued the token; a token is accepted only by a process
    #          running in the same APP_ENV (a production process refuses development tokens).
    #   "cv":  the account's credential_version (users.credential_version, raised by a database trigger on every
    #          change of password, role or status); a token is accepted only while it equals the stored value.
    # A token without these claims (issued by an earlier release) is refused: everyone logs in again after the
    # upgrade.
    TOKEN_ENV_CLAIM = "env"
    TOKEN_CREDENTIAL_VERSION_CLAIM = "cv"

    def bound_token_claims(self, credential_version: int) -> dict[str, Any]:
        return {
            self.TOKEN_ENV_CLAIM: self.settings.normalized_env,
            self.TOKEN_CREDENTIAL_VERSION_CLAIM: int(credential_version),
            "iat": int(datetime.now(UTC).timestamp()),
        }

    def token_binding_problem(self, payload: dict[str, Any], credential_version: int | None) -> str | None:
        """Why a decoded token may not be used for an account whose stored credential_version is given, or None."""
        env = payload.get(self.TOKEN_ENV_CLAIM)
        if not isinstance(env, str):
            return "environment_claim_missing"
        if env != self.settings.normalized_env:
            return "environment_mismatch"
        version = payload.get(self.TOKEN_CREDENTIAL_VERSION_CLAIM)
        if not isinstance(version, int) or isinstance(version, bool):
            return "credential_version_claim_missing"
        if credential_version is None or version != int(credential_version):
            return "credential_version_mismatch"
        return None

    def decode_access_token(self, token: str) -> dict[str, Any]:
        try:
            return jwt.decode(token, self.settings.jwt_secret_key, algorithms=[self.settings.jwt_algorithm])
        except JWTError as exc:
            raise ValueError("invalid token") from exc

    def envelope_encrypt_api_key(self, plain_secret: str) -> EncryptedSecretBundle:
        dek = Fernet.generate_key()
        dek_cipher = Fernet(dek)
        encrypted_secret = dek_cipher.encrypt(plain_secret.encode("utf-8")).decode("utf-8")
        encrypted_dek = self.master_cipher.encrypt(dek).decode("utf-8")
        return EncryptedSecretBundle(encrypted_secret=encrypted_secret, encrypted_dek=encrypted_dek)

    def envelope_decrypt_api_key(self, encrypted_secret: str, encrypted_dek: str) -> str:
        try:
            dek = self.master_cipher.decrypt(encrypted_dek.encode("utf-8"))
            dek_cipher = Fernet(dek)
            plain_secret = dek_cipher.decrypt(encrypted_secret.encode("utf-8"))
            return plain_secret.decode("utf-8")
        except InvalidToken as exc:
            raise ValueError("decrypt failed") from exc

    @staticmethod
    def generate_trace_id() -> str:
        return base64.urlsafe_b64encode(os.urandom(18)).decode("utf-8").rstrip("=")


security_manager = SecurityManager()
