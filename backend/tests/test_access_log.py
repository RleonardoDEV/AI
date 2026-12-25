"""Lo que el servidor apunta de cada petición, y lo que añade a cada respuesta."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from app.config import Settings
from app.context import AppContext
from app.db import Database
from app.main import create_app
from app.observability import access
from tests.api import Api


def _scope(path: str) -> dict[str, Any]:
    return {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [(b"host", b"test")],
        "client": ("127.0.0.1", 1),
        "server": ("test", 80),
    }


async def test_leaving_without_waiting_for_a_file_is_not_an_error(
    database: Database, tmp_path: Path
) -> None:
    async def gone() -> dict[str, Any]:
        return {"type": "http.disconnect"}

    async def send(message: Any) -> None:
        del message

    # Es lo que pasa con lo que faltaba por cargar al cambiar de pantalla.
    (tmp_path / "index.html").write_text("<!doctype html>", encoding="utf-8")
    settings = Settings(_env_file=None, log_level="ERROR", web_dist=str(tmp_path))
    app = create_app(AppContext(settings=settings, db=database), background=False)
    async with asyncio.timeout(5):
        await app(_scope("/index.html"), gone, send)


async def test_the_log_never_carries_what_the_address_hides(
    anon: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    lines: list[dict[str, Any]] = []

    class Recorder:
        def info(self, event: str, **values: Any) -> None:
            lines.append({"event": event, **values})

    monkeypatch.setattr(access, "log", Recorder())
    await anon.http.get("/api/v1/auth/invitations/un-secreto")
    assert [line["route"] for line in lines] == ["/auth/invitations/{token}"]
    assert "un-secreto" not in str(lines)


async def test_answers_are_not_kept_by_anyone_in_between(anon: Api) -> None:
    response = await anon.http.get("/api/v1/config")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-request-id"]
