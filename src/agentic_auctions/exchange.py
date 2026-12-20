from collections.abc import Iterable
from dataclasses import dataclass

from .config import Amount, BidderId, Format, Model, Positive


class RoundKey(Model):
    seed: Amount
    format: Format
    group: str = "fixed"
    number: Positive


class Outcome(Model):
    winner: BidderId | None
    price: Amount


@dataclass(frozen=True)
class RoundResult:
    key: RoundKey
    values: dict[str, int]
    bids: dict[str, int]
    tie_order: tuple[str, ...]
    outcome: Outcome


def clear(
    format: Format,
    bids: Iterable[tuple[str, int]],
    reserve: int,
    tie_order: tuple[str, ...],
) -> Outcome:
    """Clear accepted bids only. Earlier positions have priority on a tie."""
    if format not in ("first_price", "second_price"):
        raise ValueError(f"unknown format: {format}")
    if type(reserve) is not int or reserve < 0:
        raise ValueError("invalid reserve")
    if len(set(tie_order)) != len(tie_order):
        raise ValueError("duplicate bidder in tie order")

    accepted: dict[str, int] = {}
    for bidder, amount in bids:
        if bidder in accepted or bidder not in tie_order:
            raise ValueError(f"duplicate or unknown bidder: {bidder}")
        if type(amount) is not int or amount < 0:
            raise ValueError("bid must be nonnegative integer ticks")
        accepted[bidder] = amount

    # Stable sorting retains the explicit priority, even for tied highest bids.
    eligible = [b for b in tie_order if b in accepted and accepted[b] >= reserve]
    if not eligible:
        return Outcome(winner=None, price=0)
    eligible.sort(key=accepted.__getitem__, reverse=True)
    winner = eligible[0]
    price = accepted[winner]
    if format == "second_price":
        price = accepted[eligible[1]] if len(eligible) > 1 else reserve
    return Outcome(winner=winner, price=price)
