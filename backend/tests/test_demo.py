"""Cartera de demostración: coherente, marcada como sintética y aislada."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest
from sqlalchemy import func, select, update

from app.auth.passwords import verify_password
from app.dev.demo.portfolio import STORIES
from app.dev.demo.seed import MAX_DEMOS, build_project, project_data, purge_demos
from app.dev.demo.story import Timeline
from app.models import Alert, Project, ProjectSnapshot, Task, Tenant, utcnow
from app.schemas.domain import TaskStatus
from app.services.maintenance import run_maintenance
from tests.api import Api
from tests.factories import TODAY


async def visit(api: Api) -> Api:
    other = api.anonymous()
    return other.use(await other.post("/auth/demo", {"client": "native"}, expect=201))


# ── Guion ───────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("story", STORIES, ids=lambda s: s.code)
@pytest.mark.parametrize("today", [TODAY, dt.date(2026, 3, 1), dt.date(2027, 8, 14)])
def test_story_is_consistent_on_any_day(story: Any, today: dt.date) -> None:
    """Nada ocurre en el futuro ni antes de tiempo, se abra cuando se abra."""
    timeline = Timeline(story, today)
    data = project_data(timeline, today)
    by_key = {t.task_id: t for t in data.tasks}
    for task in data.tasks:
        assert set(task.depends_on) <= by_key.keys()
        assert task.planned_start is not None and task.planned_end is not None
        assert task.planned_start <= task.planned_end
        if task.status is TaskStatus.DONE:
            assert task.actual_end is not None and task.actual_end <= today
            assert all(by_key[d].status is TaskStatus.DONE for d in task.depends_on)
        if task.actual_start is not None:
            assert task.actual_start <= today
    owners = {t.owner for t in data.tasks if t.owner}
    assert owners <= {r.resource for r in data.resources}
    raised = [r.identified_on for r in data.risks] + [r.raised_on for r in data.register or ()]
    assert all(day is not None and day <= today for day in raised)


def test_portfolio_tells_different_stories() -> None:
    health = {
        story.code: build_project(story, TODAY).snapshots[-1]["health"]["overall"]
        for story in STORIES
    }
    assert set(health.values()) >= {"GREEN", "YELLOW", "ORANGE"}


# ── Espacio de la visita ────────────────────────────────────────────────────
async def test_demo_opens_without_an_account(demo: Api) -> None:
    assert demo.me["workspace"]["is_demo"] is True
    portfolio = await demo.get("/portfolio")
    assert len(portfolio["projects"]) == len(STORIES)
    assert {p["health"] for p in portfolio["projects"]} == {"GREEN", "YELLOW", "ORANGE", "RED"}
    alerts = await demo.get("/alerts")
    assert {a["status"] for a in alerts} >= {"ACTIVE", "ACKNOWLEDGED"}
    assert all(a["message"] for a in alerts)
    async with demo.context.db.sessions() as db:
        assert (
            await db.scalar(
                select(func.count()).select_from(Project).where(Project.is_synthetic.is_(False))
            )
            == 0
        )


async def test_nobody_can_enter_as_the_people_of_the_demo(demo: Api) -> None:
    others = [u for u in await demo.get("/users") if u["id"] != demo.me["id"]]
    assert len(others) > 5
    assert not any(user["is_pending"] for user in others)
    # Su correo ni siquiera puede existir, y su contraseña no la da ninguna.
    credentials = {"email": others[0]["email"], "password": "!"}
    await demo.anonymous().post("/auth/login", credentials, expect=422)
    assert not verify_password("!", "!")


async def test_history_is_complete_and_trends_work(demo: Api) -> None:
    [portal] = [p for p in (await demo.get("/portfolio"))["projects"] if p["code"] == "PORTAL"]
    trends = await demo.get(f"/projects/{portal['id']}/trends")
    assert len(trends) >= 8
    assert trends[-1]["week"] == "hoy"
    values = [p["metrics"]["delay_probability"] for p in trends]
    # El proyecto que se tuerce acaba claramente peor de como empezó.
    assert values[-1] > values[0] + 20


async def test_new_projects_leave_the_history_of_the_portfolio_alone(demo: Api) -> None:
    async def measured() -> dict[str, Any]:
        return {k["key"]: k for k in await demo.get("/kpis/values")}

    trend = "¿Cómo ha evolucionado el coste final de la cartera?"
    before = await measured()
    for number in range(8):
        await demo.project(f"Nuevo {number}")
    after = await measured()
    assert len(before["eac"]["series"]) > 8
    for key in ("eac", "progress", "blocked", "allocation"):
        assert after[key]["series"][:-1] == before[key]["series"][:-1]
        assert after[key]["delta"] == before[key]["delta"]
    answer = await demo.post("/assistant/ask", {"question": trend})
    assert "y ahora 15." in answer.text


async def test_every_visit_gets_its_own_copy(anon: Api) -> None:
    first, second = await visit(anon), await visit(anon)
    [project, *_] = await first.get("/projects")
    await first.patch(f"/projects/{project['id']}", {"name": "Cambiado"})
    assert "Cambiado" not in {p["name"] for p in await second.get("/projects")}
    await second.get(f"/projects/{project['id']}", expect=403)


async def test_demo_does_not_touch_real_workspaces(admin: Api) -> None:
    project = await admin.project("Proyecto real")
    demo = await visit(admin)
    assert {p["id"] for p in await admin.get("/projects")} == {project}
    await demo.get(f"/projects/{project}", expect=403)
    assert (await admin.get("/config"))["needs_setup"] is False


async def test_demo_does_not_hide_the_initial_setup(demo: Api) -> None:
    assert (await demo.get("/config"))["needs_setup"] is True


async def test_demo_can_be_disabled(anon: Api) -> None:
    anon.context.settings = anon.context.settings.model_copy(update={"demo_enabled": False})
    denied = await anon.post("/auth/demo", {}, expect=403)
    assert denied["code"] == "demo_disabled"


async def test_expired_copies_are_deleted_with_their_data(admin: Api) -> None:
    await admin.project("Proyecto real")
    old, fresh = await visit(admin), await visit(admin)
    async with admin.context.db.sessions() as db:
        await db.execute(
            update(Tenant)
            .where(Tenant.id == uuid.UUID(old.me["workspace"]["id"]))
            .values(created_at=utcnow() - dt.timedelta(days=2))
        )
        await db.commit()
    await run_maintenance(admin.context)
    await old.get("/auth/me", expect=401)
    assert len(await fresh.get("/projects")) == len(STORIES)
    async with admin.context.db.sessions() as db:
        remaining = set(await db.scalars(select(Tenant.id)))
        for model in (Project, Task, ProjectSnapshot, Alert):
            assert set(await db.scalars(select(model.tenant_id).distinct())) <= remaining
        assert await db.scalar(select(func.count()).select_from(Project)) == 1 + len(STORIES)


async def test_number_of_live_copies_is_capped(anon: Api) -> None:
    async with anon.context.db.sessions() as db:
        for index in range(MAX_DEMOS + 3):
            created = utcnow() - dt.timedelta(minutes=index)
            db.add(Tenant(name=f"Copia {index}", is_demo=True, created_at=created))
        db.add(Tenant(name="Real", created_at=utcnow() - dt.timedelta(days=900)))
        await db.commit()
        assert await purge_demos(db) == 3
        names = set(await db.scalars(select(Tenant.name)))
    assert "Real" in names
    assert "Copia 0" in names
    assert f"Copia {MAX_DEMOS + 2}" not in names
