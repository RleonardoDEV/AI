"""Quién puede entrar y qué puede ver. Lo más caro de equivocar."""

from __future__ import annotations

import datetime as dt

import pytest
from sqlalchemy import select, update

from app.auth.sessions import device_name
from app.models import AuditLog, OneTimeKey, UserSession, utcnow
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
    assert admin.me["has_password"] is True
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


async def test_a_wrong_address_is_explained_in_spanish(admin: Api) -> None:
    person = {"email": "leo@localhost", "name": "Leo"}
    rejected = await admin.post("/users", person, expect=422)
    assert rejected["detail"] == "Escribe un correo válido, como nombre@empresa.com."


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


@pytest.mark.parametrize(
    ("agent", "client", "name"),
    [
        (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:146.0) Gecko/20100101 Firefox/146.0",
            "web",
            "Firefox en Windows",
        ),
        (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 (KHTML, like "
            "Gecko) Version/26.0 Safari/605.1.15",
            "web",
            "Safari en macOS",
        ),
        (
            "Mozilla/5.0 (iPhone; CPU iPhone OS 18_7 like Mac OS X) AppleWebKit/605.1.15 (KHTML, "
            "like Gecko) CriOS/146.0 Mobile/15E148 Safari/604.1",
            "web",
            "Chrome en iPhone",
        ),
        (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/146.0.0.0 Safari/537.36 Edg/146.0.0.0",
            "web",
            "Edge en Windows",
        ),
        (
            "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/605.1.15 (KHTML, like Gecko)",
            "native",
            "Aplicación en Linux",
        ),
        ("curl/8.5.0", "web", None),
    ],
)
def test_a_session_says_where_it_was_opened(agent: str, client: str, name: str | None) -> None:
    assert device_name(agent, client=client) == name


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


@pytest.mark.parametrize("path", ["/kpis/values", "/goals", "/reports", "/routines"])
async def test_filtering_by_a_project_out_of_reach_is_not_an_empty_list(
    admin: Api, path: str
) -> None:
    """Una lista vacía daría a entender que no hay nada, y lo que no hay es acceso."""
    project = await admin.project()
    member = await admin.invite("Leo")
    await admin.get(path, params={"project_id": project})
    denied = await member.get(path, params={"project_id": project}, expect=403)
    assert denied["code"] == "project_denied"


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


async def test_a_code_opens_the_same_account_on_another_device(admin: Api) -> None:
    made = await admin.post("/auth/device-code", expect=201)
    assert len(made["code"]) == 9
    phone = admin.anonymous()
    # Se escribe como salga: en minúsculas, sin el guion, con espacios.
    typed = f" {made['code'].lower().replace('-', ' ')} "
    session = await phone.post("/auth/device-code/redeem", {"code": typed, "client": "native"})
    phone.use(session)
    assert (await phone.get("/auth/me"))["id"] == admin.me["id"]
    # Una vez.
    await admin.anonymous().post("/auth/device-code/redeem", {"code": made["code"]}, expect=401)


async def test_device_codes_expire_and_only_the_last_one_works(admin: Api) -> None:
    first = await admin.post("/auth/device-code", expect=201)
    second = await admin.post("/auth/device-code", expect=201)
    other = admin.anonymous()
    await other.post("/auth/device-code/redeem", {"code": first["code"]}, expect=401)
    async with admin.context.db.sessions() as db:
        await db.execute(update(OneTimeKey).values(expires_at=utcnow() - dt.timedelta(seconds=1)))
        await db.commit()
    await other.post("/auth/device-code/redeem", {"code": second["code"]}, expect=401)


async def test_device_codes_need_a_session_and_an_active_account(admin: Api) -> None:
    await admin.anonymous().post("/auth/device-code", expect=401)
    leo = await admin.invite("Leo")
    made = await leo.post("/auth/device-code", expect=201)
    await admin.patch(f"/users/{leo.me['id']}", {"is_active": False})
    await leo.anonymous().post("/auth/device-code/redeem", {"code": made["code"]}, expect=401)


async def test_guessing_device_codes_is_limited(admin: Api) -> None:
    guest = admin.anonymous()
    for _ in range(10):
        await guest.post("/auth/device-code/redeem", {"code": "2222-2222"}, expect=401)
    made = await admin.post("/auth/device-code", expect=201)
    await guest.post("/auth/device-code/redeem", {"code": made["code"]}, expect=429)


async def test_an_office_behind_one_address_can_sign_in(admin: Api) -> None:
    body = {"email": "ada@example.com", "password": PASSWORD, "client": "native"}
    for _ in range(15):
        await admin.anonymous().post("/auth/login", body)
