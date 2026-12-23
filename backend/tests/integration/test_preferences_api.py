"""Viewing preferences survive a restart of the desktop program; the cloud keeps none."""

from __future__ import annotations

import json
from pathlib import Path

from app.application.preferences import FILE_NAME

from .support import make_client, make_cloud_client

URL = "/api/v1/preferences"


def test_preferences_survive_a_restart(tmp_path: Path) -> None:
    with make_client(tmp_path / "market", tmp_path / "data") as client:
        assert client.get(URL).json() == {"values": {}}
        first = {"tactovyn.chartBackground": "#ffffff", "tactovyn.fib": '{"levels":[0.5]}'}
        assert client.patch(URL, json={"values": first}).json() == {"values": first}
    with make_client(tmp_path / "market", tmp_path / "data") as client:
        assert client.get(URL).json() == {"values": first}


def test_a_change_keeps_the_other_keys_and_null_removes_one(tmp_path: Path) -> None:
    with make_client(tmp_path / "market", tmp_path / "data") as client:
        client.patch(URL, json={"values": {"tactovyn.a": "1", "tactovyn.b": "2"}})
        client.patch(URL, json={"values": {"tactovyn.a": None, "tactovyn.c": "3"}})
        assert client.get(URL).json() == {"values": {"tactovyn.b": "2", "tactovyn.c": "3"}}


def test_a_damaged_file_means_defaults_and_can_be_written_again(tmp_path: Path) -> None:
    data = tmp_path / "data"
    with make_client(tmp_path / "market", data) as client:
        for damaged in ("{half", "[1]", '{"tactovyn.a": 5}'):
            (data / FILE_NAME).write_text(damaged)
            assert client.get(URL).json() == {"values": {}}
        client.patch(URL, json={"values": {"tactovyn.a": "1"}})
        assert json.loads((data / FILE_NAME).read_text()) == {"tactovyn.a": "1"}


def test_unknown_names_and_oversized_values_are_refused(tmp_path: Path) -> None:
    with make_client(tmp_path / "market", tmp_path / "data") as client:
        for values in ({"other": "1"}, {"tactovyn.a": "x" * 20_001}, {"tactovyn.a": 5}):
            assert client.patch(URL, json={"values": values}).status_code == 422
        many = {f"tactovyn.k{i}": "1" for i in range(60)}
        more = {f"tactovyn.m{i}": "1" for i in range(60)}
        assert client.patch(URL, json={"values": many}).status_code == 200
        assert client.patch(URL, json={"values": more}).status_code == 422
        assert len(client.get(URL).json()["values"]) == 60


def test_the_cloud_service_has_no_preferences(tmp_path: Path) -> None:
    with make_cloud_client(tmp_path / "cloud") as client:
        assert client.get(URL).status_code == 404
