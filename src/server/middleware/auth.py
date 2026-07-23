"""
Authentication middleware.

Provides JWT token authentication, API key authentication,
and role-based access control (admin, user, readonly).
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from enum import Enum
from typing import Any, Callable

from fastapi import HTTPException, Request, Response
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

logger = logging.getLogger(__name__)


class UserRole(str, Enum):
    ADMIN = "admin"
    USER = "user"
    READONLY = "readonly"


# Permissions matrix: role -> set of allowed method prefixes
_ROLE_PERMISSIONS: dict[UserRole, set[str]] = {
    UserRole.ADMIN: {"GET", "POST", "PUT", "DELETE", "PATCH"},
    UserRole.USER: {"GET", "POST", "PUT"},
    UserRole.READONLY: {"GET"},
}

# Endpoint-level permission overrides
_ENDPOINT_OVERRIDES: dict[str, dict[str, UserRole]] = {
    "/health": {},
    "/ready": {},
    "/info": {},
    "/docs": {},
    "/redoc": {},
    "/openapi.json": {},
}

# JWT configuration defaults
_DEFAULT_JWT_SECRET = "CHANGE-ME-IN-PRODUCTION"
_DEFAULT_JWT_ALGORITHM = "HS256"
_DEFAULT_JWT_EXPIRY_HOURS = 24

# API key store (in production, use database)
_API_KEY_STORE: dict[str, dict[str, Any]] = {
    "dev-key-001": {
        "name": "Development Key",
        "role": UserRole.ADMIN,
        "created_at": "2024-01-01T00:00:00Z",
        "is_active": True,
    },
    "readonly-key-001": {
        "name": "Readonly Key",
        "role": UserRole.READONLY,
        "created_at": "2024-01-01T00:00:00Z",
        "is_active": True,
    },
}


# ---------------------------------------------------------------------------
# JWT Helpers
# ---------------------------------------------------------------------------

def _base64url_encode(data: bytes) -> str:
    """Base64url encode without padding."""
    import base64
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("utf-8")


def _base64url_decode(data: str) -> bytes:
    """Base64url decode with padding restoration."""
    import base64
    padding = 4 - len(data) % 4
    if padding != 4:
        data += "=" * padding
    return base64.urlsafe_b64decode(data)


def create_jwt_token(
    payload: dict[str, Any],
    secret: str = _DEFAULT_JWT_SECRET,
    algorithm: str = _DEFAULT_JWT_ALGORITHM,
    expires_in_hours: int = _DEFAULT_JWT_EXPIRY_HOURS,
) -> str:
    """Create a JWT token with the given payload.

    Args:
        payload: Claims to include in the token.
        secret: Signing secret.
        algorithm: JWT algorithm.
        expires_in_hours: Token lifetime in hours.

    Returns:
        Encoded JWT string.
    """
    now = datetime.now(timezone.utc)

    header = {"alg": algorithm, "typ": "JWT"}
    claims = {
        **payload,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=expires_in_hours)).timestamp()),
    }

    # Encode header and claims
    header_encoded = _base64url_encode(json.dumps(header).encode())
    claims_encoded = _base64url_encode(json.dumps(claims).encode())

    # Sign
    signing_input = f"{header_encoded}.{claims_encoded}"
    signature = hmac.new(
        secret.encode(), signing_input.encode(), hashlib.sha256
    ).digest()
    signature_encoded = _base64url_encode(signature)

    return f"{header_encoded}.{claims_encoded}.{signature_encoded}"


def verify_jwt_token(
    token: str,
    secret: str = _DEFAULT_JWT_SECRET,
    algorithm: str = _DEFAULT_JWT_ALGORITHM,
) -> dict[str, Any]:
    """Verify and decode a JWT token.

    Args:
        token: JWT string to verify.
        secret: Signing secret.
        algorithm: Expected algorithm.

    Returns:
        Decoded claims payload.

    Raises:
        ValueError: If token is invalid or expired.
    """
    parts = token.split(".")
    if len(parts) != 3:
        raise ValueError("Invalid JWT format")

    header_encoded, claims_encoded, signature_encoded = parts

    # Verify signature
    signing_input = f"{header_encoded}.{claims_encoded}"
    expected_sig = hmac.new(
        secret.encode(), signing_input.encode(), hashlib.sha256
    ).digest()
    actual_sig = _base64url_decode(signature_encoded)

    if not hmac.compare_digest(expected_sig, actual_sig):
        raise ValueError("Invalid JWT signature")

    # Decode and check expiry
    claims = json.loads(_base64url_decode(claims_encoded))
    now = time.time()

    if claims.get("exp", 0) < now:
        raise ValueError("Token has expired")

    # Check algorithm matches
    header = json.loads(_base64url_decode(header_encoded))
    if header.get("alg") != algorithm:
        raise ValueError("Token algorithm mismatch")

    return claims


# ---------------------------------------------------------------------------
# API Key Helpers
# ---------------------------------------------------------------------------

def _validate_api_key(api_key: str) -> dict[str, Any] | None:
    """Validate an API key and return its metadata."""
    key_data = _API_KEY_STORE.get(api_key)
    if key_data and key_data.get("is_active", False):
        return key_data
    return None


def _register_api_key(
    name: str,
    role: UserRole = UserRole.USER,
) -> tuple[str, dict[str, Any]]:
    """Register a new API key (for admin use)."""
    import secrets
    api_key = f"maes-{secrets.token_urlsafe(32)}"
    key_data = {
        "name": name,
        "role": role,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "is_active": True,
    }
    _API_KEY_STORE[api_key] = key_data
    logger.info("Registered new API key: %s (role=%s)", name, role)
    return api_key, key_data


def _revoke_api_key(api_key: str) -> bool:
    """Revoke an API key."""
    if api_key in _API_KEY_STORE:
        _API_KEY_STORE[api_key]["is_active"] = False
        logger.info("Revoked API key: %s", api_key[:16] + "...")
        return True
    return False


# ---------------------------------------------------------------------------
# Permission Checking
# ---------------------------------------------------------------------------

def _check_endpoint_permission(
    path: str,
    method: str,
    user_role: UserRole | None,
) -> bool:
    """Check if the user role has permission for the given endpoint."""
    # Public endpoints bypass auth
    if path in _ENDPOINT_OVERRIDES and _ENDPOINT_OVERRIDES[path] == {}:
        return True

    # System endpoints are public
    if path.startswith("/health") or path.startswith("/ready") or path.startswith("/info"):
        return True

    # Docs endpoints are public
    if path in ("/docs", "/redoc", "/openapi.json"):
        return True

    # No role means not authenticated
    if user_role is None:
        return False

    # Check method-level permissions
    allowed_methods = _ROLE_PERMISSIONS.get(user_role, set())
    return method.upper() in allowed_methods


def _extract_user_from_claims(claims: dict[str, Any]) -> dict[str, Any]:
    """Extract user information from JWT claims."""
    return {
        "user_id": claims.get("sub", "unknown"),
        "username": claims.get("username", "unknown"),
        "role": UserRole(claims.get("role", "readonly")),
        "email": claims.get("email"),
        "exp": claims.get("exp"),
    }


# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------

class AuthenticationMiddleware(BaseHTTPMiddleware):
    """FastAPI middleware for JWT and API key authentication.

    Supports:
    - JWT Bearer tokens in the Authorization header
    - API keys in the X-API-Key header
    - Role-based access control per endpoint
    """

    def __init__(self, app: Any, config: dict[str, Any] | None = None) -> None:
        super().__init__(app)
        self.config = config or {}
        self.jwt_secret = self.config.get("jwt_secret", _DEFAULT_JWT_SECRET)
        self.jwt_algorithm = self.config.get("jwt_algorithm", _DEFAULT_JWT_ALGORITHM)
        self.api_key_header = self.config.get("api_key_header", "X-API-Key")
        self.require_auth = self.config.get("require_auth", False)

    async def dispatch(self, request: Request, call_next: Callable) -> Response:
        """Process each request through authentication."""
        # Skip authentication for certain paths
        path = request.url.path
        if self._is_public_path(path):
            return await call_next(request)

        # Try to authenticate
        user_info: dict[str, Any] | None = None
        auth_method: str | None = None

        # Try JWT first
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:]
            try:
                claims = verify_jwt_token(token, self.jwt_secret, self.jwt_algorithm)
                user_info = _extract_user_from_claims(claims)
                auth_method = "jwt"
            except ValueError as e:
                logger.warning("JWT verification failed: %s", str(e))

        # Try API key if JWT didn't work
        if user_info is None:
            api_key = request.headers.get(self.api_key_header)
            if api_key:
                key_data = _validate_api_key(api_key)
                if key_data:
                    user_info = {
                        "user_id": f"apikey:{api_key[:8]}",
                        "username": key_data["name"],
                        "role": key_data["role"],
                        "email": None,
                        "exp": None,
                    }
                    auth_method = "api_key"

        # Check if auth is required
        if user_info is None:
            if self.require_auth:
                return JSONResponse(
                    status_code=401,
                    content={
                        "status": "error",
                        "code": 401,
                        "message": "Authentication required. Provide a valid JWT token or API key.",
                    },
                )
            # Allow unauthenticated access if auth not required
            request.state.user = None
            request.state.auth_method = None
            return await call_next(request)

        # Check permissions
        user_role = user_info["role"]
        if not _check_endpoint_permission(path, request.method, user_role):
            logger.warning(
                "Permission denied: user=%s role=%s method=%s path=%s",
                user_info["user_id"],
                user_role,
                request.method,
                path,
            )
            return JSONResponse(
                status_code=403,
                content={
                    "status": "error",
                    "code": 403,
                    "message": f"Insufficient permissions. Required: {request.method} access. Your role: {user_role}",
                },
            )

        # Attach user info to request state
        request.state.user = user_info
        request.state.auth_method = auth_method

        logger.debug(
            "Authenticated: user=%s role=%s method=%s",
            user_info["user_id"],
            user_role,
            auth_method,
        )

        return await call_next(request)

    def _is_public_path(self, path: str) -> bool:
        """Check if a path is public and requires no authentication."""
        public_prefixes = [
            "/health",
            "/ready",
            "/info",
            "/docs",
            "/redoc",
            "/openapi.json",
        ]
        for prefix in public_prefixes:
            if path.startswith(prefix):
                return True

        # Check exact overrides
        if path in _ENDPOINT_OVERRIDES and _ENDPOINT_OVERRIDES[path] == {}:
            return True

        return False


# ---------------------------------------------------------------------------
# Dependency for route-level auth
# ---------------------------------------------------------------------------

async def get_current_user(request: Request) -> dict[str, Any]:
    """FastAPI dependency that returns the authenticated user.

    Raises 401 if no user is authenticated.
    """
    user = getattr(request.state, "user", None)
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user


async def require_admin(request: Request) -> dict[str, Any]:
    """FastAPI dependency requiring admin role."""
    user = await get_current_user(request)
    if user["role"] != UserRole.ADMIN:
        raise HTTPException(
            status_code=403,
            detail="Admin role required",
        )
    return user


async def require_user_role(request: Request) -> dict[str, Any]:
    """FastAPI dependency requiring user or admin role."""
    user = await get_current_user(request)
    if user["role"] not in (UserRole.ADMIN, UserRole.USER):
        raise HTTPException(
            status_code=403,
            detail="User or admin role required",
        )
    return user


# ---------------------------------------------------------------------------
# Token management endpoints (for admin use)
# ---------------------------------------------------------------------------

def create_auth_routes() -> Any:
    """Create an APIRouter with auth management endpoints."""
    from fastapi import APIRouter

    router = APIRouter(prefix="/api/v1/auth", tags=["Authentication"])

    @router.post("/tokens", summary="Create a JWT token")
    async def create_token(body: dict[str, Any]) -> dict[str, Any]:
        """Create a JWT token for a user (admin-only in production)."""
        username = body.get("username", "user")
        role = UserRole(body.get("role", "user"))
        expires_hours = body.get("expires_hours", 24)

        token = create_jwt_token(
            payload={"sub": f"user:{username}", "username": username, "role": role.value},
            secret=_DEFAULT_JWT_SECRET,
            expires_in_hours=expires_hours,
        )

        return {
            "access_token": token,
            "token_type": "bearer",
            "expires_in_hours": expires_hours,
            "role": role.value,
        }

    @router.post("/api-keys", summary="Create an API key")
    async def create_api_key(body: dict[str, Any]) -> dict[str, Any]:
        """Create a new API key (admin-only in production)."""
        name = body.get("name", "unnamed")
        role = UserRole(body.get("role", "user"))

        api_key, key_data = _register_api_key(name, role)
        return {
            "api_key": api_key,
            "name": name,
            "role": role.value,
            "created_at": key_data["created_at"],
            "warning": "Store this key securely. It will not be shown again.",
        }

    @router.delete("/api-keys/{api_key}", summary="Revoke an API key")
    async def revoke_api_key(api_key: str) -> dict[str, Any]:
        """Revoke an API key."""
        success = _revoke_api_key(api_key)
        if not success:
            raise HTTPException(status_code=404, detail="API key not found")
        return {"status": "revoked", "message": "API key has been revoked"}

    @router.get("/api-keys", summary="List API keys")
    async def list_api_keys() -> list[dict[str, Any]]:
        """List all registered API keys (masked)."""
        keys = []
        for key, data in _API_KEY_STORE.items():
            keys.append({
                "key_preview": key[:8] + "..." + key[-4:],
                "name": data["name"],
                "role": data["role"],
                "is_active": data["is_active"],
                "created_at": data["created_at"],
            })
        return keys

    @router.post("/verify", summary="Verify a token")
    async def verify_token(body: dict[str, Any]) -> dict[str, Any]:
        """Verify a JWT token and return its claims."""
        token = body.get("token", "")
        try:
            claims = verify_jwt_token(token, _DEFAULT_JWT_SECRET, _DEFAULT_JWT_ALGORITHM)
            return {"valid": True, "claims": claims}
        except ValueError as e:
            return {"valid": False, "error": str(e)}

    @router.post("/refresh", summary="Refresh an access token")
    async def refresh_token(body: dict[str, Any]) -> dict[str, Any]:
        """Exchange a refresh token for a new access token.

        The refresh token must be valid and not expired. The new access
        token will have a fresh expiration time.
        """
        refresh_token_val = body.get("refresh_token", "")
        if not refresh_token_val:
            raise HTTPException(status_code=400, detail="refresh_token is required")

        try:
            claims = verify_jwt_token(refresh_token_val, _DEFAULT_JWT_SECRET, _DEFAULT_JWT_ALGORITHM)
        except ValueError as e:
            raise HTTPException(status_code=401, detail=f"Invalid refresh token: {e}")

        # Check that this is a refresh token
        if claims.get("token_type") != "refresh":
            raise HTTPException(status_code=400, detail="Token is not a refresh token")

        # Create new access token
        username = claims.get("username", "user")
        role = claims.get("role", "user")

        new_access_token = create_jwt_token(
            payload={"sub": claims.get("sub"), "username": username, "role": role, "token_type": "access"},
            secret=_DEFAULT_JWT_SECRET,
            expires_in_hours=24,
        )

        return {
            "access_token": new_access_token,
            "token_type": "bearer",
            "expires_in_hours": 24,
        }

    @router.get("/me", summary="Get current user info")
    async def get_current_user_info(request: Request) -> dict[str, Any]:
        """Return information about the currently authenticated user."""
        user = getattr(request.state, "user", None)
        if user is None:
            return {"authenticated": False}

        return {
            "authenticated": True,
            "user_id": user.get("user_id"),
            "username": user.get("username"),
            "role": user.get("role", {}).value if hasattr(user.get("role"), "value") else user.get("role"),
            "email": user.get("email"),
            "auth_method": getattr(request.state, "auth_method", "unknown"),
        }

    @router.get("/roles", summary="List available roles")
    async def list_roles() -> list[dict[str, Any]]:
        """Return all available roles and their permissions."""
        return [
            {
                "name": role.value,
                "description": _ROLE_DESCRIPTIONS.get(role, ""),
                "permissions": sorted(_ROLE_PERMISSIONS.get(role, set())),
            }
            for role in UserRole
        ]

    return router


# Role descriptions
_ROLE_DESCRIPTIONS: dict[UserRole, str] = {
    UserRole.ADMIN: "Full access to all endpoints including user management",
    UserRole.USER: "Read and write access to prompts, agents, graphs, and evaluations",
    UserRole.READONLY: "Read-only access to all resources",
}
