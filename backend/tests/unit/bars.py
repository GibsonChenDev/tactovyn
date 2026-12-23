"""Bars for tests: built from open/high/low/close quads, or a seeded random walk."""

from __future__ import annotations

import random

from app.domain.strategy.events import Bar

M5 = 300_000
Quad = tuple[int, int, int, int]  # open, high, low, close


def to_bars(quads: list[Quad], timeframe_ms: int = M5) -> list[Bar]:
    return [
        Bar(i * timeframe_ms, (i + 1) * timeframe_ms, o, h, lo, c)
        for i, (o, h, lo, c) in enumerate(quads)
    ]


def walk(seed: int, count: int, step: int = 12) -> list[Bar]:
    rng = random.Random(seed)
    quads: list[Quad] = []
    price = 10_000
    for _ in range(count):
        open_ = price + rng.randint(-2, 2)  # small gaps between bars
        close = open_ + rng.randint(-step, step)
        high = max(open_, close) + rng.randint(0, step)
        low = min(open_, close) - rng.randint(0, step)
        quads.append((open_, high, low, close))
        price = close
    return to_bars(quads)
