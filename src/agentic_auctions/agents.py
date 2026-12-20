from collections.abc import Callable
from dataclasses import dataclass
from random import Random
from typing import Literal, Protocol

from .config import Amount, Bidder, BidderId, Experiment, Format, Model, Positive, Uniform
from .exchange import RoundKey, RoundResult


class RevealedBid(Model):
    bidder: BidderId | None
    bid: Amount | None


class Feedback(Model):
    won: bool
    price: Amount | None = None
    bids: tuple[RevealedBid, ...] = ()


class Observation(Model):
    format: Format
    round_number: Positive
    horizon: Positive | None
    bidders: Positive
    value: Amount
    uniform: Uniform
    reserve: Amount
    tie_rule: Literal["random", "roster"]
    previous: Feedback | None


class Rationale(Model):
    rule: str
    intended_bid: Amount | None
    beliefs: str | None = None
    explanation: str = ""


class Action(Model):
    bid: Amount | None
    rationale: Rationale


class Agent(Protocol):
    def decide(self, observation: Observation) -> Action: ...


type AgentFactory = Callable[[Bidder, Random], Agent]


@dataclass
class Baseline:
    bidder: Bidder
    rng: Random

    def decide(self, observation: Observation) -> Action:
        value = observation.value
        if self.bidder.strategy == "random":
            bid = self.rng.randint(0, value)
            rule = "uniform integer from zero through value"
        elif self.bidder.strategy == "equilibrium" and observation.format == "first_price":
            n = observation.bidders
            bid = (n - 1) * value // n
            rule = "floor((n - 1) * value / n)"
        else:
            bid = value
            rule = "bid value"
        return Action(bid=bid, rationale=Rationale(rule=rule, intended_bid=bid))


def feedback(config: Experiment, previous: RoundResult, bidder: str) -> Feedback:
    outcome = previous.outcome
    if config.feedback == "winner_only":
        return Feedback(won=outcome.winner == bidder)

    bids: list[RevealedBid] = []
    if config.feedback == "all_bids":
        bids = [
            RevealedBid(bidder=b if config.reveal_ids else None, bid=previous.bids.get(b))
            for b in config.ids
        ]
        if not config.reveal_ids:
            # Roster order would act as a persistent identifier.
            bids.sort(key=lambda entry: -1 if entry.bid is None else entry.bid)
    return Feedback(
        won=outcome.winner == bidder,
        price=outcome.price if outcome.winner is not None else None,
        bids=tuple(bids),
    )


def observe(
    config: Experiment,
    key: RoundKey,
    bidder: str,
    value: int,
    previous: RoundResult | None,
) -> Observation:
    return Observation(
        format=key.format,
        round_number=key.number,
        horizon=config.rounds if config.announce_horizon else None,
        bidders=len(config.bidders),
        value=value,
        uniform=config.uniform,
        reserve=config.reserve,
        tie_rule=config.tie_rule,
        previous=feedback(config, previous, bidder) if previous else None,
    )
