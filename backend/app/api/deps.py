"""Request-scoped dependencies."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.application.market_data import MonthFetcher
from app.infrastructure.db.models import User
from app.infrastructure.marketdata.reader import MarketDataStore

LOCAL_USER_ID = "00000000-0000-4000-8000-000000000001"


def get_store(request: Request) -> MarketDataStore:
    store: MarketDataStore = request.app.state.market_store
    return store


def get_fetcher(request: Request) -> MonthFetcher | None:
    """The background month downloader; None where downloading is not offered."""
    fetcher: MonthFetcher | None = getattr(request.app.state, "month_fetcher", None)
    return fetcher


FetcherDep = Annotated[MonthFetcher | None, Depends(get_fetcher)]


def get_db(request: Request) -> Iterator[Session]:
    """One transaction per request: committed on success, rolled back on any error.

    Used with ``scope="function"`` (see ``DbDep``) so the commit happens before the
    response is sent. Otherwise a client could receive "created" and immediately ask
    for the new record before it exists for other connections.
    """
    with request.app.state.session_factory() as session:
        try:
            yield session
            session.commit()
        except BaseException:
            session.rollback()
            raise


def ensure_local_user(db: Session) -> User:
    user = db.scalar(select(User).where(User.id == LOCAL_USER_ID))
    if user is None:
        user = User(id=LOCAL_USER_ID, username="local", role="LOCAL")
        db.add(user)
        db.flush()
    return user


def get_current_user(
    request: Request, db: Annotated[Session, Depends(get_db, scope="function")]
) -> User:
    """Desktop: the single local owner, without sign-in. The cloud service identifies
    people in ``app.api.auth`` and must never fall back to this."""
    if request.app.state.settings.is_cloud:
        raise RuntimeError("a desktop route was mounted on the cloud service")
    return ensure_local_user(db)


StoreDep = Annotated[MarketDataStore, Depends(get_store)]
DbDep = Annotated[Session, Depends(get_db, scope="function")]
UserDep = Annotated[User, Depends(get_current_user)]
