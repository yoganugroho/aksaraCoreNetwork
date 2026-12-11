"""A journal's APC prices and how to pay them. Show-only: nothing here is
secret, the public journal page shows it all."""

import re
from decimal import Decimal
from typing import Annotated

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    EmailStr,
    Field,
    TypeAdapter,
    ValidationError,
)

from app.models.journal_apc_settings import MAX_BANK_ACCOUNTS

_CURRENCY = re.compile(r"^[A-Z]{3}$")
# ISO 9362: bank (4 letters), country (2), location (2), optional branch (3)
_SWIFT = re.compile(r"^[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}([A-Z0-9]{3})?$")
_PAYPAL_URL = re.compile(r"^https://(www\.)?(paypal\.me|paypal\.com)/\S+$", re.I)
_EMAIL = TypeAdapter(EmailStr)


def _upper_no_spaces(v: object) -> object:
    return re.sub(r"\s+", "", v).upper() if isinstance(v, str) else v


def _check_currency(v: str) -> str:
    if not _CURRENCY.match(v):
        raise ValueError("Use a three-letter currency code, e.g. USD")
    return v


def _check_swift(v: str) -> str:
    if not _SWIFT.match(v):
        raise ValueError(
            "A SWIFT/BIC code has 8 or 11 letters and digits, e.g. BNINIDJA"
        )
    return v


def _check_paypal(v: str) -> str:
    v = v.strip()
    if _PAYPAL_URL.match(v):
        return v
    try:
        return str(_EMAIL.validate_python(v))
    except ValidationError:
        raise ValueError(
            "Use the PayPal account's email or a link like https://paypal.me/name"
        ) from None


Currency = Annotated[
    str, BeforeValidator(_upper_no_spaces), AfterValidator(_check_currency)
]
Swift = Annotated[str, BeforeValidator(_upper_no_spaces), AfterValidator(_check_swift)]
PayPal = Annotated[str, Field(max_length=255), AfterValidator(_check_paypal)]
Amount = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]
Text255 = Annotated[str, Field(min_length=1, max_length=255)]


class BankAccount(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: Text255 | None = None
    bank_name: Text255
    account_holder: Text255
    account_number: Text255
    currency: Currency
    swift_bic: Swift | None = None


class ApcSettingsView(BaseModel):
    local_amount: float | None
    local_currency: str | None
    intl_amount: float | None
    intl_currency: str
    bank_accounts: list[BankAccount]
    paypal: str | None
    note: str | None


class ApcSettingsIn(BaseModel):
    """Only the fields sent change; `null` clears one."""

    model_config = ConfigDict(extra="forbid")

    local_amount: Amount | None = None
    local_currency: Currency | None = None
    intl_amount: Amount | None = None
    intl_currency: Currency | None = None
    bank_accounts: list[BankAccount] | None = Field(None, max_length=MAX_BANK_ACCOUNTS)
    paypal: PayPal | None = None
    note: str | None = Field(None, max_length=5000)


class PublicApc(ApcSettingsView):
    """On GET /public/journals/{short_name}; absent when nothing is set."""
