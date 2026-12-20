from typing import Annotated, Literal

from pydantic import Field

from .agents import Action, Observation
from .config import Amount, BidderId, Experiment, Model
from .exchange import Outcome, RoundKey


class ExperimentStarted(Model):
    kind: Literal["ExperimentStarted"] = "ExperimentStarted"
    config: Experiment
    code_version: str


class RoundOpened(Model):
    kind: Literal["RoundOpened"] = "RoundOpened"
    tie_order: tuple[BidderId, ...]


class ValuesAssigned(Model):
    kind: Literal["ValuesAssigned"] = "ValuesAssigned"
    values: dict[BidderId, Amount]


class ObservationSent(Model):
    kind: Literal["ObservationSent"] = "ObservationSent"
    observation: Observation


class ActionReceived(Model):
    kind: Literal["ActionReceived"] = "ActionReceived"
    action: Action


class BidRejected(Model):
    kind: Literal["BidRejected"] = "BidRejected"
    reason: str


class BidAccepted(Model):
    kind: Literal["BidAccepted"] = "BidAccepted"
    bid: Amount
    authorization: str


class RoundClosed(Model):
    kind: Literal["RoundClosed"] = "RoundClosed"
    outcome: Outcome


class Receipt(Model):
    kind: Literal["PaymentSettled", "PayoutSent", "AuthorizationReleased"]
    reference: str
    authorization: str
    amount: Amount


class ExperimentEnded(Model):
    kind: Literal["ExperimentEnded"] = "ExperimentEnded"


class ExperimentFailed(Model):
    kind: Literal["ExperimentFailed"] = "ExperimentFailed"
    reason: str


type Payload = Annotated[
    ExperimentStarted
    | RoundOpened
    | ValuesAssigned
    | ObservationSent
    | ActionReceived
    | BidRejected
    | BidAccepted
    | RoundClosed
    | Receipt
    | ExperimentEnded
    | ExperimentFailed,
    Field(discriminator="kind"),
]


class Event(Model):
    schema_version: Literal[1] = 1
    context: RoundKey | None = None
    actor: BidderId | None = None
    data: Payload
