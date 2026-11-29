import uuid

from pydantic import BaseModel, ConfigDict, Field


class LoginRequest(BaseModel):
    # Not EmailStr on purpose: login only looks the value up. Length caps stop oversized input
    # from burning CPU in the password hasher.
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=1024)


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    role: str


class FirmOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    timezone: str


class SessionInfo(BaseModel):
    user: UserOut
    firm: FirmOut
    # Send this back in the X-CSRF-Token header on POST/PUT/PATCH/DELETE requests.
    csrf_token: str
