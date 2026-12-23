"""Desktop: the user's viewing preferences, kept between launches of the program."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field, StringConstraints

from app.application.preferences import MAX_KEYS, PreferenceStore

router = APIRouter(prefix="/api/v1/preferences", tags=["preferences"])

Key = Annotated[str, StringConstraints(pattern=r"^tactovyn\.[A-Za-z0-9.]{1,60}$")]
Value = Annotated[str, StringConstraints(max_length=20_000)]


class PreferencesOut(BaseModel):
    values: dict[str, str]


class PreferencesPatch(BaseModel):
    #: Only the keys that changed; null removes one.
    values: dict[Key, Value | None] = Field(max_length=MAX_KEYS)


def _store(request: Request) -> PreferenceStore:
    store: PreferenceStore = request.app.state.preferences
    return store


@router.get("")
def get_preferences(request: Request) -> PreferencesOut:
    return PreferencesOut(values=_store(request).read())


@router.patch("")
def patch_preferences(body: PreferencesPatch, request: Request) -> PreferencesOut:
    return PreferencesOut(values=_store(request).update(body.values))
