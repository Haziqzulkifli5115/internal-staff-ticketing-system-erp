"""Request and response shapes. Unknown fields are refused, and every text has a size limit."""

import re
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

_NAME = re.compile(r"^[^\x00-\x1f\x7f<>{}\[\]\\]+$")


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RegisterIn(Strict):
    email: str = Field(max_length=254, examples=["aisyah.rahman@tekmotif.test"])
    full_name: str = Field(min_length=2, max_length=100, examples=["Aisyah Rahman"])
    password: str = Field(min_length=1, max_length=128)
    department_code: str = Field(pattern=r"^[A-Z]{2,5}$", examples=["ENG"])

    @field_validator("full_name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if len(value) < 2 or not _NAME.match(value) or not any(c.isalpha() for c in value):
            raise ValueError("Enter your name using letters (no symbols like < > { }).")
        return value


class LoginIn(Strict):
    email: str = Field(max_length=254)
    password: str = Field(min_length=1, max_length=128)


class EmailIn(Strict):
    email: str = Field(max_length=254)


class TokenIn(Strict):
    token: str = Field(min_length=20, max_length=100, pattern=r"^[A-Za-z0-9_-]+$")


class ResetPasswordIn(TokenIn):
    new_password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    id: UUID
    email: str
    full_name: str
    role: str
    department_code: str
    department_name: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: UserOut


class MessageOut(BaseModel):
    message: str


class DepartmentOut(BaseModel):
    code: str
    name: str
