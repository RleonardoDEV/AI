"""Edición de proyectos y lo que se calcula a partir de ella."""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from tests.api import Api
from tests.factories import TODAY


def iso(days: int) -> str:
    return (TODAY + dt.timedelta(days=days)).isoformat()


async def sample(api: Api) -> str:
    """Proyecto pequeño: una tarea cerrada, una en curso, una bloqueada y un hito."""
    project = await api.project(start_date=iso(-40), target_end=iso(40))
    await api.post(
        f"/projects/{project}/resources",
        {"name": "Marta", "role": "Backend", "allocation_pct": 100},
        expect=201,
    )
    await api.task(
        project,
        "Análisis",
        key="A",
        owner="Marta",
        planned_start=iso(-40),
        planned_end=iso(-25),
        actual_start=iso(-40),
        actual_end=iso(-20),
        status="DONE",
        estimated_hours=80,
        actual_hours=96,
    )
    await api.task(
        project,
        "Desarrollo",
        key="B",
        owner="Marta",
        planned_start=iso(-24),
        planned_end=iso(10),
        status="IN_PROGRESS",
        progress_pct=50,
        estimated_hours=160,
        actual_hours=90,
        depends_on=["A"],
    )
    await api.task(
        project,
        "Integración",
        key="C",
        planned_start=iso(-10),
        planned_end=iso(5),
        status="BLOCKED",
        progress_pct=10,
        blocked_since=iso(-9),
        blocked_reason="Falta acceso al ERP",
        estimated_hours=60,
        depends_on=["A"],
    )
    await api.task(
        project, "Salida", key="M", milestone=True, planned_end=iso(20), depends_on=["B", "C"]
    )
    await api.post(
        f"/projects/{project}/budget",
        {
            "item": "Desarrollo",
            "category": "Personal",
            "planned_amount": 60000,
            "actual_amount": 31000,
        },
        expect=201,
    )
    return project


async def test_code_is_derived_from_the_name_and_unique(admin: Api) -> None:
    first = await admin.post("/projects", {"name": "Migración del ERP"}, expect=201)
    second = await admin.post("/projects", {"name": "Migración del ERP"}, expect=201)
    assert (first["code"], second["code"]) == ("MDE", "MDE2")
    await admin.post("/projects", {"name": "Otro", "code": "mde"}, expect=409)


async def test_project_must_be_archived_before_deleting(admin: Api) -> None:
    project = await admin.project()
    await admin.delete(f"/projects/{project}", expect=409)
    await admin.post(f"/projects/{project}/archive")
    assert await admin.get("/projects") == []
    assert len(await admin.get("/projects?archived=true")) == 1
    # Archivado es de solo lectura.
    await admin.post(f"/projects/{project}/tasks", {"title": "Tarde"}, expect=409)
    await admin.delete(f"/projects/{project}")
    await admin.get(f"/projects/{project}", expect=403)


async def test_status_changes_fill_in_the_dates_they_imply(admin: Api) -> None:
    project = await admin.project()
    task = await admin.task(project, "Diseño", planned_start=iso(-3), planned_end=iso(3))
    path = f"/projects/{project}/tasks/{task['id']}"

    started = await admin.patch(path, {"progress_pct": 30})
    assert (started["status"], started["actual_start"]) == ("IN_PROGRESS", iso(0))

    blocked = await admin.patch(path, {"status": "BLOCKED", "blocked_reason": "Sin acceso"})
    assert (blocked["blocked_since"], blocked["blocked_reason"]) == (iso(0), "Sin acceso")

    finished = await admin.patch(path, {"status": "DONE"})
    assert finished["actual_end"] == iso(0)
    assert finished["progress_pct"] == 100
    assert finished["blocked_since"] is None

    # Al reabrir no se inventa un avance: vuelve a ser desconocido.
    reopened = await admin.patch(path, {"status": "IN_PROGRESS"})
    assert (reopened["actual_end"], reopened["progress_pct"]) == (None, None)


async def test_dependencies_cannot_form_a_cycle(admin: Api) -> None:
    project = await admin.project()
    a = await admin.task(project, "A", key="A")
    await admin.task(project, "B", key="B", depends_on=["A"])
    await admin.task(project, "C", key="C", depends_on=["B"])
    path = f"/projects/{project}/tasks/{a['id']}"
    error = await admin.patch(path, {"depends_on": ["C"]}, expect=422)
    assert "ciclo" in error["detail"]
    await admin.patch(path, {"depends_on": ["A"]}, expect=422)
    await admin.patch(path, {"depends_on": ["Z"]}, expect=422)


async def test_deleting_a_task_releases_those_waiting_for_it(admin: Api) -> None:
    project = await admin.project()
    a = await admin.task(project, "A", key="A")
    await admin.task(project, "B", key="B", depends_on=["A"])
    await admin.delete(f"/projects/{project}/tasks/{a['id']}")
    [b] = await admin.get(f"/projects/{project}/tasks")
    assert b["depends_on"] == []


async def test_inverted_dates_are_rejected_with_a_readable_message(admin: Api) -> None:
    project = await admin.project()
    body = {"title": "X", "planned_start": iso(5), "planned_end": iso(1)}
    error = await admin.post(f"/projects/{project}/tasks", body, expect=422)
    assert error["detail"] == "La fecha de fin planificada es anterior a la de inicio."


async def test_bulk_edit_changes_only_what_is_sent(admin: Api) -> None:
    project = await admin.project()
    tasks = [await admin.task(project, f"T{i}", phase="Diseño") for i in range(3)]
    ids = [t["id"] for t in tasks[:2]]
    await admin.patch(f"/projects/{project}/tasks", {"ids": ids, "owner": "Marta"})
    current = await admin.get(f"/projects/{project}/tasks")
    assert [t["owner"] for t in current] == ["Marta", "Marta", None]
    assert {t["phase"] for t in current} == {"Diseño"}
    await admin.patch(f"/projects/{project}/tasks", {"ids": ids}, expect=422)


async def test_renaming_a_person_follows_them_through_their_tasks(admin: Api) -> None:
    project = await sample(admin)
    [person] = await admin.get(f"/projects/{project}/resources")
    await admin.patch(f"/projects/{project}/resources/{person['id']}", {"name": "Marta Ruiz"})
    owners = {t["owner"] for t in await admin.get(f"/projects/{project}/tasks")}
    assert owners == {"Marta Ruiz", None}


async def test_reopening_an_issue_is_counted(admin: Api) -> None:
    project = await admin.project()
    item = await admin.post(
        f"/projects/{project}/register", {"kind": "ISSUE", "title": "Error"}, expect=201
    )
    assert item["key"] == "I-1"
    path = f"/projects/{project}/register/{item['id']}"
    assert (await admin.patch(path, {"status": "RESOLVED"}))["closed_on"] == iso(0)
    reopened = await admin.patch(path, {"status": "OPEN"})
    assert (reopened["reopened"], reopened["closed_on"]) == (1, None)


async def test_overview_explains_every_number(admin: Api) -> None:
    project = await sample(admin)
    overview = await admin.get(f"/projects/{project}/overview")
    summary = overview["summary"]
    assert summary["tasks_blocked"] == 1
    # (80 + 80 + 6) de 300 horas.
    assert summary["progress_pct"] == pytest.approx(55.3, abs=0.1)
    assert overview["attention"][0]["title"] == "Integración"
    assert "Falta acceso al ERP" in overview["attention"][0]["detail"]
    for dimension in overview["health"]["dimensions"]:
        for reason in dimension["reasons"]:
            assert reason["evidence"]["citation"]
    cpi = next(k for k in overview["kpis"] if k["key"] == "cpi")
    inputs = {i["key"]: i["value"] for i in cpi["inputs"]}
    assert cpi["value"] == pytest.approx(inputs["ev"] / inputs["ac"])


async def test_schedule_finance_and_forecast_agree(admin: Api) -> None:
    project = await sample(admin)
    schedule = await admin.get(f"/projects/{project}/schedule")
    finance = await admin.get(f"/projects/{project}/finance")
    forecast = await admin.get(f"/projects/{project}/forecast")
    summary = await admin.get(f"/projects/{project}/summary")
    assert schedule["committed_finish"] == forecast["committed_end"] == iso(40)
    assert summary["projected_finish"] == schedule["projected_finish"]
    assert summary["delay_probability"] == forecast["delay_probability"]
    assert finance["bac"] == 60000
    assert finance["ev"] == pytest.approx(60000 * summary["progress_pct"] / 100, rel=0.01)
    points = sum(f["points"] for f in forecast["factors"])
    total = forecast["base_probability"] + points
    assert total == pytest.approx(forecast["delay_probability"], abs=0.35)


async def test_a_change_is_reflected_in_the_next_read(admin: Api) -> None:
    project = await sample(admin)
    before = await admin.get(f"/projects/{project}/summary")
    tasks = {t["key"]: t for t in await admin.get(f"/projects/{project}/tasks")}
    await admin.patch(f"/projects/{project}/tasks/{tasks['C']['id']}", {"status": "DONE"})
    after = await admin.get(f"/projects/{project}/summary")
    assert (before["tasks_blocked"], after["tasks_blocked"]) == (1, 0)
    assert after["progress_pct"] > before["progress_pct"]


async def test_whatif_does_not_touch_the_project(admin: Api) -> None:
    project = await sample(admin)
    before = await admin.get(f"/projects/{project}/schedule")
    change = {"kind": "delay_task", "task": "B", "workdays": 20}
    result = await admin.post(f"/projects/{project}/whatif", {"changes": [change]})
    assert result["scenario"]["projected_finish"] > result["baseline"]["projected_finish"]
    assert {m["key"] for m in result["moved"]} == {"B", "M"}
    assert await admin.get(f"/projects/{project}/schedule") == before
    error = await admin.post(
        f"/projects/{project}/whatif",
        {"changes": [{**change, "task": "NADA"}]},
        expect=422,
    )
    assert "no existe" in error["detail"]


async def test_team_load_spreads_pending_hours(admin: Api) -> None:
    project = await sample(admin)
    [marta] = await admin.get(f"/projects/{project}/team")
    assert marta["open_tasks"] == 1
    assert marta["remaining_hours"] == 80
    assert sum(w["hours"] for w in marta["weeks"]) == pytest.approx(80, abs=0.5)


async def test_empty_project_answers_unknown_instead_of_zero(admin: Api) -> None:
    project = await admin.project()
    overview = await admin.get(f"/projects/{project}/overview")
    assert overview["summary"]["health"] == "UNKNOWN"
    assert overview["summary"]["progress_pct"] is None
    assert await admin.get(f"/projects/{project}/finance") is None
    assert await admin.get(f"/projects/{project}/forecast") is None


async def test_a_plan_without_dates_does_not_make_them_up(admin: Api) -> None:
    project = await admin.project(target_end=iso(60))
    first = await admin.task(project, "Pedir ofertas", key="A")
    await admin.task(project, "Elegir proveedor", key="B", depends_on=["A"])
    await admin.task(project, "Contrato firmado", key="M", milestone=True)
    overview = await admin.get(f"/projects/{project}/overview")
    summary = overview["summary"]
    assert (summary["projected_finish"], summary["slip_days"]) == (None, None)
    assert summary["tasks_undated"] == 3
    # Sin fechas, dinero ni equipo no se puede decir que vaya bien.
    assert summary["health"] == "UNKNOWN"
    assert overview["attention"] == []
    assert [(m["planned"], m["projected"]) for m in overview["milestones"]] == [(None, None)]
    schedule = await admin.get(f"/projects/{project}/schedule")
    assert all(t["supposed"] for t in schedule["tasks"]) and schedule["critical_path"] == []
    assert await admin.get(f"/projects/{project}/forecast") is None
    assert await admin.get(f"/projects/{project}/finance") is None

    # En cuanto una tiene fechas ya se puede prever, y se dice cuántas faltan.
    await admin.patch(
        f"/projects/{project}/tasks/{first['id']}",
        {"planned_start": iso(4), "planned_end": iso(8)},
    )
    summary = (await admin.get(f"/projects/{project}/overview"))["summary"]
    # Viernes 1 de enero; la que va detrás se cuenta como un día: lunes 4.
    assert summary["projected_finish"] == iso(11) and summary["tasks_undated"] == 2
    assert await admin.get(f"/projects/{project}/forecast") is not None


async def test_custom_kpi_lifecycle(admin: Api) -> None:
    project = await sample(admin)
    body: dict[str, Any] = {
        "name": "Coste por hora ganada",
        "formula": "ac / earned_work",
        "unit": "currency",
        "direction": "down",
        "thresholds": {"yellow": 150, "orange": 200, "red": 250},
    }
    preview = await admin.post("/kpis/preview", {"kpi": body, "project_id": project})
    assert preview["value"] == pytest.approx(31000 / 166, rel=0.01)
    assert preview["status"] == "YELLOW"
    created = await admin.post("/kpis/custom", body, expect=201)
    values = await admin.get(f"/kpis/values?project_id={project}")
    assert next(v for v in values if v["key"] == created["key"])["value"] == preview["value"]

    typo = await admin.post("/kpis/custom", {**body, "formula": "ac / earned_wrk"}, expect=422)
    assert "earned_work" in typo["detail"]
    await admin.post("/kpis/custom", {**body, "formula": "__import__('os').getcwd()"}, expect=422)
    wrong_order = {**body, "thresholds": {"yellow": 250, "orange": 200, "red": 150}}
    await admin.post("/kpis/custom", wrong_order, expect=422)

    bruno = await admin.invite("Bruno")
    await bruno.delete(f"/kpis/custom/{created['id']}", expect=403)
    await admin.delete(f"/kpis/custom/{created['id']}")


async def test_portfolio_does_not_add_up_different_currencies(admin: Api) -> None:
    await sample(admin)
    one = await admin.get("/portfolio")
    assert one["has_single_currency"] is True
    assert next(k for k in one["kpis"] if k["key"] == "burn")["value"] is not None
    other = await admin.project("Expansión", currency="USD")
    await admin.post(
        f"/projects/{other}/budget", {"item": "Obra", "planned_amount": 1000}, expect=201
    )
    mixed = await admin.get("/portfolio")
    assert mixed["has_single_currency"] is False
    assert next(k for k in mixed["kpis"] if k["key"] == "burn")["value"] is None
