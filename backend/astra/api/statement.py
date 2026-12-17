"""Closed request types for isolated statement facts, not instructions to a broker."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr

type Amount = Annotated[str, Field(pattern=r"^(0|[1-9][0-9]{0,9})(\.[0-9]{1,2})?$")]
type Units = Annotated[int, Field(strict=True, ge=0, le=1_000_000)]
type Reference = Annotated[str, Field(pattern=r"^SIM-[A-Z0-9-]{1,44}$")]
type Explanation = Annotated[str, Field(min_length=1, max_length=200, pattern=r"\S")]


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: SecretStr = Field(max_length=128)
    expected_version: int = Field(strict=True, ge=0)
    at: str = Field(max_length=40)


class Balance(Command):
    cash: Amount
    frozen: Amount
    quantity: Units
    sellable: Units
    reference: Reference


class Opening(Balance):
    kind: Literal["OPEN"]
    cost: Amount


class Reconcile(Balance):
    kind: Literal["RECONCILE"]
    fees: Amount
    reason: Explanation


class Fill(Command):
    kind: Literal["BUY", "SELL"]
    quantity: Units
    price: Amount
    fee: Amount
    fee_status: Literal["CONFIRMED", "ESTIMATED"]
    order_id: Reference
    execution_id: Reference


class Dividend(Command):
    kind: Literal["DIVIDEND"]
    amount: Amount
    reference: Reference


class Reverse(Command):
    kind: Literal["REVERSE"]
    target_id: str = Field(pattern="^[a-f0-9]{32}$")
    reason: Explanation


Statement = Annotated[Opening | Fill | Dividend | Reverse | Reconcile, Field(discriminator="kind")]
