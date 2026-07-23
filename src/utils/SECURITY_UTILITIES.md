# Security Utilities

## Overview

The `crypto.py` module provides the cryptographic foundation for the
Multi-Agent Engineering System. It handles encryption, hashing, HMAC signing,
key derivation, password management, digital signatures, and secure token
generation.

## Encryption Flow

```mermaid
flowchart TD
    A["Plaintext input"] --> B{"Password or raw key?"}

    B -->|"Password"| C["KeyDerivation.pbkdf2()\nor scrypt()"]
    C --> D["Derived key (32 bytes)"]
    D --> E

    B -->|"Raw key"| E["EncryptionManager\n.with_key(key)"]

    E --> F["Generate random IV\n(12 bytes)"]
    F --> G{"Backend available?"}

    G -->|"cryptography lib"| H["AESGCM.encrypt()\n(AES-256-GCM)"]
    G -->|"PyCryptodome"| I["AES.new(GCM)\n.encrypt_and_digest()"]
    G -->|"stdlib only"| J["SHA256(key||IV)\nXOR stream + HMAC tag"]

    H --> K["EncryptedPayload\n{ciphertext, iv, tag, salt}"]
    I --> K
    J --> K

    K --> L["payload.to_dict()\n(base64 encoded)"]

    style A fill:#e3f2fd
    style K fill:#c8e6c9
    style L fill:#e8f5e9
```

## Decryption Flow

```mermaid
flowchart TD
    A["EncryptedPayload\n(from_dict or direct)"] --> B{"Key source?"}

    B -->|"From password"| C["KeyDerivation.pbkdf2(salt)"]
    C --> D["Derived key"]

    B -->|"Raw key"| D

    D --> E["EncryptionManager"]
    E --> F{"Backend?"}

    F -->|"cryptography"| G["AESGCM.decrypt()\nVerifies tag"]
    F -->|"PyCryptodome"| H["decrypt_and_verify()"]
    F -->|"stdlib"| I["Verify HMAC tag\nthen XOR decrypt"]

    G -->|"Auth success"| J["Return plaintext bytes"]
    H -->|"Auth success"| J
    I -->|"Tag matches"| J

    G -->|"Tag mismatch"| K["Raise InvalidTag"]
    H -->|"Tag mismatch"| K
    I -->|"Tag mismatch"| L["Raise ValueError\n'Authentication failed'"]

    style J fill:#c8e6c9
    style K fill:#ffcdd2
    style L fill:#ffcdd2
```

## Key Derivation Patterns

```mermaid
flowchart TD
    A["KeyDerivation"] --> B["pbkdf2()"]
    A --> C["scrypt()"]
    A --> D["hkdf()"]

    B --> B1["password + salt"]
    B1 --> B2["HMAC iterations\n(default 300K)"]
    B2 --> B3["32-byte derived key"]

    C --> C1["password + salt"]
    C1 --> C2["N=16384, r=8, p=1\nMemory-hard"]
    C2 --> C3["32-byte derived key"]

    D --> D1["IKM + salt"]
    D1 --> D2["Extract: HMAC(salt, IKM)"]
    D2 --> D3["Expand: PRK + info + counter"]
    D3 --> D4["32-byte derived key"]

    style B fill:#e3f2fd
    style C fill:#fff3e0
    style D fill:#e8f5e9
```

## Hashing Patterns

```mermaid
flowchart LR
    A["Input data"] --> B{"Data type?"}

    B -->|"String/bytes"| C{"Algorithm?"}
    C -->|"SHA-256"| D["Hasher.sha256()"]
    C -->|"SHA-512"| E["Hasher.sha512()"]
    C -->|"MD5 (legacy)"| F["Hasher.md5()"]
    C -->|"bcrypt"| G["Hasher.bcrypt_hash()"]

    B -->|"File path"| H["Hasher.file_sha256()"]
    H --> I["Chunked read\n8KB blocks"]
    I --> J["Stream SHA-256"]

    D --> K["Hex digest"]
    E --> K
    F --> K
    G --> L["bcrypt hash string\n$2b$12$..."]
    J --> K

    style D fill:#e3f2fd
    style G fill:#fff3e0
    style H fill:#e8f5e9
```

## HMAC Signing Flow

```mermaid
flowchart TD
    A["HMACSigner(key, algorithm)"] --> B{"Operation?"}

    B -->|"Sign"| C["hmac.new(key, data, algo)"]
    C --> C1{"Output format?"}
    C1 -->|"Hex"| D["sign() → hex string"]
    C1 -->|"Base64"| E["sign_b64() → b64 string"]

    B -->|"Verify"| F["Compute expected HMAC"]
    F --> G["Decode provided signature"]
    G --> H["hmac.compare_digest()\n(constant-time)"]
    H -->|"Match"| I["Return True"]
    H -->|"Mismatch"| J["Return False"]

    style I fill:#c8e6c9
    style J fill:#ffcdd2
```

## Token Generation

```mermaid
flowchart TD
    A["TokenGenerator"] --> B{"Token type?"}

    B -->|"API key"| C["prefix + _ +\nsecrets.token_urlsafe(48)"]
    C --> C1["sk_aBcDeFgHiJk..."]

    B -->|"Session ID"| D["secrets.token_urlsafe(32)"]
    D --> D1["dGhpcyBpcyBh..."]

    B -->|"Numeric OTP"| E["6x secrets.randbelow(10)"]
    E --> E1["482917"]

    B -->|"UUID"| F["uuid.uuid4()"]
    F --> F1["550e8400-e29b-..."]

    B -->|"Timestamped"| G["prefix + timestamp + hex(16)"]
    G --> G1["tok_1700000000_a1b2..."]

    style C1 fill:#e8f5e9
    style D1 fill:#e8f5e9
    style E1 fill:#e8f5e9
    style F1 fill:#e8f5e9
    style G1 fill:#e8f5e9
```

## Password Strength Evaluation

```mermaid
flowchart TD
    A["PasswordStrengthChecker.check(pw)"] --> B{"Length < 6?"}

    B -->|"Yes"| C["Score 0: Very Weak"]
    B -->|"No"| D{"Length < 8?"}

    D -->|"Yes"| E["+0, suggest 8+ chars"]
    D -->|"No"| F{"Length >= 16?"}

    F -->|"Yes"| G["+1 bonus"]
    F -->|"No"| H

    E --> H["Count character classes\n(lower, upper, digit, special)"]

    H --> I{"Classes < 2?"}
    I -->|"Yes"| J["+0, suggest mixing"]
    I -->|"No"| K{"Classes >= 3?"}

    K -->|"Yes"| L["+1"]
    K -->|"No"| M

    L --> M{"Classes >= 4?"}
    M -->|"Yes"| N["+1"]

    N --> O["Check common passwords"]
    O --> P{"In common list?"}
    P -->|"Yes"| Q["Cap at score 1"]
    P -->|"No"| R["Check keyboard patterns"]

    R --> S{"Has patterns?"}
    S -->|"Yes"| T["Cap at score 2"]
    S -->|"No"| U["Check repeated chars"]

    U --> V["Check sequential chars"]
    V --> W["Final score 0-4"]
    W --> X["PasswordStrength\n(score, label, feedback)"]

    style C fill:#ffcdd2
    style W fill:#c8e6c9
```

## Digital Signature Flow

```mermaid
flowchart TD
    A["DigitalSignature"] --> B{"cryptography installed?"}

    B -->|"Yes"| C["Ed25519 key generation"]
    C --> C1["Ed25519PrivateKey.generate()"]
    C1 --> C2["Ed25519PublicKey from sk"]

    B -->|"No"| D["HMAC-SHA256 fallback"]
    D --> D1["secrets.token_bytes(32)"]
    D1 --> D2["sha256(key) as pseudo-pubkey"]

    E["Sign message"] --> F{"Backend?"}

    F -->|"Ed25519"| G["sk.sign(message)"]
    F -->|"HMAC"| H["hmac.new(key, msg, sha256)"]

    G --> I["SignedEnvelope\n{message, signature, public_key}"]
    H --> I

    J["Verify envelope"] --> K{"Try Ed25519 first"}
    K -->|"Available"| L["pk.verify(sig, msg)"]
    K -->|"Unavailable"| M["hmac.compare_digest()"]

    L -->|"Valid"| N["Return True"]
    L -->|"Invalid"| O["Return False"]
    M -->|"Match"| N
    M -->|"Mismatch"| O

    style N fill:#c8e6c9
    style O fill:#ffcdd2
```

## Security Best Practices

### Key Management

| Practice | Implementation |
|----------|---------------|
| Key derivation from password | PBKDF2 with 300K iterations or scrypt |
| Random salt per encryption | 16 bytes via `secrets.token_bytes` |
| IV uniqueness | 12-byte random IV per encrypt call |
| Constant-time comparison | `hmac.compare_digest()` for all verifications |
| No key reuse across contexts | `EncryptionManager.from_key()` for raw keys |

### Algorithm Selection

| Use Case | Algorithm | Notes |
|----------|-----------|-------|
| Symmetric encryption | AES-256-GCM | Authenticated encryption |
| Password hashing | bcrypt (12 rounds) | With fallback to SHA-256 mock |
| Key derivation | PBKDF2-HMAC-SHA256 | 300K iterations minimum |
| Message signing | Ed25519 | With HMAC fallback |
| Data integrity | HMAC-SHA256 | For signing, not encryption |
| File checksums | SHA-256 | Streaming for large files |
| Token generation | `secrets` module | CSPRNG from OS |

### Fallback Behavior

```mermaid
flowchart TD
    A["Crypto operation requested"] --> B{"Primary backend?"}

    B -->|"cryptography"| C["Use AES-GCM\nEd25519"]
    B -->|"Not installed"| D{"PyCryptodome?"}

    D -->|"Yes"| E["Use AES-GCM\n(PyCryptodome)"]
    D -->|"No"| F["Stdlib fallback"]

    F --> F1["CTR mode + HMAC tag\n(encrypt)"]
    F --> F1
    F1 --> F2["HMAC verification\nthen XOR decrypt"]

    G{"bcrypt installed?"} -->|"Yes"| H["bcrypt hash/verify"]
    G -->|"No"| I["SHA-256 mock\n(with warning)"]

    C --> J["Full security"]
    E --> J
    F2 --> K["Reduced security\n(CTR, no AEAD)"]
    H --> J
    I --> K

    style J fill:#c8e6c9
    style K fill:#fff9c4
```

## Usage Examples

### Encrypt / Decrypt

```python
from src.utils import encrypt, decrypt, EncryptionManager

# One-shot
encrypted = encrypt("secret data", "my-password")
decrypted = decrypt(encrypted, "my-password")

# Reusable manager
em = EncryptionManager("my-password")
payload = em.encrypt("sensitive info")
plaintext = em.decrypt_to_str(payload)
```

### Hash and Verify

```python
from src.utils import hash_password, verify_password, Hasher

hashed = hash_password("user-password")
assert verify_password("user-password", hashed)

# File hash
file_hash = Hasher.file_sha256("/path/to/file.bin")
```

### Generate Tokens

```python
from src.utils import TokenGenerator

api_key = TokenGenerator.api_key(prefix="sk")     # sk_xK9m...
session = TokenGenerator.session_id()              # dGhpcy...
otp = TokenGenerator.numeric_code(length=6)        # 482917
tok = TokenGenerator.timestamped_token()           # tok_1700000000_a1b2...
```

### Password Strength

```python
from src.utils import check_password_strength

result = check_password_strength("MyP@ssw0rd!")
print(result.score)     # 3
print(result.label)     # "strong"
print(result.feedback)  # []
```
