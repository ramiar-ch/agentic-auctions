from collections.abc import Iterable
from dataclasses import dataclass
from itertools import product
from typing import NoReturn

from .agents import observe
from .config import Experiment, Format, Model
from .events import (
    ActionReceived,
    BidAccepted,
    BidRejected,
    Event,
    ExperimentEnded,
    ExperimentFailed,
    ExperimentStarted,
    ObservationSent,
    Receipt,
    RoundClosed,
    RoundOpened,
    ValuesAssigned,
)
from .exchange import RoundKey, RoundResult, clear
from .payments import authorization_id, expected_receipts


@dataclass
class CashFlow:
    charges: int = 0
    payouts: int = 0

    @property
    def treasury(self) -> int:
        return self.charges - self.payouts


@dataclass
class Projection:
    config: Experiment
    rounds: list[RoundResult]
    cash: dict[Format, CashFlow]
    event_count: int

    @property
    def decisions(self) -> int:
        return len(self.rounds) * len(self.config.bidders)


class _Reader:
    """Consume one expected event at a time so errors point to the first bad sequence."""

    def __init__(self, events: Iterable[Event]):
        self.stream = iter(events)
        self.sequence = 0

    def fail(self, message: str) -> NoReturn:
        raise ValueError(f"sequence {self.sequence}: {message}")

    def take[T: Model](
        self, expected: type[T], key: RoundKey | None = None, actor: str | None = None
    ) -> T:
        self.sequence += 1
        event = next(self.stream, None)
        if event is None:
            self.fail(f"incomplete log: expected {expected.__name__} for {key or 'experiment'}")
        data = event.data
        if isinstance(data, BidRejected | ExperimentFailed):
            self.fail(f"{data.kind}: {data.reason}")
        if not isinstance(data, expected) or event.context != key or event.actor != actor:
            self.fail(
                f"expected {expected.__name__} ({key}, {actor}); "
                f"found {data.kind} ({event.context}, {event.actor})"
            )
        return data


def _round(
    reader: _Reader,
    config: Experiment,
    key: RoundKey,
    previous: RoundResult | None,
    paired: RoundResult | None,
    cash: CashFlow,
) -> RoundResult:
    order = reader.take(RoundOpened, key).tie_order
    if sorted(order) != sorted(config.ids) or (config.tie_rule == "roster" and order != config.ids):
        reader.fail("invalid tie order")
    if paired and paired.tie_order != order:
        reader.fail("tie order differs across paired formats")

    values = reader.take(ValuesAssigned, key).values
    if values.keys() != set(config.ids) or not all(
        config.uniform.low <= v <= config.uniform.high for v in values.values()
    ):
        reader.fail("invalid private values")
    if paired and paired.values != values:
        reader.fail("values differ across paired formats")

    for bidder in config.ids:
        observation = reader.take(ObservationSent, key, bidder).observation
        if observation != observe(config, key, bidder, values[bidder], previous):
            reader.fail(f"incorrect observation for {bidder}")

    requested = {b: reader.take(ActionReceived, key, b).action.bid for b in config.ids}
    bids = {}
    for bidder, bid in requested.items():
        if bid is None:
            continue
        accepted = reader.take(BidAccepted, key, bidder)
        if accepted.bid != bid or accepted.authorization != authorization_id(key, bidder):
            reader.fail(f"bid or authorization mismatch for {bidder}")
        bids[bidder] = accepted.bid

    outcome = reader.take(RoundClosed, key).outcome
    calculated = clear(key.format, bids.items(), config.reserve, order)
    if outcome != calculated:
        reader.fail(f"clearing mismatch: expected {calculated}, found {outcome}")
    result = RoundResult(key, values, bids, order, outcome)
    for expected in expected_receipts(result):
        receipt = reader.take(Receipt, key, expected.actor)
        if receipt != expected.data:
            reader.fail(f"expected {expected.data}, found {receipt}")
        if receipt.kind == "PaymentSettled":
            cash.charges += receipt.amount
        elif receipt.kind == "PayoutSent":
            cash.payouts += receipt.amount
    return result


def replay(events: Iterable[Event]) -> Projection:
    """Verify and project recorded observations, actions and receipts without rerunning agents."""
    reader = _Reader(events)
    config = reader.take(ExperimentStarted).config
    rounds: list[RoundResult] = []
    cash = {format: CashFlow() for format in config.formats}
    paired_rounds: dict[int, RoundResult] = {}
    for seed, format in product(config.seeds, config.formats):
        previous = None
        if format == config.formats[0]:
            paired_rounds.clear()
        for number in range(1, config.rounds + 1):
            key = RoundKey(seed=seed, format=format, number=number)
            previous = _round(
                reader, config, key, previous, paired_rounds.get(number), cash[format]
            )
            paired_rounds[number] = previous
            rounds.append(previous)
    reader.take(ExperimentEnded)
    if next(reader.stream, None) is not None:
        raise ValueError(f"sequence {reader.sequence + 1}: unexpected event after ExperimentEnded")
    return Projection(config, rounds, cash, reader.sequence)
