"""Fotos semanales, alertas de tendencia y migraciones."""

from __future__ import annotations

import datetime as dt
import uuid
from pathlib import Path
from typing import Any

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Connection, select, update

from app.db import Database
from app.migrate import upgrade_database
from app.models import Alert, Base, Project, ProjectSnapshot
from app.services.maintenance import run_maintenance
from app.services.snapshots import iso_week
from tests.api import Api
from tests.factories import TODAY
from tests.test_api_projects import iso


async def blocked_project(api: Api, blocked: int) -> str:
    project = await api.project(target_end=iso(60))
    for i in range(6):
        extra: dict[str, Any] = {"planned_start": iso(-5), "planned_end": iso(20)}
        if i < blocked:
            extra |= {"status": "BLOCKED", "blocked_since": iso(-5)}
        await api.task(project, f"Tarea {i}", **extra)
    return project


async def add_history(api: Api, project: str, values: list[int]) -> None:
    """Semanas anteriores en las que las tareas bloqueadas iban creciendo."""
    async with api.context.db.sessions() as db:
        row = await db.get(Project, uuid.UUID(project))
        assert row is not None
        for weeks_ago, value in zip(range(len(values), 0, -1), values, strict=True):
            day = TODAY - dt.timedelta(weeks=weeks_ago)
            db.add(
                ProjectSnapshot(
                    tenant_id=row.tenant_id,
                    project_id=row.id,
                    iso_week=iso_week(day),
                    taken_on=day,
                    metrics={"tasks_blocked": value},
                    health={"overall": "YELLOW", "dimensions": {}},
                )
            )
        await db.commit()


async def test_weekly_snapshot_is_taken_once(admin: Api) -> None:
    project = await blocked_project(admin, 1)
    for _ in range(2):
        await run_maintenance(admin.context)
    async with admin.context.db.sessions() as db:
        [snapshot] = (await db.scalars(select(ProjectSnapshot))).all()
    assert snapshot.iso_week == "2026-W52"
    assert snapshot.metrics["tasks_blocked"] == 1
    # La semana en curso se enseña en vivo, no con la foto.
    assert [p["week"] for p in await admin.get(f"/projects/{project}/trends")] == ["hoy"]


async def test_sustained_worsening_raises_one_alert(admin: Api) -> None:
    project = await blocked_project(admin, 4)
    await add_history(admin, project, [1, 2, 3])
    for _ in range(3):
        await run_maintenance(admin.context)
    alerts = await admin.get("/alerts")
    [alert] = [a for a in alerts if a["rule_id"] == "blocked_tasks"]
    assert alert["severity"] == "WARNING"
    assert "de 1 a 4 en 3 semanas" in alert["message"]


async def test_alert_escalates_instead_of_duplicating(admin: Api) -> None:
    project = await blocked_project(admin, 4)
    await add_history(admin, project, [1, 2, 3])
    await run_maintenance(admin.context)
    [alert] = [a for a in await admin.get("/alerts") if a["rule_id"] == "blocked_tasks"]
    await admin.post(f"/alerts/{alert['id']}/acknowledge")

    tasks = [t for t in await admin.get(f"/projects/{project}/tasks") if t["status"] != "BLOCKED"]
    await admin.patch(
        f"/projects/{project}/tasks", {"ids": [t["id"] for t in tasks], "status": "BLOCKED"}
    )
    await run_maintenance(admin.context)
    [worse] = [a for a in await admin.get("/alerts") if a["rule_id"] == "blocked_tasks"]
    assert worse["id"] == alert["id"]
    # Reconocer un aviso no silencia que la situación empeore.
    assert (worse["severity"], worse["status"]) == ("CRITICAL", "ACTIVE")
    actions = [h["action"] for h in worse["history"]]
    assert actions == ["emitted", "acknowledged", "escalated"]


async def test_alert_closes_when_the_problem_goes_away(admin: Api) -> None:
    project = await blocked_project(admin, 4)
    await add_history(admin, project, [1, 2, 3])
    await run_maintenance(admin.context)
    ids = [t["id"] for t in await admin.get(f"/projects/{project}/tasks")]
    await admin.patch(f"/projects/{project}/tasks", {"ids": ids, "status": "IN_PROGRESS"})
    await run_maintenance(admin.context)
    assert [a for a in await admin.get("/alerts") if a["rule_id"] == "blocked_tasks"] == []


async def test_cooldown_avoids_repeating_the_same_alert(admin: Api) -> None:
    project = await blocked_project(admin, 4)
    await add_history(admin, project, [1, 2, 3])
    await run_maintenance(admin.context)
    async with admin.context.db.sessions() as db:
        # Como si se hubiera emitido el domingo, en la semana anterior.
        await db.execute(update(Alert).values(iso_week="2026-W51"))
        await db.commit()
    await run_maintenance(admin.context)
    async with admin.context.db.sessions() as db:
        rules = [a.rule_id for a in await db.scalars(select(Alert))]
    assert rules.count("blocked_tasks") == 1


async def test_muting_needs_a_reason_and_an_end(admin: Api) -> None:
    project = await blocked_project(admin, 4)
    await add_history(admin, project, [1, 2, 3])
    path = f"/projects/{project}/mutes"
    mute = {"rule_id": "blocked_tasks", "reason": "Parada prevista", "until": iso(14)}
    await admin.post(path, {**mute, "reason": ""}, expect=422)
    await admin.post(path, {**mute, "until": iso(0)}, expect=422)
    await admin.post(path, {**mute, "until": iso(400)}, expect=422)
    await admin.post(path, mute, expect=201)
    await run_maintenance(admin.context)
    assert [a for a in await admin.get("/alerts") if a["rule_id"] == "blocked_tasks"] == []

    # Lo que está en silencio se ve junto a las alertas, pero solo si se ve el proyecto.
    [silent] = await admin.get("/mutes")
    assert (silent["project_id"], silent["reason"]) == (project, "Parada prevista")
    bruno = await admin.invite("Bruno")
    assert await bruno.get("/mutes") == []


async def test_alerts_respect_project_access(admin: Api) -> None:
    project = await blocked_project(admin, 4)
    await add_history(admin, project, [1, 2, 3])
    await run_maintenance(admin.context)
    [alert, *_] = await admin.get("/alerts")
    bruno = await admin.invite("Bruno")
    assert await bruno.get("/alerts") == []
    await bruno.post(f"/alerts/{alert['id']}/acknowledge", expect=403)


def _differences(connection: Connection) -> list[Any]:
    context = MigrationContext.configure(connection, opts={"compare_type": True})
    return list(compare_metadata(context, Base.metadata))


async def test_migrations_produce_exactly_the_models(tmp_path: Path) -> None:
    database = Database(f"sqlite+aiosqlite:///{tmp_path}/migrated.db")
    await upgrade_database(database)
    # Volver a arrancar sobre una base ya migrada no hace nada.
    await upgrade_database(database)
    async with database.engine.connect() as connection:
        assert await connection.run_sync(_differences) == []
    await database.dispose()
