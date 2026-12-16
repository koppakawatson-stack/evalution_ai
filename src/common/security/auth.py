"""Authentication and RBAC security dependencies for FastAPI endpoints.

Extracts student or admin identity from Authorization JWT or development headers.
Enforces that user identity is NEVER trusted from arbitrary request bodies.
"""

from typing import Optional
from fastapi import Header, HTTPException, status
import jwt
from pydantic import BaseModel

from src.common.config import settings


class CurrentUser(BaseModel):
    user_id: str
    role: str  # 'student' or 'admin'
    email: Optional[str] = None


def get_current_user(
    authorization: Optional[str] = Header(None, alias="Authorization"),
    x_student_id: Optional[str] = Header(None, alias="X-Student-Id"),
    x_user_role: Optional[str] = Header(None, alias="X-User-Role"),
) -> CurrentUser:
    """Extract authenticated identity strictly from JWT header or controlled internal gateway headers.

    Never trusts request body identity.
    """
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ")[1]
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

    # Controlled local development / gateway header fallback
    if x_student_id:
        return CurrentUser(
            user_id=x_student_id,
            role=x_user_role or "student",
        )

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required. Provide a valid Bearer token or gateway identity header.",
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

