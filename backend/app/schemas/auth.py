from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints

from app.db.models.user import UserRole


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=12, max_length=128)
    full_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=160)]


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    code: Annotated[str, StringConstraints(pattern=r"^[0-9]{6}$")] | None = None


class EmailRequest(BaseModel):
    email: EmailStr


class ActionTokenRequest(BaseModel):
    token: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")]


class VerifyEmailRequest(ActionTokenRequest):
    password: str = Field(min_length=1, max_length=128)


class VerifyEmailCodeRequest(EmailRequest):
    code: Annotated[str, StringConstraints(pattern=r"^[0-9]{6}$")]
    verification_token: Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_-]{43}$")] | None = None
    password: str | None = Field(default=None, min_length=1, max_length=128)


class PasswordResetRequest(ActionTokenRequest):
    password: str = Field(min_length=12, max_length=128)


class ReauthenticateRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)


class MFAConfirmRequest(BaseModel):
    code: Annotated[str, StringConstraints(pattern=r"^[0-9]{6}$")]


class MFADisableRequest(ReauthenticateRequest, MFAConfirmRequest):
    pass


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    email: EmailStr | None
    full_name: str
    role: UserRole
    is_active: bool
    email_verified: bool
    totp_enabled: bool = False
    target_role: str | None = None
    is_guest: bool = False


class TargetRoleUpdate(BaseModel):
    target_role: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=180)]


class EmailVerificationTiming(BaseModel):
    expires_in: int
    resend_in: int


class AuthResponse(BaseModel):
    csrf_token: str
    user: UserResponse
    mfa_available: bool
    admin_mfa_required: bool
    verification_required: bool = False
    guest_max_interview_minutes: int | None = None


class RegistrationResponse(BaseModel):
    message: str
    email_verification_token: str | None = None
    verification: EmailVerificationTiming | None = None


class GuestConversionResponse(AuthResponse):
    csrf_token: str | None = None
    email_verification_token: str | None = None
    verification: EmailVerificationTiming | None = None


class EmailVerifiedResponse(BaseModel):
    status: str = "verified"
    session: AuthResponse | None = None
