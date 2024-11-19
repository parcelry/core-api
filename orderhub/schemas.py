import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

ServiceLevel = Literal["standard", "express"]
Role = Literal["staff", "merchant_admin", "merchant_user"]


class _Out(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- auth -------------------------------------------------------------------

class LoginIn(BaseModel):
    email: str
    password: str


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int


class MeOut(BaseModel):
    id: uuid.UUID | None
    email: str | None
    role: str
    customer_id: uuid.UUID | None
    auth_method: str


# --- customers ----------------------------------------------------------------

class ShippingPrefs(BaseModel):
    preferred_carrier: str | None = None
    default_service_level: ServiceLevel = "standard"


class ShippingPrefsPatch(BaseModel):
    preferred_carrier: str | None = None
    default_service_level: ServiceLevel | None = None


class CustomerIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    slug: str | None = Field(default=None, min_length=2, max_length=80, pattern=r"^[a-z0-9][a-z0-9-]*$")
    contact_email: EmailStr
    shipping_prefs: ShippingPrefs = ShippingPrefs()


class CustomerPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    contact_email: EmailStr | None = None
    status: Literal["active", "suspended"] | None = None
    shipping_prefs: ShippingPrefsPatch | None = None


class CustomerOut(_Out):
    id: uuid.UUID
    name: str
    slug: str
    contact_email: str
    status: str
    shipping_prefs: ShippingPrefs
    created_at: datetime


# --- users --------------------------------------------------------------------

class UserIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    role: Role
    customer_id: uuid.UUID | None = None


class UserPatch(BaseModel):
    role: Role | None = None
    active: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)


class UserOut(_Out):
    id: uuid.UUID
    email: str
    role: str
    customer_id: uuid.UUID | None
    active: bool
    created_at: datetime


# --- api keys -----------------------------------------------------------------

class ApiKeyIn(BaseModel):
    name: str = Field(default="default", min_length=1, max_length=100)
    customer_id: uuid.UUID | None = None


class ApiKeyOut(_Out):
    id: uuid.UUID
    customer_id: uuid.UUID
    name: str
    prefix: str
    created_at: datetime
    last_used_at: datetime | None


class ApiKeyCreated(ApiKeyOut):
    key: str


# --- products -----------------------------------------------------------------

class ProductIn(BaseModel):
    customer_id: uuid.UUID | None = None
    sku: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
    name: str = Field(min_length=1, max_length=200)
    description: str | None = None
    unit_price_cents: int = Field(ge=0)
    currency: str = Field(default="EUR", min_length=3, max_length=3)
    weight_grams: int = Field(default=0, ge=0)
    length_mm: int | None = Field(default=None, ge=0)
    width_mm: int | None = Field(default=None, ge=0)
    height_mm: int | None = Field(default=None, ge=0)
    active: bool = True

    @field_validator("currency")
    @classmethod
    def _upper(cls, value: str) -> str:
        return value.upper()


class ProductPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = None
    unit_price_cents: int | None = Field(default=None, ge=0)
    weight_grams: int | None = Field(default=None, ge=0)
    length_mm: int | None = Field(default=None, ge=0)
    width_mm: int | None = Field(default=None, ge=0)
    height_mm: int | None = Field(default=None, ge=0)
    active: bool | None = None


class ProductOut(_Out):
    id: uuid.UUID
    customer_id: uuid.UUID
    sku: str
    name: str
    description: str | None
    unit_price_cents: int
    currency: str
    weight_grams: int
    length_mm: int | None
    width_mm: int | None
    height_mm: int | None
    active: bool


# --- orders -------------------------------------------------------------------

class ShipTo(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    company: str | None = None
    line1: str = Field(min_length=1, max_length=200)
    line2: str | None = None
    city: str = Field(min_length=1, max_length=100)
    region: str = Field(default="", max_length=100)
    postal_code: str = Field(min_length=1, max_length=20)
    country: str = Field(min_length=2, max_length=2)
    phone: str | None = None
    email: str | None = None

    @field_validator("country")
    @classmethod
    def _upper(cls, value: str) -> str:
        return value.upper()


class OrderLineIn(BaseModel):
    sku: str = Field(min_length=1, max_length=64)
    quantity: int = Field(gt=0, le=100_000)


class OrderIn(BaseModel):
    customer_id: uuid.UUID | None = None
    external_ref: str | None = Field(default=None, max_length=100)
    lines: list[OrderLineIn] = Field(min_length=1, max_length=200)
    ship_to: ShipTo
    service_level: ServiceLevel | None = None
    notes: str | None = Field(default=None, max_length=2000)


class CancelIn(BaseModel):
    reason: str | None = Field(default=None, max_length=200)


class QuoteIn(BaseModel):
    customer_id: uuid.UUID | None = None
    lines: list[OrderLineIn] = Field(min_length=1, max_length=200)
    ship_to: ShipTo
    service_level: ServiceLevel | None = None


class OrderEventOut(_Out):
    id: uuid.UUID
    type: str
    message: str
    created_at: datetime
    data: dict[str, Any]


class Page(BaseModel):
    items: list[Any]
    total: int
