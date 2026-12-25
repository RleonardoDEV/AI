"""El cliente web servido por la propia API: rutas, cachés y cabeceras de seguridad."""

from __future__ import annotations

import base64
import hashlib
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI

from app.web import mount_web
from tests.api import Api

THEME = 'document.title = "a";'
PAGE = f"<!doctype html><script>{THEME}</script><script type=module src=/assets/a-1.js></script>"


@pytest.fixture
async def web(tmp_path: Path) -> AsyncIterator[httpx.AsyncClient]:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text(PAGE, encoding="utf-8")
    (dist / "assets" / "a-1.js").write_text("1", encoding="utf-8")
    (dist / "manifest.webmanifest").write_text("{}", encoding="utf-8")
    (tmp_path / "secreto.txt").write_text("no", encoding="utf-8")
    app = FastAPI()
    assert mount_web(app, str(dist))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield client


async def test_any_screen_opens_the_same_document(web: httpx.AsyncClient) -> None:
    for path in ("/", "/projects/123/plan", "/settings"):
        response = await web.get(path)
        assert response.status_code == 200
        assert response.text == PAGE
        # Sin guardar: la versión nueva se ve en cuanto se publica.
        assert response.headers["cache-control"] == "no-cache"


async def test_only_the_scripts_of_the_page_can_run(web: httpx.AsyncClient) -> None:
    policy = (await web.get("/")).headers["content-security-policy"]
    scripts = next(part for part in policy.split("; ") if part.startswith("script-src"))
    own = base64.b64encode(hashlib.sha256(THEME.encode()).digest()).decode()
    assert scripts == f"script-src 'self' 'sha256-{own}'"


async def test_files_keep_their_type_and_cache(web: httpx.AsyncClient) -> None:
    script = await web.get("/assets/a-1.js")
    assert script.headers["content-type"].startswith("text/javascript")
    assert "immutable" in script.headers["cache-control"]
    manifest = await web.get("/manifest.webmanifest")
    assert manifest.headers["content-type"] == "application/manifest+json"
    assert manifest.headers["cache-control"] == "no-cache"


async def test_only_the_api_answers_to_other_origins(anon: Api) -> None:
    native = {"Origin": "tauri://localhost"}
    called = await anon.http.get("/api/v1/config", headers=native)
    assert called.headers["access-control-allow-origin"] == "tauri://localhost"
    # Con `Vary: Origin`, Safari descarga dos veces la letra que ya ha pedido por adelantado.
    other = await anon.http.get("/healthz", headers=native)
    assert other.status_code == 200
    assert not {"access-control-allow-origin", "vary"} & set(other.headers)


async def test_nothing_outside_the_folder_is_served(web: httpx.AsyncClient) -> None:
    for path in ("/../secreto.txt", "/%2e%2e/secreto.txt", "/assets/..%2f..%2fsecreto.txt"):
        response = await web.get(path)
        assert response.text != "no"


async def test_what_does_not_exist_is_not_a_page(web: httpx.AsyncClient) -> None:
    # Un script viejo que ya no está no puede contestar con HTML: el navegador lo ejecutaría.
    assert (await web.get("/assets/vieja-0.js")).status_code == 404
    assert (await web.get("/api/v1/no-existe")).status_code == 404


def test_without_a_build_there_is_only_the_api(tmp_path: Path) -> None:
    assert not mount_web(FastAPI(), "")
    assert not mount_web(FastAPI(), str(tmp_path))
