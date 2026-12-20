"""Mock operations are pure event descriptions; only the atomic log append posts them."""

from collections.abc import Iterator

from .events import BidAccepted, Event, Receipt
from .exchange import RoundKey, RoundResult


def authorization_id(key: RoundKey, bidder: str) -> str:
    """A stable, run-scoped key for the one allowed bid per bidder and round."""
    return f"mock:{key.seed}:{key.format}:{key.group}:{key.number}:{bidder}"


def authorize(key: RoundKey, bidder: str, bid: int) -> Event:
    return Event(
        context=key,
        actor=bidder,
        data=BidAccepted(bid=bid, authorization=authorization_id(key, bidder)),
    )


def expected_receipts(result: RoundResult) -> Iterator[Event]:
    winner, price = result.outcome.winner, result.outcome.price
    if winner is None and price:
        raise ValueError("cannot charge an unsold auction")
    if winner is not None:
        if winner not in result.bids or price > result.bids[winner]:
            raise ValueError("payment exceeds authorization")
        auth = authorization_id(result.key, winner)
        yield Event(
            context=result.key,
            actor=winner,
            data=Receipt(
                kind="PaymentSettled", reference=f"{auth}:charge", authorization=auth, amount=price
            ),
        )
        yield Event(
            context=result.key,
            actor=winner,
            data=Receipt(
                kind="PayoutSent",
                reference=f"{auth}:payout",
                authorization=auth,
                amount=result.values[winner],
            ),
        )
    for bidder, cap in result.bids.items():
        if bidder == winner and price == cap:
            continue
        auth = authorization_id(result.key, bidder)
        yield Event(
            context=result.key,
            actor=bidder,
            data=Receipt(
                kind="AuthorizationReleased",
                reference=f"{auth}:release",
                authorization=auth,
                amount=cap - price if bidder == winner else cap,
            ),
        )
