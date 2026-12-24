"""Quién puede entrar y qué puede ver. Lo más caro de equivocar."""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import select, update

from app.models import AuditLog, UserSession
from tests.api import PASSWORD, Api

EVERY_READ = (
    "",
    "/overview",
    "/schedule",
    "/finance",
    "/forecast",
    "/team",
    "/trends",
    "/summary",
    "/tasks",
    "/risks",
    "/register",
    "/resources",
    "/budget",
    "/members",
    "/mutes",
)


async def test_first_run_creates_the_workspace_only_once(anon: Api) -> None:
    assert (await anon.get("/config"))["needs_setup"] is True
    admin = await anon.anonymous().setup()
    assert admin.me["is_admin"] is True
    assert (await anon.get("/config"))["needs_setup"] is False
    body = {"workspace": "Otra", "name": "Eve", "email": "eve@example.com", "password": PASSWORD}
    await anon.post("/auth/setup", body, expect=409)


async def test_setup_outside_local_needs_the_code_from_the_server_log(anon: Api) -> None:
    anon.context.setup_code = "abcd1234"
    assert (await anon.get("/config"))["needs_setup_code"] is True
    body = {"workspace": "X", "name": "Eve", "email": "eve@example.com", "password": PASSWORD}
    await anon.post("/auth/setup", body, expect=403)
    await anon.post("/auth/setup", {**body, "setup_code": "ABCD1234"}, expect=403)
    await anon.post("/auth/setup", {**body, "setup_code": "abcd1234"}, expect=201)


async def test_login_does_not_reveal_whether_the_account_exists(admin: Api) -> None:
    visitor = admin.anonymous()
    wrong = await visitor.post(
        "/auth/login", {"email": "ada@example.com", "password": "x"}, expect=401
    )
    unknown = await visitor.post(
        "/auth/login", {"email": "nadie@example.com", "password": "x"}, expect=401
    )
    assert wrong == unknown


async def test_too_many_attempts_are_rejected(admin: Api) -> None:
    visitor = admin.anonymous()
    credentials = {"email": "ada@example.com", "password": "mala"}
    for _ in range(10):
        await visitor.post("/auth/login", credentials, expect=401)
    # Bloqueada incluso con la contraseña buena.
    await visitor.post("/auth/login", {**credentials, "password": PASSWORD}, expect=429)


async def test_web_session_uses_a_cookie_that_scripts_cannot_read(admin: Api) -> None:
    browser = admin.anonymous()
    response = await browser.http.post(
        "/api/v1/auth/login", json={"email": "ada@example.com", "password": PASSWORD}
    )
    assert response.json()["token"] is None
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie
    assert "samesite=lax" in cookie
    assert (await browser.get("/auth/me"))["name"] == "Ada"


async def test_cookie_writes_need_the_header_only_the_app_sends(admin: Api) -> None:
    browser = admin.anonymous()
    await browser.http.post(
        "/api/v1/auth/login", json={"email": "ada@example.com", "password": PASSWORD}
    )
    # Un formulario de otra web llevaría la cookie, pero no la cabecera.
    rejected = await browser.post("/projects", {"name": "Ajeno"}, expect=403)
    assert rejected["code"] == "csrf"
    browser.http.headers["x-atalaya-client"] = "web"
    await browser.post("/projects", {"name": "Propio"}, expect=201)


async def test_logout_kills_the_token_at_once(admin: Api) -> None:
    await admin.post("/auth/logout")
    await admin.get("/auth/me", expect=401)


async def test_expired_session_is_rejected(admin: Api) -> None:
    async with admin.context.db.sessions() as db:
        past = dt.datetime(2020, 1, 1, tzinfo=dt.UTC)
        await db.execute(update(UserSession).values(expires_at=past))
        await db.commit()
    await admin.get("/auth/me", expect=401)


async def test_the_database_never_stores_a_usable_token(admin: Api) -> None:
    token = admin.http.headers["authorization"].removeprefix("Bearer ")
    async with admin.context.db.sessions() as db:
        stored = (await db.scalars(select(UserSession.token_hash))).all()
    assert stored
    assert token not in stored


async def test_deactivated_person_loses_access_immediately(admin: Api) -> None:
    bruno = await admin.invite("Bruno")
    await bruno.get("/auth/me")
    await admin.patch(f"/users/{bruno.me['id']}", {"is_active": False})
    await bruno.get("/auth/me", expect=401)


async def test_changing_password_closes_other_devices(admin: Api) -> None:
    other = admin.anonymous()
    login = {"email": "ada@example.com", "password": PASSWORD, "client": "native"}
    other.use(await other.post("/auth/login", login))
    await admin.post("/auth/password", {"current": PASSWORD, "new": "otra contraseña larga"})
    await admin.get("/auth/me")
    await other.get("/auth/me", expect=401)


async def test_invitation_works_once(admin: Api) -> None:
    body = {"name": "Bruno", "email": "bruno@example.com"}
    token = (await admin.post("/users", body, expect=201))["token"]
    visitor = admin.anonymous()
    assert (await visitor.get(f"/auth/invitations/{token}"))["workspace"] == "Acme"
    await visitor.post("/auth/invitations/accept", {"token": token, "password": PASSWORD})
    await visitor.post(
        "/auth/invitations/accept", {"token": token, "password": PASSWORD}, expect=404
    )


async def test_workspace_cannot_be_left_without_administrators(admin: Api) -> None:
    await admin.patch(f"/users/{admin.me['id']}", {"role": "VIEWER"}, expect=422)
    await admin.patch(f"/users/{admin.me['id']}", {"is_active": False}, expect=422)


@pytest.mark.parametrize("path", EVERY_READ)
async def test_nobody_reads_a_project_that_is_not_theirs(admin: Api, path: str) -> None:
    project = await admin.project()
    bruno = await admin.invite("Bruno")
    denied = await bruno.get(f"/projects/{project}{path}", expect=403)
    missing = await bruno.get(f"/projects/00000000-0000-0000-0000-000000000000{path}", expect=403)
    # La respuesta no permite distinguir "no existe" de "no es tuyo".
    assert denied == missing


async def test_lists_only_contain_visible_projects(admin: Api) -> None:
    await admin.project("Secreto")
    bruno = await admin.invite("Bruno")
    mine = await bruno.project("Mío")
    assert [p["id"] for p in await bruno.get("/projects")] == [mine]
    assert [p["id"] for p in (await bruno.get("/portfolio"))["projects"]] == [mine]
    assert len(await admin.get("/projects")) == 2


async def test_sharing_grants_and_revokes(admin: Api) -> None:
    project = await admin.project()
    bruno = await admin.invite("Bruno")
    member = f"/projects/{project}/members/{bruno.me['id']}"

    await admin.put(member, {"role": "VIEWER"})
    assert (await bruno.get(f"/projects/{project}"))["can_edit"] is False
    await bruno.post(f"/projects/{project}/tasks", {"title": "No"}, expect=403)

    await admin.put(member, {"role": "EDITOR"})
    await bruno.task(project, "Sí")
    # Editar no da derecho a compartir ni a archivar.
    await bruno.post(f"/projects/{project}/archive", expect=403)

    await admin.delete(member)
    await bruno.get(f"/projects/{project}", expect=403)


async def test_read_only_accounts_cannot_write(admin: Api) -> None:
    project = await admin.project()
    vera = await admin.invite("Vera", role="VIEWER")
    # Aunque alguien le dé permiso de edición en el proyecto.
    await admin.put(f"/projects/{project}/members/{vera.me['id']}", {"role": "EDITOR"})
    await vera.get(f"/projects/{project}")
    await vera.post("/projects", {"name": "No"}, expect=403)
    await vera.post(f"/projects/{project}/tasks", {"title": "No"}, expect=403)


async def test_items_of_another_project_are_out_of_reach(admin: Api) -> None:
    """Tener permiso en un proyecto no abre las tareas de otro por su id."""
    secret = await admin.project("Secreto")
    task = await admin.task(secret, "Fusión")
    bruno = await admin.invite("Bruno")
    mine = await bruno.project("Mío")
    await bruno.patch(f"/projects/{mine}/tasks/{task['id']}", {"title": "Mía"}, expect=404)
    await bruno.delete(f"/projects/{mine}/tasks/{task['id']}", expect=404)
    await bruno.patch(
        f"/projects/{mine}/tasks", {"ids": [task["id"]], "status": "DONE"}, expect=200
    )
    [unchanged] = await admin.get(f"/projects/{secret}/tasks")
    assert unchanged["title"] == "Fusión"
    assert unchanged["status"] == "NOT_STARTED"


async def test_only_administrators_manage_people_and_settings(admin: Api) -> None:
    bruno = await admin.invite("Bruno")
    await bruno.get("/users", expect=403)
    await bruno.get("/activity", expect=403)
    await bruno.patch("/workspace", {"name": "Mío"}, expect=403)
    await bruno.post("/users", {"name": "Eva", "email": "eva@example.com"}, expect=403)


async def test_audit_records_actions_without_content(admin: Api) -> None:
    project = await admin.project()
    await admin.task(project, "Plan confidencial de adquisición")
    activity = await admin.get("/activity")
    assert activity[0]["action"] == "task.created"
    assert activity[0]["user"] == "Ada"
    async with admin.context.db.sessions() as db:
        details = [str(d) for d in await db.scalars(select(AuditLog.detail))]
    assert not any("confidencial" in d for d in details)


async def test_validation_errors_do_not_echo_the_password(admin: Api) -> None:
    response = await admin.anonymous().http.post(
        "/api/v1/auth/login", json={"email": "no-es-un-correo", "password": "secreta-123"}
    )
    assert response.status_code == 422
    assert "secreta-123" not in response.text
