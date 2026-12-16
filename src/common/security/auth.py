"""Authentication and RBAC security dependencies for FastAPI endpoints.

Extracts student or admin identity from Authorization JWT or explicitly enabled
development/internal-gateway headers. Enforces that user identity is NEVER trusted
from arbitrary request bodies, and rejects header spoofing in production mode.
"""

import hmac
from typing import Optional
from fastapi import Header, HTTPException, status
import jwt
from pydantic import BaseModel

from src.common.config import settings


class CurrentUser(BaseModel):
    user_id: str
    role: str  # 'student', 'reviewer', or 'admin'
    email: Optional[str] = None


def get_current_user(
    authorization: Optional[str] = Header(None, alias="Authorization"),
    x_student_id: Optional[str] = Header(None, alias="X-Student-Id"),
    x_user_role: Optional[str] = Header(None, alias="X-User-Role"),
    x_gateway_secret: Optional[str] = Header(None, alias="X-Internal-Gateway-Secret"),
) -> CurrentUser:
    """Extract authenticated identity from JWT Bearer token or authorized gateway/dev headers."""
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ", 1)[1]
        try:
            payload = jwt.decode(
                token,
                settings.SECRET_KEY,
                algorithms=["HS256"],
            )
            return CurrentUser(
                user_id=payload["sub"],
                role=payload.get("role", "student"),
                email=payload.get("email"),
            )
        except jwt.PyJWTError:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired authentication token",
            )

    # Header identity fallback ONLY permitted in debug/dev mode or with valid gateway secret
    gateway_verified = bool(
        settings.INTERNAL_GATEWAY_SECRET
        and x_gateway_secret
        and hmac.compare_digest(x_gateway_secret, settings.INTERNAL_GATEWAY_SECRET)
    )
    if x_student_id and (settings.DEBUG or settings.ALLOW_DEV_HEADER_AUTH or gateway_verified):
        return CurrentUser(
            user_id=x_student_id,
            role=x_user_role or "student",
        )

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required. Provide a valid Bearer token.",
    )


def require_admin(
    current_user: CurrentUser = None,
) -> CurrentUser:
    """RBAC guard: requires user to hold the 'admin' role."""
    if current_user.role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Administrative privileges required.",
        )
    return current_user
