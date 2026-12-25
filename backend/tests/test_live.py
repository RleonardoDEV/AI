"""Avisos en directo: quién se entera de qué, y que se despidan cuando el servidor para."""

from __future__ import annotations

import asyncio
import json
import os
import signal
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.services.events import Event, EventBus
from tests.api import PASSWORD, Api

SPACE = uuid.uuid4()


def _events(body: str) -> list[tuple[str, dict[str, Any]]]:
    blocks = [block.split("\n") for block in body.strip().split("\n\n")]
    return [
        (name.removeprefix("event: "), json.loads(data.removeprefix("data: ")))
        for name, data in blocks
    ]


async def _listen(api: Api) -> asyncio.Task[httpx.Response]:
    """Abre el canal y espera a que esté puesto: lo que se publique después, le llega."""

    def channels() -> int:
        return sum(map(len, api.context.events._subscribers.values()))

    before = channels()
    channel = asyncio.create_task(api.http.get("/api/v1/events"))
    while channels() == before:
        assert not channel.done(), channel.result().text
        await asyncio.sleep(0.001)
    return channel


async def test_each_person_hears_only_about_what_they_can_see(admin: Api) -> None:
    ben = await admin.invite("Ben")
    shared, private = await admin.project("Compartido"), await admin.project("Reservado")
    await admin.put(f"/projects/{shared}/members/{ben.me['id']}", {"role": "VIEWER"})

    his, hers = await _listen(ben), await _listen(admin)
    await admin.task(private, "Lo que Ben no puede ver")
    await admin.task(shared, "Lo que sí")
    admin.context.events.close()

    heard = {name: _events((await one).text) for name, one in (("ben", his), ("ada", hers))}
    assert heard["ben"][0] == ("ready", {})
    assert {data["project_id"] for _, data in heard["ben"][1:]} == {shared}
    assert {data["project_id"] for _, data in heard["ada"][1:]} == {shared, private}


async def test_a_personal_notice_reaches_only_its_owner(admin: Api) -> None:
    ben = await admin.invite("Ben")
    his, hers = await _listen(ben), await _listen(admin)
    tenant = next(iter(admin.context.events._subscribers))
    admin.context.events.publish(tenant, Event("inbox", user_id=uuid.UUID(ben.me["id"])))
    admin.context.events.close()
    assert [name for name, _ in _events((await his).text)] == ["ready", "inbox"]
    assert [name for name, _ in _events((await hers).text)] == ["ready"]


async def test_the_channel_needs_a_session(anon: Api) -> None:
    await anon.get("/events", expect=401)


def test_spaces_do_not_hear_each_other() -> None:
    bus = EventBus()
    with bus.subscribe(SPACE) as ours, bus.subscribe(uuid.uuid4()) as theirs:
        bus.publish(SPACE, Event("task"))
        assert ours.get_nowait() == Event("task")
        assert theirs.empty()


def test_whoever_falls_behind_is_told_to_reload_everything() -> None:
    bus = EventBus()
    with bus.subscribe(SPACE) as slow:
        for _ in range(slow.maxsize + 1):
            bus.publish(SPACE, Event("task"))
        assert slow.get_nowait() == Event("resync")
        assert slow.empty()


def test_closing_delivers_what_was_pending_and_says_goodbye() -> None:
    bus = EventBus()
    with bus.subscribe(SPACE) as queue:
        bus.publish(SPACE, Event("task"))
        bus.close()
        assert [queue.get_nowait(), queue.get_nowait()] == [Event("task"), None]
    # Quien llega con el servidor ya parándose tampoco se queda esperando.
    with bus.subscribe(SPACE) as late:
        assert late.get_nowait() is None


@pytest.mark.skipif(sys.platform == "win32", reason="Windows no tiene SIGTERM")
def test_a_real_server_stops_at_once_with_someone_connected(tmp_path: Path) -> None:
    """De principio a fin y en su propio proceso: arranca de cero, atiende y para limpio."""
    with socket.socket() as free:
        free.bind(("127.0.0.1", 0))
        port = free.getsockname()[1]
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app", "--port", str(port)],
        cwd=Path(__file__).parents[1],
        env={
            **os.environ,
            "APP_ENV": "local",
            "AUTH_PROVIDER": "local",
            "LLM_PROVIDER": "local",
            "WEB_DIST": "",
            "DATABASE_URL": f"sqlite+aiosqlite:///{tmp_path / 'nueva.db'}",
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        with httpx.Client(
            base_url=f"http://127.0.0.1:{port}", headers={"X-Atalaya-Client": "native"}, timeout=20
        ) as web:
            for _ in range(200):
                try:
                    if web.get("/healthz").is_success:
                        break
                except httpx.TransportError:
                    time.sleep(0.1)
            person = {"name": "Ada", "email": "ada@example.com", "password": PASSWORD}
            session = web.post(
                "/api/v1/auth/setup", json={"workspace": "Acme", "client": "native", **person}
            ).json()
            headers = {"authorization": f"Bearer {session['token']}"}
            with web.stream("GET", "/api/v1/events", headers=headers) as channel:
                lines = channel.iter_lines()
                assert next(lines) == "event: ready"
                asked = time.monotonic()
                server.send_signal(signal.SIGTERM)
                # Termina bien: con un corte a medias, esto sería una excepción.
                assert [line for line in lines if line.startswith("event")] == []
        log, _ = server.communicate(timeout=20)
        assert time.monotonic() - asked < 5
        assert "Traceback" not in log, log
    finally:
        server.kill()
