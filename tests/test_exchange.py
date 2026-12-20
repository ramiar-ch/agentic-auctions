import pytest
from hypothesis import given
from hypothesis import strategies as st

from agentic_auctions.exchange import Outcome, clear

ORDER = ("a", "b", "c")


@pytest.mark.parametrize(
    ("bids", "reserve", "expected"),
    [
        ([("a", 0)], 0, ("a", 0)),
        ([], 0, (None, 0)),
        ([("b", 10), ("a", 10)], 0, ("a", 10)),
        ([("c", 10), ("b", 2)], 5, ("c", 5)),
        ([("b", 5)], 5, ("b", 5)),
        ([("c", 4)], 5, (None, 0)),
    ],
)
def test_second_price_boundaries(bids, reserve, expected):
    result = clear("second_price", bids, reserve, ORDER)
    assert (result.winner, result.price) == expected


@pytest.mark.parametrize(
    "bids", [[("a", -1)], [("a", 1), ("a", 2)], [("a", True)], [("a", 1.0)], [("d", 1)]]
)
def test_rejects_invalid_bids(bids):
    with pytest.raises(ValueError):
        clear("first_price", bids, 0, ORDER)


tick = st.integers(0, 100)


@given(
    st.sampled_from(["first_price", "second_price"]),
    st.dictionaries(st.sampled_from(ORDER), tick),
    tick,
    st.permutations(ORDER),
)
def test_allocation_is_independent_of_arrival_order(format, bids, reserve, order):
    result = clear(format, bids.items(), reserve, tuple(order))
    assert result == clear(format, reversed(bids.items()), reserve, tuple(order))
    if max(bids.values(), default=-1) < reserve:
        assert result == Outcome(winner=None, price=0)
    else:
        highest = max(bids.values())
        assert result.winner == next(b for b in order if bids.get(b) == highest)
        assert reserve <= result.price <= highest
        if format == "first_price":
            assert result.price == highest
        else:
            rivals = [v for b, v in bids.items() if b != result.winner]
            assert result.price == max([reserve, *rivals])


@given(tick, tick, tick, tick, st.one_of(tick, st.none()), st.permutations(ORDER))
def test_truthful_second_price_is_weakly_dominant(value, b, c, reserve, deviation, order):
    def utility(bid):
        bids = [("b", b), ("c", c)]
        if bid is not None:
            bids.append(("a", bid))
        result = clear("second_price", bids, reserve, tuple(order))
        return value - result.price if result.winner == "a" else 0

    assert utility(value) >= utility(deviation)
