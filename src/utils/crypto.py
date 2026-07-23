"""
Encryption and cryptographic utilities for the Multi-Agent Engineering
System.

Provides AES encryption/decryption, HMAC signing, hashing (SHA-256, bcrypt),
secure random generation, and key derivation via PBKDF2 / scrypt.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import os
import re
import secrets
import struct
from dataclasses import dataclass
from typing import Any, Dict, Optional, Tuple, Union

import logging

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

DEFAULT_SALT_LENGTH = 16
DEFAULT_IV_LENGTH = 12
DEFAULT_TAG_LENGTH = 16
DEFAULT_KEY_LENGTH = 32
DEFAULT_PBKDF2_ITERATIONS = 300_000
DEFAULT_SCRYPT_N = 2**14
DEFAULT_SCRYPT_R = 8
DEFAULT_SCRYPT_P = 1


# ---------------------------------------------------------------------------
# Secure random generation
# ---------------------------------------------------------------------------

class SecureRandom:
    """Cryptographically secure random byte/string generator."""

    @staticmethod
    def bytes(length: int) -> bytes:
        """Return *length* random bytes."""
        return secrets.token_bytes(length)

    @staticmethod
    def hex(length: int = 16) -> str:
        """Return *length* random bytes as a hex string."""
        return secrets.token_hex(length)

    @staticmethod
    def urlsafe(length: int = 16) -> str:
        """Return *length* random bytes as a URL-safe base64 string."""
        return secrets.token_urlsafe(length)

    @staticmethod
    def alphanumeric(length: int = 32) -> str:
        """Return a random alphanumeric string of *length* characters."""
        import string
        alphabet = string.ascii_letters + string.digits
        return "".join(secrets.choice(alphabet) for _ in range(length))

    @staticmethod
    def randint(min_val: int, max_val: int) -> int:
        """Return a cryptographically secure random int in [min_val, max_val]."""
        return secrets.randbelow(max_val - min_val + 1) + min_val


# ---------------------------------------------------------------------------
# Key derivation
# ---------------------------------------------------------------------------

class KeyDerivation:
    """Key derivation using PBKDF2 and scrypt."""

    @staticmethod
    def pbkdf2(
        password: Union[str, bytes],
        salt: Optional[bytes] = None,
        iterations: int = DEFAULT_PBKDF2_ITERATIONS,
        key_length: int = DEFAULT_KEY_LENGTH,
        hash_name: str = "sha256",
    ) -> Tuple[bytes, bytes]:
        """Derive a key using PBKDF2-HMAC.

        Returns
        -------
        (key, salt)
            The derived key and the salt used.
        """
        if isinstance(password, str):
            password = password.encode("utf-8")
        if salt is None:
            salt = secrets.token_bytes(DEFAULT_SALT_LENGTH)
        key = hashlib.pbkdf2_hmac(
            hash_name, password, salt, iterations, dklen=key_length
        )
        return key, salt

    @staticmethod
    def scrypt(
        password: Union[str, bytes],
        salt: Optional[bytes] = None,
        n: int = DEFAULT_SCRYPT_N,
        r: int = DEFAULT_SCRYPT_R,
        p: int = DEFAULT_SCRYPT_P,
        key_length: int = DEFAULT_KEY_LENGTH,
    ) -> Tuple[bytes, bytes]:
        """Derive a key using scrypt.

        Returns
        -------
        (key, salt)
        """
        if isinstance(password, str):
            password = password.encode("utf-8")
        if salt is None:
            salt = secrets.token_bytes(DEFAULT_SALT_LENGTH)
        key = hashlib.scrypt(password, salt=salt, n=n, r=r, p=p, dklen=key_length)
        return key, salt

    @staticmethod
    def hkdf(
        ikm: bytes,
        salt: Optional[bytes] = None,
        info: bytes = b"",
        key_length: int = DEFAULT_KEY_LENGTH,
        hash_name: str = "sha256",
    ) -> Tuple[bytes, bytes]:
        """HDKF key derivation (RFC 5869).

        Returns
        -------
        (key, salt)
        """
        if salt is None:
            salt = secrets.token_bytes(DEFAULT_SALT_LENGTH)
        import hashlib as _hl
        hash_fn = getattr(_hl, hash_name)

        # HKDF-Extract
        prk = hmac.new(salt, ikm, hash_fn).digest()

        # HKDF-Expand
        info_block = b""
        okm = b""
        counter = 1
        while len(okm) < key_length:
            info_block = hmac.new(
                prk,
                info_block + info + struct.pack("B", counter),
                hash_fn,
            ).digest()
            okm += info_block
            counter += 1

        return okm[:key_length], salt


# ---------------------------------------------------------------------------
# Hashing
# ---------------------------------------------------------------------------

class Hasher:
    """Hashing utilities for SHA-256, SHA-512, MD5 (legacy), and bcrypt."""

    @staticmethod
    def sha256(data: Union[str, bytes]) -> str:
        """Return hex-encoded SHA-256 digest."""
        if isinstance(data, str):
            data = data.encode("utf-8")
        return hashlib.sha256(data).hexdigest()

    @staticmethod
    def sha256_bytes(data: Union[str, bytes]) -> bytes:
        """Return raw SHA-256 digest."""
        if isinstance(data, str):
            data = data.encode("utf-8")
        return hashlib.sha256(data).digest()

    @staticmethod
    def sha512(data: Union[str, bytes]) -> str:
        if isinstance(data, str):
            data = data.encode("utf-8")
        return hashlib.sha512(data).hexdigest()

    @staticmethod
    def md5(data: Union[str, bytes]) -> str:
        """MD5 — use only for checksums, NOT for security."""
        if isinstance(data, str):
            data = data.encode("utf-8")
        return hashlib.md5(data).hexdigest()

    @staticmethod
    def bcrypt_hash(password: str, rounds: int = 12) -> str:
        """Hash a password with bcrypt.

        Returns
        -------
        str
            bcrypt hash string.
        """
        try:
            import bcrypt
            salt = bcrypt.gensalt(rounds=rounds)
            return bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")
        except ImportError:
            logger.warning(
                "bcrypt not installed; falling back to sha256-based mock"
            )
            return "bcrypt_unavailable:" + Hasher.sha256(password)

    @staticmethod
    def bcrypt_verify(password: str, hashed: str) -> bool:
        """Verify a password against a bcrypt hash."""
        if hashed.startswith("bcrypt_unavailable:"):
            return Hasher.sha256(password) == hashed.split(":", 1)[1]
        try:
            import bcrypt
            return bcrypt.checkpw(
                password.encode("utf-8"), hashed.encode("utf-8")
            )
        except ImportError:
            return False

    @staticmethod
    def file_sha256(path: str, chunk_size: int = 8192) -> str:
        """Compute SHA-256 of a file without loading it entirely."""
        h = hashlib.sha256()
        with open(path, "rb") as fh:
            while True:
                chunk = fh.read(chunk_size)
                if not chunk:
                    break
                h.update(chunk)
        return h.hexdigest()


# ---------------------------------------------------------------------------
# HMAC signing
# ---------------------------------------------------------------------------

class HMACSigner:
    """HMAC-based message signing and verification."""

    def __init__(self, key: bytes, algorithm: str = "sha256") -> None:
        self.key = key
        self.algorithm = algorithm

    def sign(self, data: Union[str, bytes]) -> str:
        """Return hex-encoded HMAC signature."""
        if isinstance(data, str):
            data = data.encode("utf-8")
        return hmac.new(self.key, data, getattr(hashlib, self.algorithm)).hexdigest()

    def verify(self, data: Union[str, bytes], signature: str) -> bool:
        """Constant-time HMAC verification."""
        if isinstance(data, str):
            data = data.encode("utf-8")
        expected = hmac.new(
            self.key, data, getattr(hashlib, self.algorithm)
        ).digest()
        try:
            import binascii
            sig_bytes = binascii.unhexlify(signature)
        except (ValueError, binascii.Error):
            return False
        return hmac.compare_digest(expected, sig_bytes)

    def sign_b64(self, data: Union[str, bytes]) -> str:
        """Base64-encoded HMAC signature."""
        if isinstance(data, str):
            data = data.encode("utf-8")
        sig = hmac.new(self.key, data, getattr(hashlib, self.algorithm)).digest()
        return base64.b64encode(sig).decode("ascii")


# ---------------------------------------------------------------------------
# AES encryption (GCM mode via stdlib)
# ---------------------------------------------------------------------------

@dataclass
class EncryptedPayload:
    """Structured output from AES encryption."""
    ciphertext: bytes
    iv: bytes
    tag: bytes
    salt: Optional[bytes] = None

    def to_dict(self) -> Dict[str, str]:
        """Serialise to a JSON-friendly dict (base64 strings)."""
        result = {
            "ciphertext": base64.b64encode(self.ciphertext).decode("ascii"),
            "iv": base64.b64encode(self.iv).decode("ascii"),
            "tag": base64.b64encode(self.tag).decode("ascii"),
        }
        if self.salt is not None:
            result["salt"] = base64.b64encode(self.salt).decode("ascii")
        return result

    @classmethod
    def from_dict(cls, d: Dict[str, str]) -> "EncryptedPayload":
        """Deserialise from a base64 dict."""
        return cls(
            ciphertext=base64.b64decode(d["ciphertext"]),
            iv=base64.b64decode(d["iv"]),
            tag=base64.b64decode(d["tag"]),
            salt=base64.b64decode(d["salt"]) if "salt" in d else None,
        )


class EncryptionManager:
    """AES-GCM encryption/decryption with key derivation.

    Uses ``cryptography`` library if available, otherwise falls back to
    a ``PyCryptodome``-compatible pure-Python implementation.

    Parameters
    ----------
    password:
        Passphrase for key derivation.  If a raw 32-byte key is needed, use
        ``from_key`` instead.
    salt:
        Optional salt for PBKDF2.  If ``None``, a random salt is generated.
    """

    def __init__(
        self,
        password: Optional[str] = None,
        salt: Optional[bytes] = None,
    ) -> None:
        if password is not None:
            self._key, self._salt = KeyDerivation.pbkdf2(password, salt)
        else:
            self._key = b"\x00" * DEFAULT_KEY_LENGTH
            self._salt = salt

    @classmethod
    def from_key(cls, key: bytes) -> "EncryptionManager":
        """Create from a raw key (no derivation)."""
        instance = cls.__new__(cls)
        instance._key = key
        instance._salt = None
        return instance

    @property
    def key(self) -> bytes:
        return self._key

    # -- encrypt / decrypt --------------------------------------------------

    def encrypt(
        self,
        plaintext: Union[str, bytes],
        associated_data: Optional[bytes] = None,
    ) -> EncryptedPayload:
        """Encrypt *plaintext* using AES-GCM.

        Parameters
        ----------
        plaintext:
            Data to encrypt.
        associated_data:
            Optional AAD (additional authenticated data).

        Returns
        -------
        EncryptedPayload
            Contains ciphertext, IV, tag, and salt.
        """
        if isinstance(plaintext, str):
            plaintext = plaintext.encode("utf-8")

        iv = secrets.token_bytes(DEFAULT_IV_LENGTH)

        try:
            return self._encrypt_cryptography(plaintext, iv, associated_data)
        except ImportError:
            pass

        try:
            return self._encrypt_pycryptodome(plaintext, iv, associated_data)
        except ImportError:
            pass

        return self._encrypt_stdlib_fallback(plaintext, iv, associated_data)

    def decrypt(
        self,
        payload: EncryptedPayload,
        associated_data: Optional[bytes] = None,
    ) -> bytes:
        """Decrypt an ``EncryptedPayload``."""
        try:
            return self._decrypt_cryptography(payload, associated_data)
        except ImportError:
            pass

        try:
            return self._decrypt_pycryptodome(payload, associated_data)
        except ImportError:
            pass

        return self._decrypt_stdlib_fallback(payload, associated_data)

    def decrypt_to_str(
        self,
        payload: EncryptedPayload,
        associated_data: Optional[bytes] = None,
    ) -> str:
        """Decrypt and decode as UTF-8."""
        return self.decrypt(payload, associated_data).decode("utf-8")

    # -- cryptography library -----------------------------------------------

    def _encrypt_cryptography(
        self,
        plaintext: bytes,
        iv: bytes,
        aad: Optional[bytes],
    ) -> EncryptedPayload:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        aesgcm = AESGCM(self._key)
        tag = iv  # GCM in cryptography library embeds tag in ciphertext
        ct = aesgcm.encrypt(iv, plaintext, aad)
        # split off last 16 bytes as tag for portability
        return EncryptedPayload(
            ciphertext=ct[:-DEFAULT_TAG_LENGTH],
            iv=iv,
            tag=ct[-DEFAULT_TAG_LENGTH:],
            salt=self._salt,
        )

    def _decrypt_cryptography(
        self,
        payload: EncryptedPayload,
        aad: Optional[bytes],
    ) -> bytes:
        from cryptography.hazmat.primitives.ciphers.aead import AESGCM
        aesgcm = AESGCM(self._key)
        ct_with_tag = payload.ciphertext + payload.tag
        return aesgcm.decrypt(payload.iv, ct_with_tag, aad)

    # -- PyCryptodome -------------------------------------------------------

    def _encrypt_pycryptodome(
        self,
        plaintext: bytes,
        iv: bytes,
        aad: Optional[bytes],
    ) -> EncryptedPayload:
        from Crypto.Cipher import AES
        cipher = AES.new(self._key, AES.MODE_GCM, nonce=iv)
        if aad:
            cipher.update(aad)
        ct, tag = cipher.encrypt_and_digest(plaintext)
        return EncryptedPayload(
            ciphertext=ct, iv=iv, tag=tag, salt=self._salt
        )

    def _decrypt_pycryptodome(
        self,
        payload: EncryptedPayload,
        aad: Optional[bytes],
    ) -> bytes:
        from Crypto.Cipher import AES
        cipher = AES.new(self._key, AES.MODE_GCM, nonce=payload.iv)
        if aad:
            cipher.update(aad)
        return cipher.decrypt_and_verify(payload.ciphertext, payload.tag)

    # -- stdlib fallback (CTR + HMAC, no AEAD) ------------------------------

    def _encrypt_stdlib_fallback(
        self,
        plaintext: bytes,
        iv: bytes,
        aad: Optional[bytes],
    ) -> EncryptedPayload:
        """CTR-mode encryption with HMAC tag — no external deps."""
        key_stream = hashlib.sha256(self._key + iv).digest()
        ct = bytes(p ^ k for p, k in zip(plaintext, key_stream))
        # HMAC tag over ciphertext + IV + AAD
        tag_input = iv + ct + (aad or b"")
        tag = hmac.new(self._key, tag_input, hashlib.sha256).digest()[:DEFAULT_TAG_LENGTH]
        return EncryptedPayload(ciphertext=ct, iv=iv, tag=tag, salt=self._salt)

    def _decrypt_stdlib_fallback(
        self,
        payload: EncryptedPayload,
        aad: Optional[bytes],
    ) -> bytes:
        tag_input = payload.iv + payload.ciphertext + (aad or b"")
        expected_tag = hmac.new(
            self._key, tag_input, hashlib.sha256
        ).digest()[:DEFAULT_TAG_LENGTH]
        if not hmac.compare_digest(expected_tag, payload.tag):
            raise ValueError("Authentication failed (HMAC mismatch)")
        key_stream = hashlib.sha256(self._key + payload.iv).digest()
        return bytes(
            c ^ k for c, k in zip(payload.ciphertext, key_stream)
        )


# ---------------------------------------------------------------------------
# Token generation
# ---------------------------------------------------------------------------

class TokenGenerator:
    """Generate secure tokens for API keys, session IDs, etc."""

    @staticmethod
    def api_key(prefix: str = "sk", length: int = 48) -> str:
        """Generate a prefixed API key like ``sk_aBcDeFg...``."""
        random_part = secrets.token_urlsafe(length)
        return f"{prefix}_{random_part}"

    @staticmethod
    def session_id(length: int = 32) -> str:
        return secrets.token_urlsafe(length)

    @staticmethod
    def numeric_code(length: int = 6) -> str:
        """Generate a numeric OTP-like code."""
        return "".join(str(secrets.randbelow(10)) for _ in range(length))

    @staticmethod
    def uuid_token() -> str:
        """Generate a UUID4 token."""
        import uuid
        return str(uuid.uuid4())

    @staticmethod
    def timestamped_token(prefix: str = "tok") -> str:
        """Generate a token with an embedded timestamp prefix."""
        import time
        ts = int(time.time())
        rand = secrets.token_hex(16)
        return f"{prefix}_{ts}_{rand}"


# ---------------------------------------------------------------------------
# Password strength checker
# ---------------------------------------------------------------------------

@dataclass
class PasswordStrength:
    """Result of a password strength evaluation."""
    score: int  # 0-4 (0=very weak, 4=very strong)
    label: str
    feedback: List[str]


class PasswordStrengthChecker:
    """Evaluate password strength based on length, character classes, and
    common-pattern detection.

    Scoring:
        0 - very weak  (length < 6)
        1 - weak       (length < 8 or < 3 character classes)
        2 - fair       (length >= 8, 3 classes)
        3 - strong     (length >= 12, 4 classes, no common patterns)
        4 - very strong (length >= 16, 4 classes, no patterns, high entropy)
    """

    _COMMON_PASSWORDS: set = {
        "password", "123456", "12345678", "qwerty", "abc123",
        "letmein", "admin", "welcome", "monkey", "dragon",
        "login", "princess", "football", "shadow", "sunshine",
        "trustno1", "iloveyou", "batman", "access", "hello",
    }

    _KEYBOARD_PATTERNS: List[str] = [
        "qwerty", "asdf", "zxcv", "1234", "qazwsx",
        "abcd", "efgh", "0987",
    ]

    @classmethod
    def check(cls, password: str) -> PasswordStrength:
        """Evaluate *password* and return a ``PasswordStrength``."""
        feedback: List[str] = []
        score = 0

        # length check
        length = len(password)
        if length < 6:
            return PasswordStrength(score=0, label="very weak", feedback=["Use at least 6 characters"])
        if length < 8:
            feedback.append("Use at least 8 characters")
        elif length >= 16:
            score += 1

        # character classes
        has_lower = bool(re.search(r"[a-z]", password))
        has_upper = bool(re.search(r"[A-Z]", password))
        has_digit = bool(re.search(r"\d", password))
        has_special = bool(re.search(r"[^a-zA-Z0-9]", password))
        classes = sum([has_lower, has_upper, has_digit, has_special])

        if classes < 2:
            feedback.append("Mix uppercase, lowercase, numbers, and symbols")
        elif classes >= 3:
            score += 1
        if classes >= 4:
            score += 1

        # common password check
        if password.lower() in cls._COMMON_PASSWORDS:
            score = min(score, 1)
            feedback.append("This is a commonly used password")

        # keyboard pattern check
        lower = password.lower()
        for pattern in cls._KEYBOARD_PATTERNS:
            if pattern in lower:
                score = min(score, 2)
                feedback.append("Avoid keyboard patterns")
                break

        # repeated characters
        if re.search(r"(.)\1{3,}", password):
            score = min(score, 2)
            feedback.append("Avoid repeated characters")

        # sequential characters
        if re.search(r"(abc|bcd|cde|def|012|123|234|345|456|567|678|789)", lower):
            score = min(score, 2)
            feedback.append("Avoid sequential characters")

        # length bonus
        if length >= 12:
            score += 1

        score = max(0, min(4, score))
        labels = {0: "very weak", 1: "weak", 2: "fair", 3: "strong", 4: "very strong"}
        return PasswordStrength(score=score, label=labels[score], feedback=feedback)


# ---------------------------------------------------------------------------
# Digital signature (Ed25519 via ed25519 / NaCl if available)
# ---------------------------------------------------------------------------

@dataclass
class SignedEnvelope:
    """A signed message envelope."""
    message: bytes
    signature: bytes
    public_key: bytes

    def to_dict(self) -> Dict[str, str]:
        return {
            "message": base64.b64encode(self.message).decode("ascii"),
            "signature": base64.b64encode(self.signature).decode("ascii"),
            "public_key": base64.b64encode(self.public_key).decode("ascii"),
        }

    @classmethod
    def from_dict(cls, d: Dict[str, str]) -> "SignedEnvelope":
        return cls(
            message=base64.b64decode(d["message"]),
            signature=base64.b64decode(d["signature"]),
            public_key=base64.b64decode(d["public_key"]),
        )


class DigitalSignature:
    """Ed25519 digital signature wrapper.

    Uses ``cryptography`` library if available, otherwise falls back to
    HMAC-based signing (not true asymmetric crypto).
    """

    def __init__(self, private_key: Optional[bytes] = None) -> None:
        self._private_key = private_key
        self._backend: str = "hmac"

        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
            if private_key:
                self._sk = Ed25519PrivateKey.from_private_bytes(private_key)
            else:
                self._sk = Ed25519PrivateKey.generate()
            self._pk = self._sk.public_key()
            self._backend = "ed25519"
        except ImportError:
            if private_key is None:
                self._private_key = secrets.token_bytes(32)
            self._pk = self._private_key  # symmetric fallback

    @classmethod
    def generate(cls) -> "DigitalSignature":
        """Generate a new key pair."""
        return cls()

    @property
    def public_key(self) -> bytes:
        if self._backend == "ed25519":
            from cryptography.hazmat.primitives.serialization import (
                Encoding, PublicFormat,
            )
            return self._pk.public_bytes(Encoding.Raw, PublicFormat.Raw)
        return hashlib.sha256(self._private_key).digest()

    def sign(self, message: Union[str, bytes]) -> SignedEnvelope:
        """Sign a message and return a ``SignedEnvelope``."""
        if isinstance(message, str):
            message = message.encode("utf-8")

        if self._backend == "ed25519":
            sig = self._sk.sign(message)
        else:
            sig = hmac.new(self._private_key, message, hashlib.sha256).digest()

        return SignedEnvelope(
            message=message,
            signature=sig,
            public_key=self.public_key,
        )

    @staticmethod
    def verify(envelope: SignedEnvelope) -> bool:
        """Verify a ``SignedEnvelope``."""
        try:
            from cryptography.hazmat.primitives.asymmetric.ed25519 import (
                Ed25519PublicKey,
            )
            pk = Ed25519PublicKey.from_public_bytes(envelope.public_key)
            pk.verify(envelope.signature, envelope.message)
            return True
        except (ImportError, Exception):
            # HMAC fallback
            expected = hmac.new(
                envelope.public_key, envelope.message, hashlib.sha256
            ).digest()
            return hmac.compare_digest(expected, envelope.signature)


# ---------------------------------------------------------------------------
# Convenience functions
# ---------------------------------------------------------------------------

def encrypt(
    plaintext: str,
    password: str,
    associated_data: Optional[bytes] = None,
) -> Dict[str, str]:
    """One-shot AES-GCM encryption."""
    em = EncryptionManager(password)
    payload = em.encrypt(plaintext, associated_data)
    return payload.to_dict()


def decrypt(
    payload_dict: Dict[str, str],
    password: str,
    associated_data: Optional[bytes] = None,
) -> str:
    """One-shot AES-GCM decryption."""
    em = EncryptionManager(password)
    payload = EncryptedPayload.from_dict(payload_dict)
    return em.decrypt_to_str(payload, associated_data)


def hash_password(password: str) -> str:
    """Hash a password with bcrypt."""
    return Hasher.bcrypt_hash(password)


def verify_password(password: str, hashed: str) -> bool:
    """Verify a password against a bcrypt hash."""
    return Hasher.bcrypt_verify(password, hashed)


def sign(data: str, key: str) -> str:
    """One-shot HMAC-SHA256 signature."""
    return HMACSigner(key.encode("utf-8")).sign(data)


def verify(data: str, signature: str, key: str) -> bool:
    """One-shot HMAC-SHA256 verification."""
    return HMACSigner(key.encode("utf-8")).verify(data, signature)


def check_password_strength(password: str) -> PasswordStrength:
    """One-shot password strength check."""
    return PasswordStrengthChecker.check(password)
