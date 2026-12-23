"""Market-structure building blocks that strategies compose.

Everything here is a small state machine fed one closed bar at a time. A block knows
nothing about strategies, sessions or accounts, keeps its whole memory in a JSON-able
state object, and never revises what it has reported. A strategy version pins the blocks'
behaviour: a rule change in a block that a released strategy uses needs a new block (or a
new option that defaults to the old behaviour), never an edit that changes old results.
"""
