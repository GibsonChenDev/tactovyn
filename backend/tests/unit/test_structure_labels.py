"""The label block on its own: what each swing is compared with."""

from __future__ import annotations

import json

from app.domain.strategy.events import Bar, Swing
from app.domain.strategy.structure.labels import (
    LabelledSwing,
    StructureLabel,
    SwingLabeler,
    SwingLabelerState,
)


def high(price: int, at: int) -> Swing:
    return Swing("HIGH", at, price, at + 2)


def low(price: int, at: int) -> Swing:
    return Swing("LOW", at, price, at + 2)


def bar(at: int, close: int, *, high: int | None = None, low: int | None = None) -> Bar:
    return Bar(
        at,
        at + 1,
        close,
        high if high is not None else close,
        low if low is not None else close,
        close,
    )


def labelled(swing: Swing, label: StructureLabel | None) -> LabelledSwing:
    return LabelledSwing(swing, label, None)


# ------------------------------------------------------------------------- labels


def test_a_swing_is_compared_with_the_previous_swing_of_the_same_kind() -> None:
    labeler = SwingLabeler()
    sequence = [
        low(100, 0),
        high(150, 10),
        low(120, 20),
        high(170, 30),
        low(110, 40),
        high(160, 50),
    ]
    found = [labeler.add(swing) for swing in sequence]
    assert [f.label for f in found] == [None, None, "HL", "HH", "LL", "LH"]
    assert [f.compared_to for f in found] == [None, None, *sequence[:4]]


def test_an_equal_swing_did_not_exceed_the_previous_one() -> None:
    labeler = SwingLabeler()
    for swing in (low(100, 0), high(150, 10)):
        labeler.add(swing)
    assert labeler.add(low(100, 20)).label == "HL"
    assert labeler.add(high(150, 30)).label == "LH"


def test_a_swing_can_be_compared_with_where_the_trend_began_instead() -> None:
    labeler = SwingLabeler()
    start = high(170, 10)
    for swing in (low(100, 0), start, low(90, 20), high(140, 30)):
        labeler.add(swing)
    found = labeler.add(high(150, 40), start)  # above the high before it, below the start
    assert (found.label, found.compared_to) == ("LH", start)
    # It is the high before the next one all the same.
    assert labeler.add(high(160, 50)).compared_to == high(150, 40)
    # The start itself is the furthest point of the trend before.
    assert labeler.add(start, start).label == "HH"
    assert labeler.add(low(90, 20), low(90, 20)).label == "LL"


def test_the_labeller_continues_from_its_saved_state() -> None:
    labeler = SwingLabeler()
    labeler.add(low(100, 0))
    labeler.add(high(150, 10))
    saved = json.loads(json.dumps(labeler.state.to_json()))
    resumed = SwingLabeler(SwingLabelerState.from_json(saved))
    assert resumed.add(low(90, 20)).label == "LL"
    assert resumed.add(high(151, 30)).label == "HH"
