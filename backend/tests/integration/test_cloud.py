"""Cloud report service (T14): invited sign-in, ownership, CSRF, and that an uploaded
report is shown exactly as the desktop program computed it."""

from __future__ import annotations

import copy
import datetime as dt
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.api.auth import COOKIE
from app.application import accounts
from app.infrastructure import cloud_client
from app.infrastructure.db.models import User
from tests.integration.support import make_client, make_cloud_client
from tests.integration.test_auto_api import FAST, auto_session, run
from tests.integration.test_replay_api import new_session, step

CLOUD_URL = "https://cloud.test"
HEADERS = {"X-Tactovyn-Request": "1"}
INVESTOR = ("ivy", "ivy-password-1")
OTHER = ("otto", "otto-password-1")
ADMIN = ("boss", "boss-password-1")
CREDENTIALS = {"username": INVESTOR[0], "password": INVESTOR[1]}


@pytest.fixture
def cloud(tmp_path: Path) -> TestClient:
    client = make_cloud_client(tmp_path / "cloud")
    with client.app.state.session_factory() as db:  # type: ignore[attr-defined]
        accounts.create_user(db, *INVESTOR, "INVESTOR")
        accounts.create_user(db, *OTHER, "INVESTOR")
        db.commit()
    return client


def browser(cloud: TestClient, who: tuple[str, str] | None = None) -> TestClient:
    """A separate browser on the same service, signed in when ``who`` is given."""
    client = TestClient(cloud.app)
    if who is not None:
        assert sign_in(client, *who).status_code == 200
    return client


def sign_in(client: TestClient, username: str, password: str) -> Any:
    body = {"username": username, "password": password}
    return client.post("/api/v1/auth/login", json=body, headers=HEADERS)


def bridge(cloud: TestClient | None) -> cloud_client.Transport:
    """Carries the desktop program's calls to the cloud service under test."""
    wire = TestClient(cloud.app) if cloud is not None else None

    def send(method: str, url: str, headers: dict[str, str], body: bytes | None) -> Any:
        if wire is None or not url.startswith(CLOUD_URL + "/"):
            raise cloud_client.Unreachable("no route")
        response = wire.request(method, url[len(CLOUD_URL) :], headers=headers, content=body)
        return cloud_client.Reply(
            response.status_code, response.json() if response.content else None
        )

    return send


@pytest.fixture
def desktop(market_root: Path, tmp_path: Path, cloud: TestClient) -> TestClient:
    client = make_client(market_root, tmp_path / "desktop")
    client.app.state.cloud_transport = bridge(cloud)  # type: ignore[attr-defined]
    return client


def link(desktop: TestClient, who: tuple[str, str] = INVESTOR, url: str = CLOUD_URL) -> Any:
    body = {"url": url, "username": who[0], "password": who[1]}
    return desktop.put("/api/v1/cloud/link", json=body)


def upload(desktop: TestClient, session: dict[str, Any]) -> Any:
    return desktop.post(f"/api/v1/sessions/{session['id']}/upload")


@pytest.fixture
def uploaded(desktop: TestClient) -> Iterator[tuple[dict[str, Any], str]]:
    """A completed automatic backtest on the desktop, uploaded by the investor."""
    assert link(desktop).status_code == 200
    session = auto_session(desktop)
    run(desktop, session)
    response = upload(desktop, session)
    assert response.status_code == 200, response.text
    yield session, response.json()["cloud_report_id"]


# ------------------------------------------------------------------------ sign-in


def test_nothing_is_readable_without_signing_in(cloud: TestClient) -> None:
    assert cloud.get("/api/v1/app").json() == {"mode": "cloud", "version": "0.1.0", "user": None}
    for path in ("/api/v1/cloud/reports", "/api/v1/sessions/x/report", "/api/v1/sessions/x/rr"):
        response = cloud.get(path)
        assert response.status_code == 401, path
        assert response.json()["code"] == "UNAUTHORIZED"


def test_the_cloud_has_none_of_the_desktop_routes(cloud: TestClient) -> None:
    visitor = browser(cloud, INVESTOR)
    for path in ("/api/v1/sessions", "/api/v1/datasets", "/api/v1/data/download", "/api/docs"):
        assert visitor.get(path).status_code == 404, path
    assert visitor.post("/api/v1/sessions", json={}, headers=HEADERS).status_code in (404, 405)


def test_sign_in_sets_a_script_proof_same_site_cookie(cloud: TestClient) -> None:
    response = sign_in(cloud, *INVESTOR)
    assert response.status_code == 200
    assert response.json() == {"username": "ivy", "role": "INVESTOR"}
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie and "path=/" in cookie
    assert cloud.get("/api/v1/app").json()["user"] == {"username": "ivy", "role": "INVESTOR"}

    assert cloud.post("/api/v1/auth/logout", headers=HEADERS).status_code == 204
    assert cloud.get("/api/v1/app").json()["user"] is None
    assert cloud.get("/api/v1/cloud/reports").status_code == 401


def test_a_signed_out_cookie_is_dead_on_the_server(cloud: TestClient) -> None:
    sign_in(cloud, *INVESTOR)
    stolen = cloud.cookies.get(COOKIE)
    assert stolen
    cloud.post("/api/v1/auth/logout", headers=HEADERS)
    thief = TestClient(cloud.app, cookies={COOKIE: stolen})
    assert thief.get("/api/v1/cloud/reports").status_code == 401


def test_username_is_case_insensitive_and_secure_cookie_is_the_default(tmp_path: Path) -> None:
    cloud = make_cloud_client(tmp_path, cookie_secure=True)
    response = sign_in(cloud, "  BOSS ", ADMIN[1])
    assert response.status_code == 200
    assert "secure" in response.headers["set-cookie"].lower()
    assert response.headers["strict-transport-security"]


def test_wrong_password_and_unknown_account_look_the_same(cloud: TestClient) -> None:
    wrong = sign_in(cloud, INVESTOR[0], "not-the-password")
    unknown = sign_in(cloud, "nobody", "not-the-password")
    local = sign_in(cloud, "local", "")
    for response in (wrong, unknown, local):
        assert response.status_code == 401
        assert response.json() == wrong.json()
        assert "set-cookie" not in response.headers


def test_sign_in_from_another_site_is_refused(cloud: TestClient) -> None:
    body = {"username": INVESTOR[0], "password": INVESTOR[1]}
    response = cloud.post("/api/v1/auth/login", json=body)
    assert response.status_code == 403
    assert response.json()["code"] == "CSRF_REJECTED"


def test_five_wrong_passwords_lock_the_account_for_a_while(cloud: TestClient) -> None:
    for _ in range(accounts.MAX_FAILED_LOGINS):
        assert sign_in(cloud, INVESTOR[0], "guess-guess-guess").status_code == 401
    locked = sign_in(cloud, *INVESTOR)
    assert locked.status_code == 429
    assert locked.json()["code"] == "TOO_MANY_ATTEMPTS"
    assert sign_in(cloud, *OTHER).status_code == 200  # only that account

    past = dt.datetime.now(dt.UTC) - dt.timedelta(seconds=1)
    with cloud.app.state.session_factory() as db:  # type: ignore[attr-defined]
        db.execute(update(User).where(User.username == "ivy").values(locked_until=past))
        db.commit()
    assert sign_in(browser(cloud), *INVESTOR).status_code == 200


def test_a_disabled_account_is_signed_out_everywhere(cloud: TestClient) -> None:
    visitor = browser(cloud, INVESTOR)
    with cloud.app.state.session_factory() as db:  # type: ignore[attr-defined]
        accounts.set_active(db, "ivy", False)
        db.commit()
    assert visitor.get("/api/v1/cloud/reports").status_code == 401
    refused = sign_in(browser(cloud), *INVESTOR)
    assert (refused.status_code, refused.json()["code"]) == (401, "ACCOUNT_DISABLED")


def test_changing_the_password_ends_every_other_sign_in(cloud: TestClient) -> None:
    here, elsewhere = browser(cloud, INVESTOR), browser(cloud, INVESTOR)
    device = cloud.post("/api/v1/auth/device", json=CREDENTIALS)
    bearer = {"Authorization": f"Bearer {device.json()['token']}"}
    assert TestClient(cloud.app).get("/api/v1/cloud/reports", headers=bearer).status_code == 200

    def change(current: str, new: str, headers: dict[str, str] = HEADERS) -> Any:
        body = {"current_password": current, "new_password": new}
        return here.post("/api/v1/auth/password", json=body, headers=headers)

    assert change(INVESTOR[1], "a-new-password-2", headers={}).status_code == 403
    assert change("wrong-current-pw", "a-new-password-2").json()["code"] == "WRONG_PASSWORD"
    assert change(INVESTOR[1], "short").json()["code"] == "WEAK_PASSWORD"
    assert change(INVESTOR[1], "a-new-password-2").status_code == 204

    assert here.get("/api/v1/cloud/reports").status_code == 200
    assert elsewhere.get("/api/v1/cloud/reports").status_code == 401
    assert TestClient(cloud.app).get("/api/v1/cloud/reports", headers=bearer).status_code == 401
    assert sign_in(browser(cloud), *INVESTOR).status_code == 401
    assert sign_in(browser(cloud), INVESTOR[0], "a-new-password-2").status_code == 200


def test_a_device_token_cannot_change_the_account(cloud: TestClient) -> None:
    device = cloud.post("/api/v1/auth/device", json=CREDENTIALS)
    bearer = {"Authorization": f"Bearer {device.json()['token']}"}
    body = {"current_password": INVESTOR[1], "new_password": "a-new-password-2"}
    response = TestClient(cloud.app).post("/api/v1/auth/password", json=body, headers=bearer)
    assert response.status_code == 403


def test_the_configured_administrator_is_created_once(tmp_path: Path) -> None:
    first = make_cloud_client(tmp_path)
    assert sign_in(first, *ADMIN).json() == {"username": "boss", "role": "ADMIN"}
    # A restart with another configured password must not reset the account.
    again = make_cloud_client(tmp_path, admin_password="another-password-9")
    assert sign_in(again, ADMIN[0], "another-password-9").status_code == 401
    assert sign_in(again, *ADMIN).status_code == 200


def test_the_cloud_image_refuses_to_start_without_a_database_or_with_a_weak_admin(
    tmp_path: Path,
) -> None:
    from app.config import Settings
    from app.main import create_app

    with pytest.raises(RuntimeError, match="TACTOVYN_DATABASE_URL is not set"):
        create_app(Settings(mode="cloud", data_dir=tmp_path, require_database_url=True))
    with pytest.raises(RuntimeError, match="at least 10 characters"):
        make_cloud_client(tmp_path / "weak", admin_password="short")


def test_a_provider_style_database_address_is_accepted() -> None:
    from app.config import Settings

    for given in (
        "postgres://u:p@host/db?sslmode=require",
        "postgresql://u:p@host/db?sslmode=require",
    ):
        url = Settings(database_url=given).resolved_database_url
        assert url == "postgresql+psycopg://u:p@host/db?sslmode=require"
    kept = "postgresql+psycopg://u:p@host/db"
    assert Settings(database_url=kept).resolved_database_url == kept


def test_responses_carry_the_protective_headers(cloud: TestClient) -> None:
    response = cloud.get("/api/v1/app")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["cache-control"] == "no-store"


def test_an_oversized_upload_is_refused_before_it_is_read(cloud: TestClient) -> None:
    visitor = browser(cloud, INVESTOR)
    huge = b"[" + b"0," * (5 * 1024 * 1024) + b"0]"
    declared = visitor.post("/api/v1/cloud/reports", content=huge, headers=HEADERS)
    assert (declared.status_code, declared.json()["code"]) == (413, "BODY_TOO_LARGE")

    def chunks() -> Iterator[bytes]:
        for start in range(0, len(huge), 1024 * 1024):
            yield huge[start : start + 1024 * 1024]

    streamed = visitor.post("/api/v1/cloud/reports", content=chunks(), headers=HEADERS)
    assert streamed.status_code == 413


# ------------------------------------------------------------------- linking


def test_linking_needs_an_https_address_of_a_tactovyn_cloud(desktop: TestClient) -> None:
    assert desktop.get("/api/v1/cloud/link").json() == {
        "linked": False, "url": None, "username": None, "linked_at_utc_ms": None,
    }  # fmt: skip
    for url in ("cloud.test", "http://cloud.test", "ftp://cloud.test", "https://u:p@cloud.test"):
        response = link(desktop, url=url)
        assert (response.status_code, response.json()["code"]) == (422, "INVALID_CLOUD_URL"), url
    elsewhere = link(desktop, url="https://elsewhere.test")
    assert (elsewhere.status_code, elsewhere.json()["code"]) == (502, "CLOUD_UNREACHABLE")
    wrong = link(desktop, (INVESTOR[0], "not-the-password"))
    assert (wrong.status_code, wrong.json()["code"]) == (422, "CLOUD_SIGN_IN_FAILED")
    assert desktop.get("/api/v1/cloud/link").json()["linked"] is False


def test_linking_keeps_a_token_and_never_shows_it(desktop: TestClient) -> None:
    response = link(desktop, url=CLOUD_URL + "/")
    assert response.status_code == 200
    body = response.json()
    assert (body["linked"], body["url"], body["username"]) == (True, CLOUD_URL, "ivy")
    assert set(body) == {"linked", "url", "username", "linked_at_utc_ms"}
    assert desktop.get("/api/v1/cloud/link").json() == body


def test_upload_needs_a_link_and_a_finished_backtest(desktop: TestClient) -> None:
    session = auto_session(desktop)
    response = upload(desktop, session)
    assert (response.status_code, response.json()["code"]) == (409, "CLOUD_NOT_LINKED")
    link(desktop)
    response = upload(desktop, session)  # never run
    assert (response.status_code, response.json()["code"]) == (409, "REPORT_NOT_READY")
    assert desktop.get("/api/v1/cloud/uploads").json() == []
    assert upload(desktop, {"id": "missing"}).status_code == 404


def test_unlinking_revokes_the_token_on_the_cloud(desktop: TestClient, cloud: TestClient) -> None:
    link(desktop)
    with desktop.app.state.session_factory() as db:  # type: ignore[attr-defined]
        from app.infrastructure.db.models import CloudLink

        token = db.query(CloudLink).one().token
    bearer = {"Authorization": f"Bearer {token}"}
    assert TestClient(cloud.app).get("/api/v1/cloud/reports", headers=bearer).status_code == 200
    assert desktop.delete("/api/v1/cloud/link").json()["linked"] is False
    assert TestClient(cloud.app).get("/api/v1/cloud/reports", headers=bearer).status_code == 401


def test_a_password_reset_asks_the_desktop_to_link_again(
    desktop: TestClient, cloud: TestClient, uploaded: tuple[dict[str, Any], str]
) -> None:
    session, _ = uploaded
    with cloud.app.state.session_factory() as db:  # type: ignore[attr-defined]
        accounts.set_password(db, "ivy", "reset-password-3")
        db.commit()
    response = upload(desktop, session)
    assert (response.status_code, response.json()["code"]) == (409, "CLOUD_LINK_EXPIRED")


# ------------------------------------------------------------ uploaded reports

DESKTOP_ONLY = ("comparable",)


def test_the_cloud_shows_exactly_what_the_desktop_computed(
    desktop: TestClient, cloud: TestClient, uploaded: tuple[dict[str, Any], str]
) -> None:
    session, report_id = uploaded
    here, there = f"/api/v1/sessions/{session['id']}", f"/api/v1/sessions/{report_id}"
    visitor = browser(cloud, INVESTOR)

    local = desktop.get(f"{here}/report").json()
    remote = visitor.get(f"{there}/report").json()
    assert remote["session"]["id"] == report_id
    assert remote["comparable"] == []
    assert local["performance"]["closed"] >= 2  # the comparison below is not of empty reports
    local["session"]["id"] = report_id
    local["comparable"] = []
    assert remote == local

    for cohort in ("SIGNALS", "TRADES"):
        local_rr = desktop.get(f"{here}/rr", params={"cohort": cohort}).json()
        remote_rr = visitor.get(f"{there}/rr", params={"cohort": cohort}).json()
        assert remote_rr.pop("session_id") == report_id
        assert local_rr.pop("session_id") == session["id"]
        assert remote_rr == local_rr
        assert len(remote_rr["targets"]) == 20
        local_csv = desktop.get(f"{here}/rr.csv", params={"cohort": cohort})
        remote_csv = visitor.get(f"{there}/rr.csv", params={"cohort": cohort})
        assert remote_csv.content == local_csv.content
        assert remote_csv.headers["content-type"] == local_csv.headers["content-type"]

    for part in ("strategy", "intents"):
        assert visitor.get(f"{there}/{part}").json() == desktop.get(f"{here}/{part}").json()
    local_trading = desktop.get(f"{here}/trading").json()
    local_trading["session"]["id"] = report_id
    assert visitor.get(f"{there}/trading").json() == local_trading

    local_csv = desktop.get(f"{here}/report/trades.csv")
    remote_csv = visitor.get(f"{there}/report/trades.csv")
    assert remote_csv.content == local_csv.content
    assert remote_csv.content.startswith(b"\xef\xbb\xbf")
    assert "attachment" in remote_csv.headers["content-disposition"]

    context = visitor.get(f"/api/v1/cloud/reports/{report_id}/context").json()
    datasets = {d["id"]: d for d in desktop.get("/api/v1/datasets").json()}
    assert context["dataset"] == datasets[session["dataset_id"]]
    assert context["strategies"] == desktop.get("/api/v1/strategies").json()
    assert (context["owner"], context["app_version"]) == ("ivy", "0.1.0")

    (listed,) = visitor.get("/api/v1/cloud/reports").json()
    summary = listed["summary"]
    assert (listed["id"], listed["owner"], listed["uploads"]) == (report_id, "ivy", 1)
    assert listed["package_hash"] == context["package_hash"]
    assert summary["name"] == local["session"]["name"]
    assert (summary["mode"], summary["symbol"]) == ("AUTO", "EURUSD")
    assert (summary["start_date"], summary["end_date"]) == ("2025-03-07", "2025-03-10")
    for key in ("net_pnl", "return_pct", "closed", "win_rate_pct"):
        assert summary[key] == local["performance"][key]
    assert summary["max_equity_drawdown_pct"] == local["account"]["max_equity_drawdown_pct"]
    assert summary["dataset_hash"] == datasets[session["dataset_id"]]["content_hash"]
    assert summary["synthetic"] is True and summary["provisional"] is False


def test_the_cloud_cannot_recompute_another_rr_grid(
    cloud: TestClient, uploaded: tuple[dict[str, Any], str]
) -> None:
    _, report_id = uploaded
    visitor = browser(cloud, INVESTOR)
    url = f"/api/v1/sessions/{report_id}/rr"
    same = {"cohort": "TRADES", "low": "0.50", "high": "10", "step": "0.5", "threshold": "50.0"}
    assert visitor.get(url, params=same).status_code == 200
    for other in ({"high": "5"}, {"step": "1"}, {"threshold": "60"}, {"low": "abc"}):
        for path in (url, url + ".csv"):
            response = visitor.get(path, params=other)
            assert (response.status_code, response.json()["code"]) == (409, "RR_GRID_FIXED")
    assert visitor.get(url, params={"cohort": "OTHER"}).status_code == 422


def test_an_investor_sees_only_their_own_reports_and_an_administrator_all(
    cloud: TestClient, uploaded: tuple[dict[str, Any], str]
) -> None:
    _, report_id = uploaded
    owner, other, admin = browser(cloud, INVESTOR), browser(cloud, OTHER), browser(cloud, ADMIN)
    paths = [
        f"/api/v1/sessions/{report_id}/{part}"
        for part in (
            "report",
            "rr",
            "rr.csv",
            "report/trades.csv",
            "strategy",
            "intents",
            "trading",
        )
    ] + [f"/api/v1/cloud/reports/{report_id}/context"]

    assert other.get("/api/v1/cloud/reports").json() == []
    for path in paths:
        refused = other.get(path)
        assert (refused.status_code, refused.json()["code"]) == (404, "REPORT_NOT_FOUND"), path
        assert owner.get(path).status_code == 200, path
        assert admin.get(path).status_code == 200, path
    assert [r["owner"] for r in admin.get("/api/v1/cloud/reports").json()] == ["ivy"]

    delete = f"/api/v1/cloud/reports/{report_id}"
    assert other.delete(delete, headers=HEADERS).status_code == 404
    assert owner.delete(delete).status_code == 403  # no CSRF header
    assert owner.get(paths[0]).status_code == 200
    assert owner.delete(delete, headers=HEADERS).status_code == 204
    assert owner.get(paths[0]).status_code == 404
    assert admin.get("/api/v1/cloud/reports").json() == []


def test_two_accounts_uploading_the_same_backtest_keep_separate_copies(
    desktop: TestClient, cloud: TestClient, uploaded: tuple[dict[str, Any], str]
) -> None:
    session, first_id = uploaded
    assert link(desktop, OTHER).status_code == 200
    second_id = upload(desktop, session).json()["cloud_report_id"]
    assert second_id != first_id
    assert [r["id"] for r in browser(cloud, INVESTOR).get("/api/v1/cloud/reports").json()] == [
        first_id
    ]
    assert [r["id"] for r in browser(cloud, OTHER).get("/api/v1/cloud/reports").json()] == [
        second_id
    ]
    assert len(browser(cloud, ADMIN).get("/api/v1/cloud/reports").json()) == 2


def test_a_manual_backtest_that_went_on_replaces_its_cloud_copy(
    desktop: TestClient, cloud: TestClient
) -> None:
    link(desktop)
    session = new_session(desktop, **FAST)
    step(desktop, session, unit="1D", count=1)
    first = upload(desktop, session).json()
    assert first["current"] is True
    visitor = browser(cloud, INVESTOR)
    before = visitor.get(f"/api/v1/sessions/{first['cloud_report_id']}/report").json()
    assert before["provisional"] is True
    assert before["as_of_utc_ms"] == session["cursor_utc_ms"]

    step(desktop, session, unit="1D", count=1)
    (stale,) = desktop.get("/api/v1/cloud/uploads").json()
    assert (stale["session_id"], stale["current"]) == (session["id"], False)

    second = upload(desktop, session).json()
    assert second["cloud_report_id"] == first["cloud_report_id"]
    assert second["current"] is True
    (listed,) = visitor.get("/api/v1/cloud/reports").json()
    assert listed["uploads"] == 2
    assert listed["summary"]["as_of_utc_ms"] == session["cursor_utc_ms"]
    after = visitor.get(f"/api/v1/sessions/{first['cloud_report_id']}/report").json()
    assert after["as_of_utc_ms"] == session["cursor_utc_ms"] > before["as_of_utc_ms"]


def test_a_malformed_or_inconsistent_package_is_refused(
    desktop: TestClient, cloud: TestClient, uploaded: tuple[dict[str, Any], str]
) -> None:
    session, report_id = uploaded
    with desktop.app.state.session_factory() as db:  # type: ignore[attr-defined]
        from app.api import cloud_package
        from app.api.deps import ensure_local_user

        store = desktop.app.state.market_store  # type: ignore[attr-defined]
        good = cloud_package.build(db, store, ensure_local_user(db), session["id"]).model_dump(
            mode="json"
        )
    visitor = browser(cloud, INVESTOR)

    def send(package: dict[str, Any]) -> Any:
        return visitor.post("/api/v1/cloud/reports", json=package, headers=HEADERS)

    assert send(good).json()["replaced"] is True

    missing = copy.deepcopy(good)
    del missing["report"]["performance"]["net_pnl"]
    assert send(missing).status_code == 422
    future = {**good, "package_version": 2}
    assert send(future).status_code == 422
    mixed = copy.deepcopy(good)
    mixed["rr"]["TRADES"]["session_id"] = "another-session"
    assert send(mixed).json()["code"] == "PACKAGE_INCONSISTENT"
    swapped = copy.deepcopy(good)
    swapped["rr"]["TRADES"] = swapped["rr"]["SIGNALS"]
    assert send(swapped).json()["code"] == "PACKAGE_INCONSISTENT"
    unfinished = copy.deepcopy(good)
    unfinished["report"]["session"]["state"] = "RUNNING"
    assert send(unfinished).json()["code"] == "REPORT_NOT_READY"

    # None of the refused uploads touched the stored copy.
    (listed,) = visitor.get("/api/v1/cloud/reports").json()
    assert (listed["id"], listed["uploads"]) == (report_id, 2)
    assert (
        send(good).status_code == 200
        and visitor.post("/api/v1/cloud/reports", json=good).status_code == 403
    )  # the same upload from another site's page


def test_a_package_from_an_older_desktop_program_is_still_accepted(
    desktop: TestClient, cloud: TestClient, uploaded: tuple[dict[str, Any], str]
) -> None:
    """Fields added to the package later have defaults that describe the older programs."""
    session, report_id = uploaded
    with desktop.app.state.session_factory() as db:  # type: ignore[attr-defined]
        from app.api import cloud_package
        from app.api.deps import ensure_local_user

        store = desktop.app.state.market_store  # type: ignore[attr-defined]
        older = cloud_package.build(db, store, ensure_local_user(db), session["id"]).model_dump(
            mode="json"
        )
    for name in ("pending_swings", "gives_signals", "timeframes"):
        del older["strategy"][name]
    for described in older["strategies"]:
        for name in (
            "timeframe_count",
            "options",
            "warmup_bars",
            "warmup_hours_at_least",
            "gives_signals",
        ):
            del described[name]
    del older["report"]["session"]["config"]["strategy_params"]

    visitor = browser(cloud, INVESTOR)
    assert visitor.post("/api/v1/cloud/reports", json=older, headers=HEADERS).status_code == 200
    state = visitor.get(f"/api/v1/sessions/{report_id}/strategy").json()
    assert (state["pending_swings"], state["gives_signals"]) == ([], True)
    context = visitor.get(f"/api/v1/cloud/reports/{report_id}/context").json()
    mtf = next(s for s in context["strategies"] if s["id"] == "mtf_structure_choch")
    assert (mtf["timeframe_count"], mtf["options"], mtf["warmup_bars"]) == (2, [], 100)


# ---------------------------------------------------------------- command line


def test_an_uploaded_report_carries_only_the_timeframe_of_the_backtest(
    desktop: TestClient, cloud: TestClient
) -> None:
    """The other timeframes a strategy works out are for the charts, which stay here."""
    assert link(desktop).status_code == 200
    session = auto_session(
        desktop,
        strategy_id="smc_v1",
        strategy_version="0.1.0",
        anchor_timeframe="15m",
        confirm_timeframe="15m",
    )
    run(desktop, session)
    here = desktop.get(f"/api/v1/sessions/{session['id']}/strategy").json()
    assert here["timeframes"] == ["15m", "5m", "1H", "4H"]
    assert {event["timeframe"] for event in here["events"]} >= {"5m", "15m"}
    response = upload(desktop, session)
    assert response.status_code == 200, response.text
    report_id = response.json()["cloud_report_id"]
    there = browser(cloud, INVESTOR).get(f"/api/v1/sessions/{report_id}/strategy").json()
    assert there["timeframes"] == ["15m"]
    assert there["events"] == [e for e in here["events"] if e["timeframe"] == "15m"] != []
    assert {swing["timeframe"] for swing in there["pending_swings"]} <= {"15m"}


def test_accounts_are_managed_from_the_command_line(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from app import cli, config
    from tests.integration.support import database_url

    monkeypatch.setenv("TACTOVYN_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("TACTOVYN_DATABASE_URL", database_url(tmp_path))
    monkeypatch.setenv("TACTOVYN_MODE", "cloud")
    config.get_settings.cache_clear()
    try:
        assert cli.main(["user", "add", "Ivy"]) == 0
        password = next(
            line.split(": ")[1]
            for line in capsys.readouterr().out.splitlines()
            if "password" in line
        )
        assert cli.main(["user", "add", "ivy"]) == 1  # taken
        assert cli.main(["user", "add", "x"]) == 1  # invalid name
        assert cli.main(["user", "add", "boss2", "--role", "admin", "--password", "short"]) == 1
        capsys.readouterr()
        assert cli.main(["user", "list"]) == 0
        assert capsys.readouterr().out.split() == ["ivy", "INVESTOR"]

        cloud = make_cloud_client(tmp_path)
        assert sign_in(cloud, "ivy", password).json()["role"] == "INVESTOR"
        assert cli.main(["user", "password", "ivy", "--password", "chosen-password-7"]) == 0
        assert cloud.get("/api/v1/cloud/reports").status_code == 401  # signed out by the reset
        assert sign_in(cloud, "ivy", "chosen-password-7").status_code == 200
        assert cli.main(["user", "disable", "ivy"]) == 0
        assert sign_in(browser(cloud), "ivy", "chosen-password-7").status_code == 401
        assert cli.main(["user", "enable", "ivy"]) == 0
        assert sign_in(browser(cloud), "ivy", "chosen-password-7").status_code == 200
        assert cli.main(["user", "disable", "nobody"]) == 1
    finally:
        config.get_settings.cache_clear()
