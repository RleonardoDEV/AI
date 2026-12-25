"""Objetivos: cuánto se avanza, quién los ve y qué pasa al empezar y al acabar."""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest

from app.intelligence.goals import (
    GoalState,
    KeyResult,
    Reading,
    Standing,
    assess,
    describe_goal,
    describe_result,
    elapsed_pct,
    value_at_start,
)
from app.intelligence.kpi.catalog import builtin_kpis
from app.schemas.domain import HealthStatus
from app.services.maintenance import run_maintenance
from tests.api import Api
from tests.factories import TODAY
from tests.test_api_projects import iso, sample
from tests.test_assistant import ask, texts
from tests.test_collaboration import clear, notices, share

KPIS = builtin_kpis()
GREEN, YELLOW, RED = HealthStatus.GREEN, HealthStatus.YELLOW, HealthStatus.RED
UNKNOWN = HealthStatus.UNKNOWN


def day(offset: int) -> dt.date:
    return TODAY + dt.timedelta(days=offset)


def noted(start: float, target: float, *log: tuple[int, float], **extra: Any) -> KeyResult:
    readings = tuple(Reading(on=day(on), value=value) for on, value in log)
    return KeyResult(
        id="kr1", name="Encuesta", unit="number", start=start, target=target, log=readings, **extra
    )


def standing(*results: KeyResult, span: tuple[int, int] = (-49, 50), **extra: Any) -> Standing:
    """A mitad del plazo, salvo que se diga otra cosa."""
    options = {"metrics": {}, "history": [], **extra}
    return assess(
        results,
        KPIS,
        options.pop("metrics"),
        options.pop("history"),
        starts_on=day(span[0]),
        ends_on=day(span[1]),
        today=TODAY,
        **options,
    )


def plain(text: str) -> str:
    """Sin los espacios de no separar, que no se ven al leer la prueba."""
    return text.replace("\u00a0", " ").replace("\u202f", " ")


# ── El motor ────────────────────────────────────────────────────────────────
def test_elapsed_counts_both_ends() -> None:
    assert elapsed_pct(day(-49), day(50), TODAY) == 50
    assert elapsed_pct(day(1), day(9), TODAY) == 0
    assert elapsed_pct(day(-9), day(-1), TODAY) == 100
    assert elapsed_pct(TODAY, day(9), TODAY) == 10


@pytest.mark.parametrize(
    ("start", "value", "target", "progress", "status"),
    [
        (0, 50, 100, 50, GREEN),
        (0, 41, 100, 41, GREEN),
        (0, 39, 100, 39, YELLOW),
        (0, 20, 100, 20, HealthStatus.ORANGE),
        (0, 10, 100, 10, RED),
        # Hacia abajo también cuenta desde donde se partía.
        (12, 6, 0, 50, GREEN),
        (12, 14, 0, 0, RED),
        (0, 130, 100, 100, GREEN),
        # Casi no es conseguido.
        (0, 99.9, 100, 99, GREEN),
    ],
)
def test_progress_against_the_calendar(
    start: float, value: float, target: float, progress: float, status: HealthStatus
) -> None:
    found = standing(noted(start, target, (-1, value)))
    assert found.state is GoalState.ACTIVE
    assert found.progress == pytest.approx(progress)
    assert found.expected == 50
    assert found.status is status
    assert found.results[0].is_met is (value >= target if target > start else value <= target)


def test_something_already_met_has_to_be_kept() -> None:
    """Si ya se cumplía al empezar, se exige desde el primer día."""
    on_time = KeyResult(
        id="kr1", name="A tiempo", unit="pct", kpi="on_time_delivery", start=95, target=90
    )
    kept = standing(on_time, metrics={"done_on_time": 92.0, "done_late": 8.0}).results[0]
    assert (kept.is_upkeep, kept.expected, kept.progress) == (True, 100, 100)
    lost = standing(on_time, metrics={"done_on_time": 88.0, "done_late": 12.0})
    assert lost.results[0].status is YELLOW
    assert lost.results[0].progress == pytest.approx(97.8, abs=0.1)
    text = plain(describe_result(lost.results[0], "EUR"))
    assert text == "A tiempo: 88 %, y hay que mantener como mínimo 90 %"
    assert "«A tiempo» ha empeorado" in describe_goal(lost, day(-49), day(50))


def test_a_goal_is_as_its_worst_result() -> None:
    good = noted(0, 100, (-1, 90))
    bad = replace_id(noted(0, 100, (-1, 5)), "kr2", "Otra cosa")
    found = standing(good, bad)
    assert found.status is RED
    assert found.progress == pytest.approx(47.5)
    assert found.holding_back is not None
    assert found.holding_back.result.name == "Otra cosa"
    text = plain(describe_goal(found, day(-49), day(50)))
    assert text == "Lleva un 47,5 % de avance. Lo frena «Otra cosa», 45 puntos por detrás."


def replace_id(result: KeyResult, identifier: str, name: str) -> KeyResult:
    return result.model_copy(update={"id": identifier, "name": name})


def test_before_it_starts_nothing_is_expected() -> None:
    found = standing(noted(0, 100), span=(5, 40))
    assert found.state is GoalState.UPCOMING
    assert (found.status, found.progress, found.expected) == (UNKNOWN, None, 0)
    assert found.holding_back is None and found.points == ()
    assert plain(describe_goal(found, day(5), day(40))) == "Empieza el 29 dic 2026."
    assert describe_result(found.results[0], "EUR") == "Encuesta: 0 ahora, y el objetivo es 100"


def test_the_final_value_is_what_counts_after_the_deadline() -> None:
    late = noted(0, 100, (-20, 60), (-1, 100))
    assert standing(late, span=(-60, -10)).state is GoalState.ENDED
    settled = late.model_copy(update={"final": 60.0})
    found = standing(settled, span=(-60, -10))
    assert (found.progress, found.expected) == (60, 100)
    closed = standing(settled, is_closed=True)
    assert (closed.state, closed.progress, closed.expected) == (GoalState.CLOSED, 60, 100)
    text = plain(describe_goal(closed, day(-49), day(50)))
    assert text == "Se cerró con un 60 % de avance: 0 resultados conseguidos de 1."


def test_measured_results_follow_the_history() -> None:
    """Lunes 2026-12-21 es la semana 52; el histórico guarda una foto por semana."""
    history = [
        ("2026-W49", {"earned_work": 40.0, "planned_work": 100.0}),
        ("2026-W51", {"earned_work": 60.0, "planned_work": 100.0}),
    ]
    kpi = KPIS["progress"]
    assert (
        value_at_start(
            kpi, {"earned_work": 70.0, "planned_work": 100.0}, history, dt.date(2026, 12, 3)
        )
        == 40
    )
    # Una foto de hace un mes no vale como punto de partida.
    assert (
        value_at_start(
            kpi, {"earned_work": 70.0, "planned_work": 100.0}, history, dt.date(2027, 1, 20)
        )
        == 70
    )
    result = KeyResult(id="kr1", name="Avance", unit="pct", kpi="progress", start=40, target=80)
    found = standing(
        result,
        span=(-24, 24),
        metrics={"earned_work": 70.0, "planned_work": 100.0},
        history=history,
    )
    assert [r.value for r in found.results[0].series] == [40, 60, 70]
    assert [round(p.progress) for p in found.points] == [0, 50, 75]
    assert found.points[-1].on == TODAY


def test_a_result_without_measure_is_unknown() -> None:
    """Borrar un KPI propio no puede poner el objetivo en rojo ni en cero."""
    gone = KeyResult(id="kr1", name="Mi KPI", unit="number", kpi="mio", start=0, target=10)
    found = standing(gone)
    assert (found.status, found.progress) == (UNKNOWN, None)
    assert "faltan datos" in describe_goal(found, day(-49), day(50))
    assert "sin datos todavía" in describe_result(found.results[0], "EUR")
    both = standing(gone, noted(0, 100, (-1, 60)))
    assert (both.status, both.progress) == (GREEN, 60)
    assert describe_goal(both, day(-49), day(50)).endswith("1 resultado sin datos.")


# ── La API ──────────────────────────────────────────────────────────────────
MANUAL = {"name": "Contratos renovados", "start": 2, "target": 6, "unit": "count"}


def body(*results: dict[str, Any], **extra: Any) -> dict[str, Any]:
    return {
        "name": "Entregar a tiempo",
        "starts_on": iso(-49),
        "ends_on": iso(50),
        "results": list(results) or [{"kpi": "progress", "target": 90}],
        **extra,
    }


async def make(api: Api, *results: dict[str, Any], **extra: Any) -> dict[str, Any]:
    created: dict[str, Any] = await api.post("/goals", body(*results, **extra), expect=201)
    return created


async def test_create_measures_from_today(admin: Api) -> None:
    project = await sample(admin)
    goal = await make(admin, {"kpi": "progress", "target": 90}, MANUAL, project_ids=[project])
    measured, manual = goal["results"]
    assert goal["owner"]["name"] == "Ada" and goal["can_edit"] is True
    assert [p["code"] for p in goal["projects"]] == ["PDC"] and not goal["is_portfolio"]
    assert (measured["name"], measured["unit"], measured["direction"]) == ("Avance", "pct", "up")
    # Sin histórico, se parte de donde está hoy.
    assert measured["start"] == measured["value"] and measured["progress"] == 0
    assert (manual["value"], manual["progress"], manual["kpi"]) == (2, 0, None)
    assert goal["status"] == "RED" and goal["expected"] == 50
    [listed] = await admin.get("/goals", params={"project_id": project})
    assert listed["id"] == goal["id"]
    assert await admin.get(f"/goals/{goal['id']}") == listed


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"ends_on": iso(-49)}, "posterior"),
        ({"ends_on": iso(3 * 366)}, "tres años"),
        ({"results": []}, None),
        ({"results": [{"kpi": "progress", "target": 90}] * 9}, None),
        ({"results": [{"kpi": "progress", "target": 90, "unit": "pct"}]}, "unidad"),
        ({"results": [{"name": "Ventas", "target": 9}]}, "parte"),
        ({"results": [{"target": 9, "start": 1}]}, "nombre"),
        ({"results": [{"name": "Ventas", "target": 9, "start": 9}]}, "igual"),
        ({"results": [{"kpi": "inventado", "target": 9}]}, "no existe"),
    ],
)
async def test_a_goal_needs_something_to_measure(
    admin: Api, changes: dict[str, Any], message: str | None
) -> None:
    await sample(admin)
    refused = await admin.post("/goals", {**body(), **changes}, expect=422)
    assert message is None or message in refused["detail"]


async def test_preview_does_not_save(admin: Api) -> None:
    await sample(admin)
    shown = await admin.post("/goals/preview", body({"kpi": "blocked", "target": 0}))
    assert shown["results"][0]["value"] == 1 and shown["is_portfolio"] is True
    assert await admin.get("/goals") == []


async def test_check_in(admin: Api) -> None:
    await sample(admin)
    goal = await make(admin, MANUAL, {"kpi": "progress", "target": 90})
    manual, measured = (r["id"] for r in goal["results"])
    path = f"/goals/{goal['id']}/check-in"
    await admin.post(path, {"values": [{"id": manual, "value": 3}], "on": iso(-7)})
    await admin.post(path, {"values": [{"id": manual, "value": 5}]})
    found = await admin.post(path, {"values": [{"id": manual, "value": 4}]})
    result = found["results"][0]
    # Anotar otra vez el mismo día corrige, no añade.
    assert (result["value"], result["progress"]) == (4, 50)
    await admin.post(path, {"values": [{"id": manual, "value": 4}], "on": iso(1)}, expect=422)
    await admin.post(path, {"values": [{"id": measured, "value": 4}]}, expect=422)
    await admin.post(path, {"values": [{"id": "abcd", "value": 4}]}, expect=404)


async def test_edit_keeps_what_was_measured(admin: Api) -> None:
    first = await sample(admin)
    other = await admin.project("Otro", code="OTRO")
    await admin.task(other, "Algo")
    goal = await make(admin, {"kpi": "blocked", "target": 0}, MANUAL, project_ids=[first])
    path = f"/goals/{goal['id']}"
    blocked, manual = goal["results"]
    await admin.post(f"{path}/check-in", {"values": [{"id": manual["id"], "value": 5}]})
    current = await admin.get(path)
    renamed = await admin.patch(
        path,
        {
            "version": current["version"],
            "name": "Otro nombre",
            "results": [
                {"id": manual["id"], "name": "Renovaciones", "start": 2, "target": 8},
                {"id": blocked["id"], "kpi": "blocked", "target": 0},
            ],
        },
    )
    kept = renamed["results"][0]
    assert (kept["id"], kept["name"], kept["value"], kept["unit"]) == (
        manual["id"],
        "Renovaciones",
        5,
        "count",
    )
    assert renamed["results"][1]["start"] == 1 and renamed["name"] == "Otro nombre"
    # Quien guarda sobre una versión vieja no pisa lo de otra persona.
    await admin.patch(path, {"version": goal["version"], "name": "Tarde"}, expect=409)
    # Con otros proyectos se parte de otro sitio.
    moved = await admin.patch(path, {"version": renamed["version"], "project_ids": [other]})
    assert moved["results"][1]["start"] == 0
    await admin.patch(path, {"version": moved["version"], "ends_on": iso(-60)}, expect=422)


async def test_close_and_reopen(admin: Api) -> None:
    project = await sample(admin)
    goal = await make(admin, {"kpi": "blocked", "target": 0}, project_ids=[project])
    path = f"/goals/{goal['id']}"
    closed = await admin.post(f"{path}/close")
    assert (closed["state"], closed["results"][0]["value"]) == ("closed", 1)
    # Desbloquearla después ya no lo cambia.
    [task] = [t for t in (await admin.get(f"/projects/{project}/tasks")) if t["key"] == "C"]
    await admin.patch(
        f"/projects/{project}/tasks/{task['id']}",
        {"status": "IN_PROGRESS"},
    )
    assert (await admin.get(path))["results"][0]["value"] == 1
    await admin.patch(path, {"version": closed["version"], "name": "Otro"}, expect=409)
    assert await admin.get("/goals") == []
    assert len(await admin.get("/goals", params={"closed": True})) == 1
    again = await admin.post(f"{path}/reopen")
    assert (again["state"], again["results"][0]["value"]) == ("active", 0)
    await admin.delete(path)
    await admin.get(path, expect=404)


# ── Quién lo ve ─────────────────────────────────────────────────────────────
async def test_only_who_sees_every_project_sees_the_goal(admin: Api) -> None:
    first = await sample(admin)
    second = await admin.project("Otro", code="OTRO")
    lucas = await admin.invite("Lucas")
    await share(admin, first, lucas)
    both = await make(admin, project_ids=[first, second], name="Los dos")
    everything = await make(admin, name="Toda la cartera")
    one = await make(admin, project_ids=[first], name="Uno")
    assert [g["name"] for g in await lucas.get("/goals")] == ["Uno"]
    for hidden in (both, everything):
        await lucas.get(f"/goals/{hidden['id']}", expect=404)
    # Verlo no es poder cambiarlo.
    seen = await lucas.get(f"/goals/{one['id']}")
    assert seen["can_edit"] is False
    await lucas.patch(f"/goals/{one['id']}", {"version": 1, "name": "Mío"}, expect=403)
    found = await lucas.get("/search", params={"q": "cartera"})
    assert all(r["kind"] != "goal" for r in found)
    # Ni montar uno con lo que no ve.
    await lucas.post("/goals", body(project_ids=[second]), expect=403)
    await lucas.post("/goals/preview", body(project_ids=[second]), expect=403)
    await lucas.post("/goals", body(), expect=422)
    mine = await make(lucas, project_ids=[first], name="De Lucas")
    assert mine["owner"]["name"] == "Lucas" and mine["can_edit"] is True
    viewer = await admin.invite("Eva", "VIEWER")
    await viewer.post("/goals", body(project_ids=[first]), expect=403)


async def test_the_owner_is_told_and_must_see_it(admin: Api) -> None:
    project = await sample(admin)
    lucas = await admin.invite("Lucas")
    owner = {"owner_id": lucas.me["id"], "project_ids": [project]}
    refused = await admin.post("/goals", body(**owner), expect=422)
    assert "Lucas no tiene acceso" in refused["detail"]
    await share(admin, project, lucas, "VIEWER")
    await clear(lucas)
    goal = await make(admin, **owner)
    [notice] = await notices(lucas)
    assert notice["title"] == "Ada te ha puesto al frente del objetivo «Entregar a tiempo»"
    assert notice["link"] == f"/goals/{goal['id']}" and notice["is_priority"] is True
    # Quien lo lleva puede cambiarlo, aunque en el proyecto solo mire.
    await lucas.patch(f"/goals/{goal['id']}", {"version": goal["version"], "name": "Vale"})


# ── Al empezar y al acabar ──────────────────────────────────────────────────
async def later(api: Api, offset: int) -> None:
    """El mantenimiento diario, otro día."""
    api.context.fixed_today = day(offset)
    await run_maintenance(api.context)


async def unblock(api: Api, project: str) -> None:
    [task] = [t for t in await api.get(f"/projects/{project}/tasks") if t["key"] == "C"]
    await api.patch(
        f"/projects/{project}/tasks/{task['id']}",
        {"status": "IN_PROGRESS"},
    )


async def test_the_start_is_fixed_the_day_it_begins(admin: Api) -> None:
    project = await sample(admin)
    result = {"kpi": "blocked", "target": 0}
    goal = await make(admin, result, project_ids=[project], starts_on=iso(3), ends_on=iso(30))
    path = f"/goals/{goal['id']}"
    assert goal["state"] == "upcoming" and goal["status"] == "UNKNOWN"
    assert goal["results"][0]["text"] == "Tareas bloqueadas: 1 ahora, y el objetivo es 0."
    await admin.post(f"{path}/close", expect=409)
    await later(admin, 3)
    started = await admin.get(path)
    assert (started["state"], started["results"][0]["start"]) == ("active", 1)
    # Desde aquí el punto de partida ya no se mueve con el KPI.
    await unblock(admin, project)
    reached = await admin.get(path)
    assert reached["results"][0]["start"] == 1 and reached["progress"] == 100


async def test_the_result_is_fixed_when_time_is_up(admin: Api) -> None:
    project = await sample(admin)
    lucas = await admin.invite("Lucas")
    await share(admin, project, lucas)
    goal = await make(
        admin,
        {"kpi": "blocked", "target": 0},
        project_ids=[project],
        owner_id=lucas.me["id"],
        ends_on=iso(5),
    )
    path = f"/goals/{goal['id']}"
    await clear(lucas)
    await later(admin, 5)
    assert (await admin.get(path))["state"] == "active"
    await later(admin, 6)
    await later(admin, 7)
    told = [n for n in await notices(lucas) if n["link"] == path]
    assert [n["title"] for n in told] == ["Ha terminado el plazo de «Entregar a tiempo»"]
    await unblock(admin, project)
    ended = await admin.get(path)
    assert (ended["state"], ended["results"][0]["value"]) == ("ended", 1)
    assert plain(ended["summary"]).startswith("Terminó su plazo con un 0 % de avance")
    # Con más plazo vuelve a estar vivo, desde el mismo punto de partida.
    longer = await admin.patch(path, {"version": ended["version"], "ends_on": iso(60)})
    assert (longer["state"], longer["results"][0]["value"]) == ("active", 0)
    assert longer["results"][0]["start"] == 1


# ── Dónde más aparecen ──────────────────────────────────────────────────────
async def test_the_assistant_tells_how_goals_are_going(admin: Api) -> None:
    project = await sample(admin)
    [none] = texts(await ask(admin, "¿Cómo van los objetivos?"))
    assert none == "No hay objetivos en marcha en Portal de clientes."
    await make(admin, {"kpi": "blocked", "target": 0}, project_ids=[project], name="Sin bloqueos")
    await make(admin, {**MANUAL, "start": 0}, starts_on=iso(4), name="Más adelante")
    told = [plain(t) for t in texts(await ask(admin, "¿Llegamos a los OKR del trimestre?"))]
    assert told == [
        "Hay 1 objetivo en marcha en Portal de clientes: 1 va por detrás.",
        "«Sin bloqueos»: lleva un 0 % de avance. Lo frena «Tareas bloqueadas», "
        "50 puntos por detrás.",
        "Tareas bloqueadas: 1, y el objetivo es 0 (partía de 1).",
        "«Más adelante»: empieza el 28 dic 2026.",
    ]
    # Preguntar por el objetivo de un KPI es otra cosa.
    answer = texts(await ask(admin, "¿Cuál es el objetivo del SPI?"))
    assert not any("Sin bloqueos" in t for t in answer)


async def test_reports_only_tell_goals_their_readers_may_see(admin: Api) -> None:
    first = await sample(admin)
    second = await admin.project("Otro", code="OTRO")

    async def told(**wanted: Any) -> list[str] | None:
        report = await admin.post("/reports", wanted, expect=201)
        found = [b for b in report["blocks"] if (b.get("recipe") or {}).get("topic") == "goals"]
        headings = [b["text"] for b in report["blocks"] if b["type"] == "heading"]
        assert ("Objetivos" in headings) is bool(found)
        return [i["text"] for i in found[0]["items"]] if found else None

    assert await told(template="portfolio") is None
    await make(admin, project_ids=[first], name="Del primero")
    await make(admin, project_ids=[first, second], name="De los dos")
    whole = " ".join(await told(template="portfolio") or [])
    assert "Del primero" in whole and "De los dos" in whole
    # Este informe lo abrirá quien quizá no ve el segundo proyecto.
    part = " ".join(await told(template="steering", project_ids=[first]) or [])
    assert "Del primero" in part and "De los dos" not in part
    assert await told(template="steering", project_ids=[second]) is None


async def test_goals_show_up_in_the_search(admin: Api) -> None:
    await sample(admin)
    goal = await make(admin, name="Entregar cuando prometemos")
    [found] = await admin.get("/search", params={"q": "prometemos"})
    assert (found["kind"], found["title"], found["link"]) == (
        "goal",
        "Entregar cuando prometemos",
        f"/goals/{goal['id']}",
    )


async def test_the_demo_has_goals_to_look_at(demo: Api) -> None:
    goals = await demo.get("/goals", params={"closed": True})
    assert [(g["state"], g["status"]) for g in goals] == [
        ("active", "RED"),
        ("active", "GREEN"),
        ("active", "GREEN"),
        ("upcoming", "UNKNOWN"),
        ("closed", "GREEN"),
    ]
    assert all(r["start"] is not None for g in goals for r in g["results"])
    assert all(len(g["points"]) > 5 for g in goals if g["state"] != "upcoming")
