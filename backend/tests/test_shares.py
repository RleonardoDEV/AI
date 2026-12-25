"""Enlaces públicos a informes: qué enseñan, a quién y hasta cuándo."""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any

import httpx
import pytest
from sqlalchemy import select, update

from app.config import AppEnv
from app.models import AuditLog, ReportShare, utcnow
from app.observability.logging import configure_logging
from tests.api import Api
from tests.test_api_projects import sample
from tests.test_collaboration import share as give_access

GONE = "Este enlace ya no está disponible"


async def report_of(api: Api, *projects: str, **extra: Any) -> dict[str, Any]:
    body = {"template": "weekly", "project_ids": list(projects), "title": "Semana 52", **extra}
    created: dict[str, Any] = await api.post("/reports", body, expect=201)
    return created


async def link(api: Api, report: dict[str, Any], **body: Any) -> tuple[dict[str, Any], str]:
    created = await api.post(f"/reports/{report['id']}/shares", body, expect=201)
    return created["share"], created["url"].removeprefix("http://test")


async def open_link(api: Api, path: str, code: str | None = None) -> httpx.Response:
    """Como alguien de fuera, sin cuenta."""
    visitor = api.anonymous().http
    if code is None:
        return await visitor.get(path)
    return await visitor.post(path, data={"code": code})


async def test_anyone_with_the_link_reads_the_last_version(admin: Api) -> None:
    report = await report_of(admin, await sample(admin))
    share, path = await link(admin, report)
    assert (share["views"], share["has_code"], share["is_mine"]) == (0, False, True)
    page = await open_link(admin, path)
    assert page.status_code == 200 and "Semana 52" in page.text
    assert page.headers["content-type"] == "text/html; charset=utf-8"
    # Lo que se guarde después se ve sin mandar otro enlace.
    await admin.patch(f"/reports/{report['id']}", {"version": report["version"], "title": "Cierre"})
    assert "Cierre" in (await open_link(admin, path)).text
    [listed] = await admin.get("/shares", params={"report_id": report["id"]})
    assert (listed["views"], listed["report_title"]) == (2, "Cierre")
    assert listed["last_viewed_at"] is not None


async def test_the_page_gives_nothing_away(admin: Api) -> None:
    report = await report_of(admin, await sample(admin))
    _, path = await link(admin, report)
    headers = (await open_link(admin, path)).headers
    assert headers["referrer-policy"] == "no-referrer"
    assert "noindex" in headers["x-robots-tag"] and headers["cache-control"] == "no-store"
    policy = headers["content-security-policy"]
    assert "default-src 'none'" in policy and "frame-ancestors 'none'" in policy
    assert "script" not in policy
    async with admin.context.db.sessions() as db:
        [stored] = (await db.scalars(select(ReportShare))).all()
        entries = (
            await db.scalars(select(AuditLog).where(AuditLog.action == "report.shared"))
        ).all()
    secret = path.removeprefix("/s/")
    assert secret not in stored.token_hash
    assert [e.detail["days"] for e in entries] == [30] and secret not in str(entries[0].detail)


async def test_a_code_protects_a_forwarded_link(admin: Api) -> None:
    report = await report_of(admin, await sample(admin))
    share, path = await link(admin, report, code="girasol 7")
    assert share["has_code"] is True
    asked = await open_link(admin, path)
    assert asked.status_code == 200 and "pide un código" in asked.text
    # Sin el código no se sabe ni de qué va ni de quién es.
    assert "Semana 52" not in asked.text and "Acme" not in asked.text
    wrong = await open_link(admin, path, "girasol 8")
    assert wrong.status_code == 403 and 'aria-invalid="true"' in wrong.text
    right = await open_link(admin, path, " girasol 7 ")
    assert right.status_code == 200 and "Semana 52" in right.text
    # Acertar pone el contador a cero; insistir a ciegas, no.
    for _ in range(10):
        assert (await open_link(admin, path, "nada")).status_code == 403
    assert (await open_link(admin, path, "girasol 7")).status_code == 429
    [listed] = await admin.get("/shares")
    assert listed["views"] == 1
    short = {"code": "123"}
    await admin.post(f"/reports/{report['id']}/shares", short, expect=422)
    await admin.post(f"/reports/{report['id']}/shares", {"days": 365}, expect=422)


async def expire(api: Api) -> None:
    async with api.context.db.sessions() as db:
        past = utcnow() - dt.timedelta(minutes=1)
        await db.execute(update(ReportShare).values(expires_at=past))
        await db.commit()


async def test_a_link_can_stop_working(admin: Api) -> None:
    report = await report_of(admin, await sample(admin))
    share, revoked = await link(admin, report)
    await admin.delete(f"/shares/{share['id']}")
    await admin.delete(f"/shares/{share['id']}", expect=404)
    _, expired = await link(admin, report)
    await expire(admin)
    assert await admin.get("/shares") == []
    for path in (revoked, expired, "/s/inventado"):
        gone = await open_link(admin, path)
        assert gone.status_code == 404 and GONE in gone.text
    _, last = await link(admin, report)
    await admin.delete(f"/reports/{report['id']}")
    assert GONE in (await open_link(admin, last)).text


async def test_it_lasts_while_its_author_can_see_it(admin: Api) -> None:
    project = await sample(admin)
    lucas = await admin.invite("Lucas")
    await give_access(admin, project, lucas)
    report = await report_of(lucas, project)
    _, path = await link(lucas, report)
    assert (await open_link(admin, path)).status_code == 200
    await admin.delete(f"/projects/{project}/members/{lucas.me['id']}")
    assert GONE in (await open_link(admin, path)).text
    await give_access(admin, project, lucas)
    assert (await open_link(admin, path)).status_code == 200
    await admin.patch(f"/users/{lucas.me['id']}", {"is_active": False})
    assert GONE in (await open_link(admin, path)).text


async def test_who_can_share_and_who_can_cut_it(admin: Api) -> None:
    project = await sample(admin)
    lucas, eva = await admin.invite("Lucas"), await admin.invite("Eva")
    await give_access(admin, project, lucas)
    await give_access(admin, project, eva, "VIEWER")
    report = await report_of(admin, project)
    await eva.post(f"/reports/{report['id']}/shares", {}, expect=403)
    share, _ = await link(lucas, report)
    # Cada cual ve los suyos; administración, todos, para poder cortarlos.
    assert await eva.get("/shares") == []
    await eva.delete(f"/shares/{share['id']}", expect=404)
    [seen] = await admin.get("/shares")
    assert (seen["author"], seen["is_mine"]) == ("Lucas", False)
    await admin.delete(f"/shares/{share['id']}")


async def test_administration_can_turn_it_off(admin: Api) -> None:
    report = await report_of(admin, await sample(admin))
    _, path = await link(admin, report)
    changed = await admin.patch("/workspace", {"allow_sharing": False})
    assert changed["allow_sharing"] is False
    assert GONE in (await open_link(admin, path)).text
    refused = await admin.post(f"/reports/{report['id']}/shares", {}, expect=403)
    assert refused["code"] == "sharing"
    # Cambiar otro ajuste no vuelve a encenderlo.
    assert (await admin.patch("/workspace", {"currency": "USD"}))["allow_sharing"] is False
    await admin.patch("/workspace", {"allow_sharing": True})
    assert (await open_link(admin, path)).status_code == 200


async def test_there_is_a_limit_per_report(admin: Api) -> None:
    report = await report_of(admin, await sample(admin))
    for _ in range(10):
        await link(admin, report)
    await admin.post(f"/reports/{report['id']}/shares", {}, expect=409)


async def test_a_public_demo_does_not_publish(demo: Api) -> None:
    [report, *_] = await demo.get("/reports")
    _, path = await link(demo, report)
    assert "Datos de demostración" in (await open_link(demo, path)).text
    demo.context.settings.app_env = AppEnv.PRODUCTION
    refused = await demo.post(f"/reports/{report['id']}/shares", {}, expect=403)
    assert refused["code"] == "demo"


@pytest.mark.parametrize(
    ("path", "written"),
    [
        ("/s/abc-DEF_123", "/s/[redacted]"),
        ("/api/v1/calendar/atl_cal_x.ics", "/api/v1/calendar/[redacted]"),
        ("/api/v1/search?q=despido", "/api/v1/search"),
        ("/api/v1/projects", "/api/v1/projects"),
    ],
)
def test_the_server_log_never_keeps_a_link(
    path: str, written: str, caplog: pytest.LogCaptureFixture
) -> None:
    configure_logging()
    log = logging.getLogger("uvicorn.access")
    with caplog.at_level(logging.INFO, logger="uvicorn.access"):
        log.info('%s - "%s %s HTTP/%s" %d', "1.2.3.4:5", "GET", path, "1.1", 200)
    assert caplog.messages == [f'1.2.3.4:5 - "GET {written} HTTP/1.1" 200']
