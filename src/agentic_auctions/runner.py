from collections.abc import Iterator
from importlib.metadata import version
from itertools import product
from random import Random
from uuid import uuid4

from .agents import Action, Agent, AgentFactory, Baseline, observe
from .config import Experiment
from .events import (
    ActionReceived,
    BidRejected,
    Event,
    ExperimentEnded,
    ExperimentFailed,
    ExperimentStarted,
    ObservationSent,
    RoundClosed,
    RoundOpened,
    ValuesAssigned,
)
from .exchange import RoundKey, RoundResult, clear
from .payments import authorize, expected_receipts
from .store import EventStore


class InvalidAction(ValueError):
    """A baseline did not return a valid decision; the experiment must stop."""


def schedule(config: Experiment, seed: int) -> Iterator[tuple[dict[str, int], tuple[str, ...]]]:
    """Recreate identical draws and tie priorities for each format, independent of play."""
    values = Random(f"values:{seed}")
    ties = Random(f"ties:{seed}")
    for _ in range(config.rounds):
        draws = {b: values.randint(config.uniform.low, config.uniform.high) for b in config.ids}
        order = list(config.ids)
        if config.tie_rule == "random":
            ties.shuffle(order)
        yield draws, tuple(order)


def collect_bids(
    config: Experiment,
    key: RoundKey,
    agents: dict[str, Agent],
    values: dict[str, int],
    previous: RoundResult | None,
    events: list[Event],
) -> dict[str, int]:
    observations = {b: observe(config, key, b, values[b], previous) for b in config.ids}
    for bidder, observation in observations.items():
        events.append(
            Event(context=key, actor=bidder, data=ObservationSent(observation=observation))
        )

    bids = {}
    for bidder, observation in observations.items():
        try:
            action = Action.model_validate(agents[bidder].decide(observation), strict=True)
        except Exception as exc:
            reason = f"{bidder} failed to submit a valid action: {exc}"
            events.append(Event(context=key, actor=bidder, data=BidRejected(reason=reason)))
            raise InvalidAction(reason) from exc
        events.append(Event(context=key, actor=bidder, data=ActionReceived(action=action)))
        if action.bid is not None:
            bids[bidder] = action.bid
    return bids


def play_round(
    config: Experiment,
    key: RoundKey,
    agents: dict[str, Agent],
    values: dict[str, int],
    order: tuple[str, ...],
    previous: RoundResult | None,
    events: list[Event],
) -> RoundResult:
    events.append(Event(context=key, data=RoundOpened(tie_order=order)))
    events.append(Event(context=key, data=ValuesAssigned(values=values)))
    bids = collect_bids(config, key, agents, values, previous, events)
    events.extend(authorize(key, bidder, bid) for bidder, bid in bids.items())
    outcome = clear(key.format, bids.items(), config.reserve, order)
    result = RoundResult(key, values, bids, order, outcome)
    events.append(Event(context=key, data=RoundClosed(outcome=outcome)))
    events.extend(expected_receipts(result))
    return result


def run(config: Experiment, store: EventStore, factory: AgentFactory = Baseline) -> str:
    run_id = uuid4().hex
    start = ExperimentStarted(config=config, code_version=version("agentic-auctions"))
    sequence = store.append(run_id, 1, [Event(data=start)])
    for seed, format in product(config.seeds, config.formats):
        agents = {b.id: factory(b, Random(f"agent:{seed}:{b.id}")) for b in config.bidders}
        previous = None
        for number, (values, order) in enumerate(schedule(config, seed), 1):
            key = RoundKey(seed=seed, format=format, number=number)
            events: list[Event] = []
            try:
                previous = play_round(config, key, agents, values, order, previous, events)
            except InvalidAction as exc:
                events.append(Event(data=ExperimentFailed(reason=str(exc))))
                store.append(run_id, sequence, events)
                raise InvalidAction(f"run {run_id}, {key}: {exc}") from exc
            sequence = store.append(run_id, sequence, events)
    store.append(run_id, sequence, [Event(data=ExperimentEnded())])
    return run_id
