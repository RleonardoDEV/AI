"""Conector MCP: otro asistente consulta con la clave de una persona, y solo consulta."""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from sqlalchemy import func, select

import app.assistant.tools  # noqa: F401
from app.assistant.toolbox import TOOLS
from app.mcp.protocol import MODERN, SUPPORTED, RpcError, negotiate, parse, read_call
from app.mcp.server import EXPOSED
from app.models import AuditLog, PersonalToken, Project, utcnow
from tests.api import Api
from tests.test_api_projects import sample
from tests.test_collaboration import share

_META = "io.modelcontextprotocol"


class Client:
    """Lo que envía otro asistente: una petición suelta, con sus cabeceras."""

    def __init__(self, api: Api, secret: str) -> None:
        self.http, self.secret = api.anonymous().http, secret

    async def post(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        *,
        version: str = MODERN,
        **extra: Any,
    ) -> tuple[int, dict[str, Any]]:
        """`extra` cambia cabeceras (con guion bajo) para probar las que no cuadran."""
        params = dict(params or {})
        headers = {"Authorization": f"Bearer {self.secret}", "MCP-Protocol-Version": version}
        if version == MODERN:
            params["_meta"] = {
                f"{_META}/protocolVersion": version,
                f"{_META}/clientInfo": {"name": "pruebas", "version": "1"},
                f"{_META}/clientCapabilities": {},
            }
            headers["Mcp-Method"] = method
            if "name" in params:
                headers["Mcp-Name"] = params["name"]
        for name, value in extra.items():
            key = name.replace("_", "-")
            headers.pop(key, None)
            if value is not None:
                headers[key] = value
        body = {"jsonrpc": "2.0", "id": 7, "method": method, "params": params}
        response = await self.http.post("/mcp", json=body, headers=headers)
        return response.status_code, response.json()

    async def call(self, tool: str, **arguments: Any) -> dict[str, Any]:
        status, body = await self.post("tools/call", {"name": tool, "arguments": arguments})
        assert status == 200, body
        assert body["id"] == 7
        result: dict[str, Any] = body["result"]
        return result


async def connect(api: Api, **body: Any) -> Client:
    made = await api.post("/me/tokens", {"kind": "mcp", "name": "Mi asistente", **body}, expect=201)
    assert made["url"].endswith("/mcp")
    return Client(api, made["secret"])


# ── Quién puede ─────────────────────────────────────────────────────────────
@pytest.mark.parametrize("header", [None, "Basic abc", "Bearer", "Bearer atl_mcp_inventada"])
async def test_needs_a_key(admin: Api, header: str | None) -> None:
    http = admin.anonymous().http
    response = await http.post("/mcp", json={}, headers={"Authorization": header} if header else {})
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert response.json()["error"]["message"].startswith("Falta una clave válida")


async def test_other_credentials_do_not_work(admin: Api) -> None:
    """Ni la sesión de la aplicación ni una clave de calendario abren el conector."""
    made = await admin.post("/me/tokens", {"kind": "calendar", "name": "Agenda"}, expect=201)
    assert (await Client(admin, made["secret"]).post("tools/list"))[0] == 401
    response = await admin.http.post("/mcp", json={}, headers={"X-Atalaya-Client": "web"})
    assert response.status_code == 401


async def test_key_does_not_open_the_api(admin: Api) -> None:
    client = await connect(admin)
    response = await client.http.get(
        "/api/v1/projects", headers={"Authorization": f"Bearer {client.secret}"}
    )
    assert response.status_code == 401


async def test_revoked_and_expired(admin: Api) -> None:
    client = await connect(admin)
    assert (await client.post("tools/list"))[0] == 200
    async with admin.context.db.sessions() as db:
        token = (await db.scalars(select(PersonalToken))).one()
        assert token.last_used_at is not None
        token.expires_at = utcnow() - dt.timedelta(seconds=1)
        await db.commit()
    assert (await client.post("tools/list"))[0] == 401

    other = await connect(admin, name="Otra")
    [newest, _] = await admin.get("/me/tokens")
    await admin.delete(f"/me/tokens/{newest['id']}")
    assert (await other.post("tools/list"))[0] == 401


async def test_sees_only_its_projects(admin: Api) -> None:
    project = await sample(admin)
    guest = await admin.invite("Lucas", "MEMBER")
    client = await connect(guest)
    result = await client.call("get_portfolio")
    assert "PDC" not in result["content"][0]["text"]
    result = await client.call("get_project_health", project="PDC")
    assert result["isError"] is True
    assert "no existe o esta persona no tiene acceso" in result["content"][0]["text"]

    await share(admin, project, guest, "VIEWER")
    result = await client.call("get_project_health", project="PDC")
    assert result["isError"] is False


# ── Qué ofrece ──────────────────────────────────────────────────────────────
async def test_discover(admin: Api) -> None:
    client = await connect(admin)
    status, body = await client.post("server/discover")
    result = body["result"]
    assert status == 200
    assert result["resultType"] == "complete"
    assert result["supportedVersions"] == [MODERN]
    assert result["capabilities"] == {"tools": {}}
    assert "no cambian nada" in result["instructions"]
    assert result["_meta"][f"{_META}/serverInfo"]["title"] == "Atalaya"
    assert result["cacheScope"] == "public" and result["ttlMs"] > 0


async def test_tools_only_read(admin: Api) -> None:
    client = await connect(admin)
    _, body = await client.post("tools/list")
    tools = body["result"]["tools"]
    names = [t["name"] for t in tools]
    assert names == sorted(EXPOSED)
    for tool in tools:
        assert tool["title"] and tool["description"]
        assert tool["annotations"]["readOnlyHint"] is True
        assert tool["inputSchema"]["type"] == "object"
        assert tool["inputSchema"]["additionalProperties"] is False
    # Lo que no se ofrece son las que preparan algo que hay que confirmar en pantalla.
    assert set(TOOLS) - set(EXPOSED) == {
        "create_chart",
        "propose_baseline",
        "propose_changes",
        "propose_replan",
        "propose_report",
        "propose_routine",
    }


async def test_hidden_tools_cannot_be_called(admin: Api) -> None:
    project = await sample(admin)
    client = await connect(admin)
    for name in ("propose_changes", "propose_replan", "no_existe"):
        status, body = await client.post("tools/call", {"name": name, "arguments": {}})
        assert status == 200
        assert body["error"]["code"] == -32602
        assert name in body["error"]["message"]
    async with admin.context.db.sessions() as db:
        revision = await db.scalar(select(Project.revision))
        logs = await db.scalar(select(func.count(AuditLog.id)))
    for name in sorted(EXPOSED):
        await client.post("tools/call", {"name": name, "arguments": {}})
    async with admin.context.db.sessions() as db:
        assert await db.scalar(select(Project.revision)) == revision
        assert await db.scalar(select(func.count(AuditLog.id))) == logs
    assert project


async def test_answers_with_its_source(admin: Api) -> None:
    project = await sample(admin)
    client = await connect(admin)
    result = await client.call("list_tasks", project="PDC", filter="blocked")
    body = result["structuredContent"]
    assert body["as_of"] == "2026-12-24"
    [first, *_] = body["findings"]
    assert "bloqueada" in first["text"]
    assert first["kind"] == "FACT"
    assert first["source"].startswith("PDC")
    assert first["url"].startswith(f"http://test/projects/{project}/plan")
    # Para quien no lee el contenido estructurado, lo mismo en texto.
    assert first["text"] in result["content"][0]["text"]


async def test_wrong_arguments_explain_themselves(admin: Api) -> None:
    await sample(admin)
    client = await connect(admin)
    result = await client.call("list_tasks", project="PDC", inventado=1)
    assert result["isError"] is True
    assert "inventado" in result["content"][0]["text"]
    status, body = await client.post("tools/call", {"name": "list_tasks", "arguments": [1]})
    assert (status, body["error"]["code"]) == (400, -32602)


# ── El protocolo ────────────────────────────────────────────────────────────
async def test_headers_must_match(admin: Api) -> None:
    client = await connect(admin)
    call = {"name": "get_portfolio", "arguments": {}}
    for wrong in (
        {"Mcp_Method": "tools/list"},
        {"Mcp_Method": None},
        {"Mcp_Name": "get_finance"},
        {"Mcp_Name": None},
        {"Mcp_Name": "=?base64?%%%?="},
        {"MCP_Protocol_Version": "2025-11-25"},
        {"MCP_Protocol_Version": None},
    ):
        status, body = await client.post("tools/call", call, **wrong)
        assert (status, body["error"]["code"]) == (400, -32020), wrong
        assert body["id"] == 7
    encoded = "=?base64?Z2V0X3BvcnRmb2xpbw==?="
    assert (await client.post("tools/call", call, Mcp_Name=encoded))[0] == 200


async def test_unknown_version(admin: Api) -> None:
    client = await connect(admin)
    message = {
        "jsonrpc": "2.0",
        "id": "a",
        "method": "tools/list",
        "params": {
            "_meta": {
                f"{_META}/protocolVersion": "2031-01-01",
                f"{_META}/clientCapabilities": {},
            }
        },
    }
    headers = {
        "Authorization": f"Bearer {client.secret}",
        "MCP-Protocol-Version": "2031-01-01",
        "Mcp-Method": "tools/list",
    }
    response = await client.http.post("/mcp", json=message, headers=headers)
    assert response.status_code == 400
    error = response.json()["error"]
    assert error["code"] == -32022
    assert error["data"] == {"supported": list(SUPPORTED), "requested": "2031-01-01"}
    # También sin sobre: solo con la cabecera.
    status, body = await client.post("tools/list", version="2024-11-05")
    assert (status, body["error"]["code"]) == (400, -32022)


async def test_unknown_method(admin: Api) -> None:
    client = await connect(admin)
    status, body = await client.post("resources/list")
    assert (status, body["error"]["code"]) == (404, -32601)
    assert (await client.post("ping"))[0] == 404
    # Un cliente anterior entendería el 404 como que su sesión ha terminado.
    status, body = await client.post("resources/list", version="2025-11-25")
    assert (status, body["error"]["code"]) == (200, -32601)


async def test_older_clients(admin: Api) -> None:
    await sample(admin)
    client = await connect(admin)
    hello = {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "pruebas", "version": "1"},
    }
    status, body = await client.post(
        "initialize", hello, version="2025-06-18", MCP_Protocol_Version=None
    )
    result = body["result"]
    assert status == 200
    assert result["protocolVersion"] == "2025-06-18"
    assert result["serverInfo"]["name"] == "atalaya"
    assert result["capabilities"] == {"tools": {"listChanged": False}}

    response = await client.http.post(
        "/mcp",
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers={"Authorization": f"Bearer {client.secret}"},
    )
    assert (response.status_code, response.content) == (202, b"")

    assert (await client.post("ping", version="2025-06-18"))[1]["result"] == {}
    _, body = await client.post("tools/list", version="2025-06-18")
    assert set(body["result"]) == {"tools"}
    _, body = await client.post(
        "tools/call", {"name": "get_portfolio", "arguments": {}}, version="2025-06-18"
    )
    assert body["result"]["structuredContent"]["findings"]


async def test_only_post(admin: Api) -> None:
    """Un GET no puede recibir la página de la aplicación."""
    http = admin.anonymous().http
    for method in ("GET", "DELETE"):
        response = await http.request(method, "/mcp")
        assert response.status_code == 405
        assert response.headers["allow"] == "POST"


async def test_other_websites_are_refused(admin: Api) -> None:
    client = await connect(admin)
    for origin in ("https://otra.example", "null", "http://test.otra.example"):
        assert (await client.post("tools/list", Origin=origin))[0] == 403
    assert (await client.post("tools/list", Origin="http://test"))[0] == 200


async def test_limits(admin: Api) -> None:
    client = await connect(admin)
    big = {"name": "get_portfolio", "arguments": {"project": "x" * 70_000}}
    assert (await client.post("tools/call", big))[0] == 413
    for _ in range(600):
        try:
            admin.context.mcp_limiter.check(str(admin.me["id"]))
        except Exception:
            break
    assert (await client.post("tools/list"))[0] == 429


async def test_unexpected_failure_says_nothing(admin: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    async def broken(*_: Any) -> None:
        raise RuntimeError("detalle interno")

    monkeypatch.setattr("app.mcp.server.call_tool", broken)
    client = await connect(admin)
    status, body = await client.post("tools/call", {"name": "get_portfolio", "arguments": {}})
    assert status == 200
    assert body["error"]["code"] == -32603
    assert "interno" not in str(body)


@pytest.mark.parametrize(
    "raw, code",
    [
        (b"{", -32700),
        (b"\xff\xfe", -32700),
        (b"[" * 100_000, -32700),
        (b"[]", -32600),
        (b'"hola"', -32600),
    ],
)
def test_unreadable(raw: bytes, code: int) -> None:
    with pytest.raises(RpcError) as caught:
        parse(raw)
    assert caught.value.code == code


@pytest.mark.parametrize(
    "message",
    [
        {},
        {"jsonrpc": "1.0", "id": 1, "method": "ping"},
        {"jsonrpc": "2.0", "id": 1},
        {"jsonrpc": "2.0", "id": 1, "method": 5},
        {"jsonrpc": "2.0", "id": 1, "method": "ping", "params": []},
        {"jsonrpc": "2.0", "id": True, "method": "ping"},
        {"jsonrpc": "2.0", "id": None, "method": "ping"},
        {"jsonrpc": "2.0", "id": {"a": 1}, "method": "ping"},
    ],
)
def test_malformed(message: dict[str, Any]) -> None:
    with pytest.raises(RpcError) as caught:
        read_call(message, {})
    assert caught.value.code == -32600


def test_envelope_is_required() -> None:
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    with pytest.raises(RpcError) as caught:
        read_call(message, {"mcp-protocol-version": MODERN})
    assert caught.value.code == -32602
    assert "protocolVersion" in caught.value.message
    # Una respuesta no se espera, pero tampoco es un error; a un aviso no se le contesta.
    assert read_call({"jsonrpc": "2.0", "id": 1, "result": {}}, {}) is None
    note = {"jsonrpc": "2.0", "method": "notifications/cancelled"}
    found = read_call(note, {"mcp-protocol-version": MODERN})
    assert found is not None and found.is_notification


def test_negotiation() -> None:
    assert negotiate("2025-06-18") == "2025-06-18"
    assert negotiate("2024-11-05") == "2025-11-25"
    assert negotiate(None) == "2025-11-25"
    # Quien empieza con `initialize` no habla la revisión que lo ha retirado.
    assert negotiate(MODERN) == "2025-11-25"
