"""Cliente de pruebas de la API."""

from __future__ import annotations

from typing import Any

import httpx

from app.context import AppContext

PASSWORD = "una contraseña larga"


class Api:
    """Habla con la API como una persona concreta, igual que la app nativa."""

    def __init__(self, transport: httpx.ASGITransport, context: AppContext) -> None:
        self.context = context
        self._transport = transport
        self.http = httpx.AsyncClient(transport=transport, base_url="http://test")
        self.me: dict[str, Any] = {}

    async def call(self, method: str, path: str, *, expect: int, **kwargs: Any) -> Any:
        response = await self.http.request(method, f"/api/v1{path}", **kwargs)
        assert response.status_code == expect, (response.status_code, response.text[:600])
        is_json = response.headers.get("content-type", "").startswith("application/json")
        return response.json() if is_json else response

    async def get(self, path: str, *, expect: int = 200, **kwargs: Any) -> Any:
        return await self.call("GET", path, expect=expect, **kwargs)

    async def post(self, path: str, body: Any = None, *, expect: int = 200) -> Any:
        return await self.call("POST", path, expect=expect, json=body or {})

    async def put(self, path: str, body: Any, *, expect: int = 200) -> Any:
        return await self.call("PUT", path, expect=expect, json=body)

    async def patch(self, path: str, body: Any, *, expect: int = 200) -> Any:
        return await self.call("PATCH", path, expect=expect, json=body)

    async def delete(self, path: str, *, expect: int = 200) -> Any:
        return await self.call("DELETE", path, expect=expect)

    def anonymous(self) -> Api:
        return Api(self._transport, self.context)

    def use(self, session: dict[str, Any]) -> Api:
        self.me = session["me"]
        self.http.headers["authorization"] = f"Bearer {session['token']}"
        return self

    async def setup(self) -> Api:
        body = {
            "workspace": "Acme",
            "name": "Ada",
            "email": "ada@example.com",
            "password": PASSWORD,
            "client": "native",
        }
        return self.use(await self.post("/auth/setup", body, expect=201))

    async def invite(self, name: str, role: str = "MEMBER") -> Api:
        """Da de alta a otra persona del espacio y devuelve su cliente."""
        body = {"name": name, "email": f"{name.lower()}@example.com", "role": role}
        invited = await self.post("/users", body, expect=201)
        other = self.anonymous()
        accepted = await other.post(
            "/auth/invitations/accept",
            {"token": invited["token"], "password": PASSWORD, "client": "native"},
        )
        return other.use(accepted)

    async def project(self, name: str = "Portal de clientes", **extra: Any) -> str:
        created = await self.post("/projects", {"name": name, **extra}, expect=201)
        return str(created["id"])

    async def task(self, project_id: str, title: str, **extra: Any) -> dict[str, Any]:
        task: dict[str, Any] = await self.post(
            f"/projects/{project_id}/tasks", {"title": title, **extra}, expect=201
        )
        return task
