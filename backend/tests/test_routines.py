"""Rutinas: cuándo tocan, qué miran, qué hacen y con qué permisos."""

from __future__ import annotations

import datetime as dt
import uuid
from dataclasses import replace
from typing import Any, Literal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, update

from app import formatting as fmt
from app.assistant.routine_words import is_unsupported, read_routine
from app.intelligence.analysis import analyze
from app.intelligence.kpi.catalog import builtin_kpis
from app.intelligence.routines import (
    describe_action,
    describe_trigger,
    find_matches,
    next_moment,
    summary_of,
)
from app.intelligence.schedule.calendar import WorkCalendar
from app.models import AppUser, AuditLog, Routine, RoutineRun, UserRole, utcnow
from app.reports.templates import report_templates
from app.schemas.domain import (
    HealthStatus,
    RegisterKind,
    RegisterRow,
    RegisterStatus,
    TaskRow,
    TaskStatus,
)
from app.schemas.routines import (
    CalendarTrigger,
    HealthTrigger,
    ItemTrigger,
    KpiTrigger,
    RoutineIn,
)
from app.services import routine_runs
from app.services.routine_runs import run_due_routines
from app.services.routines import routine_templates
from tests.api import Api
from tests.factories import TODAY, project
from tests.factories import task as row
from tests.llm import answer, call, tools
from tests.test_api_projects import iso, sample
from tests.test_assistant import ask, final, propose, use
from tests.test_collaboration import notices, share

MADRID = ZoneInfo("Europe/Madrid")
KPIS = builtin_kpis()


def day(offset: int) -> dt.date:
    return TODAY + dt.timedelta(days=offset)


def task(key: str, start: int = -9, end: int = 9, **extra: Any) -> TaskRow:
    return row(key, day(start), day(end), title=key, **extra)


WEEKLY = {"kind": "calendar", "every": "week", "weekday": 0, "at": "08:00"}
TELL_ME = {"kind": "notify", "to": "me", "message": "Revisar los riesgos"}


# ── Cuándo toca ─────────────────────────────────────────────────────────────
def _next(after: str, holidays: tuple[str, ...] = (), **trigger: Any) -> str:
    calendar = WorkCalendar(frozenset(dt.date.fromisoformat(h) for h in holidays))
    moment = dt.datetime.fromisoformat(after).replace(tzinfo=MADRID)
    found = next_moment(CalendarTrigger(**trigger), moment, MADRID, calendar)
    assert found.tzinfo is dt.UTC
    return found.astimezone(MADRID).strftime("%Y-%m-%d %H:%M")


@pytest.mark.parametrize(
    ("after", "trigger", "expected"),
    [
        # 24 de diciembre de 2026, jueves.
        ("2026-12-24T07:59", {"every": "day", "at": "08:00"}, "2026-12-24 08:00"),
        ("2026-12-24T08:00", {"every": "day", "at": "08:00"}, "2026-12-25 08:00"),
        ("2026-12-25T09:00", {"every": "day", "at": "08:00"}, "2026-12-28 08:00"),
        ("2026-12-24T12:00", {"every": "week", "weekday": 0}, "2026-12-28 08:00"),
        ("2026-12-28T09:00", {"every": "week", "weekday": 0}, "2027-01-04 08:00"),
        ("2026-12-24T12:00", {"every": "month", "day": 1}, "2027-01-01 08:00"),
        ("2026-12-24T12:00", {"every": "month", "day": 28, "at": "17:30"}, "2026-12-28 17:30"),
        ("2026-12-24T12:00", {"every": "month", "day": 0}, "2026-12-31 08:00"),
        # Enero de 2027 acaba en domingo: el último laborable es el viernes 29.
        ("2027-01-02T12:00", {"every": "month", "day": 0}, "2027-01-29 08:00"),
    ],
)
def test_next_moment(after: str, trigger: dict[str, Any], expected: str) -> None:
    assert _next(after, **trigger) == expected


def test_holidays_are_not_workdays() -> None:
    assert _next("2026-12-24T09:00", ("2026-12-25",), every="day") == "2026-12-28 08:00"
    assert _next("2026-12-24T09:00", ("2026-12-31",), every="month", day=0) == "2026-12-30 08:00"


def test_local_time_survives_the_clock_change() -> None:
    # El 28 de marzo de 2027 se adelanta la hora en España.
    before = _next("2027-03-22T09:00", every="week", weekday=4, at="08:00")
    after = _next("2027-03-26T09:00", every="week", weekday=4, at="08:00")
    assert (before, after) == ("2027-03-26 08:00", "2027-04-02 08:00")


# ── Qué cumple la condición ─────────────────────────────────────────────────
def _found(trigger: ItemTrigger | HealthTrigger | KpiTrigger, *rows: Any, **more: Any) -> list[str]:
    data = project(rows, **more)
    analysis = analyze(data, seed_name="rutinas", iterations=50)
    return [f"{m.title} {m.detail}" for m in find_matches(trigger, analysis, KPIS, "EUR")]


def test_blocked_and_late_tasks() -> None:
    rows = (
        task("A", start=-20, end=5, status=TaskStatus.BLOCKED, blocked_since=day(-9)),
        task("B", start=-20, end=5, status=TaskStatus.BLOCKED, blocked_since=day(-2)),
        task("C", start=-20, end=-4, status=TaskStatus.IN_PROGRESS),
        task("D", start=-20, end=0, status=TaskStatus.IN_PROGRESS),
        task("E", start=1, end=2),
        task("F", start=-9, end=-8, status=TaskStatus.DONE, actual_end=day(-8)),
    )
    assert _found(ItemTrigger(kind="blocked", days=3), *rows) == ["A lleva 9 días bloqueada"]
    assert len(_found(ItemTrigger(kind="blocked", days=0), *rows)) == 2
    assert _found(ItemTrigger(kind="overdue", days=1), *rows) == ["C venció hace 4 días"]
    due = _found(ItemTrigger(kind="due", days=2), *rows)
    assert due[0] == "D vence hoy" and due[1].startswith("E vence el 26")


def test_undecided() -> None:
    def entry(key: str, due: int | None, status: RegisterStatus = RegisterStatus.OPEN) -> Any:
        return RegisterRow(
            item_id=key,
            kind=RegisterKind.DECISION,
            title=key,
            status=status,
            raised_on=day(-30),
            due_date=None if due is None else day(due),
        )

    register = (entry("D-1", -1), entry("D-2", 0), entry("D-3", None))
    closed = entry("D-4", -9, RegisterStatus.RESOLVED)
    found = _found(ItemTrigger(kind="undecided", days=1), task("A"), register=(*register, closed))
    assert found == ["D-1 debía estar tomada hace 1 día"]


def test_kpi() -> None:
    hours = {"estimated_hours": 40.0, "actual_hours": 10.0, "progress_pct": 20.0}
    late = [task(k, start=-30, end=-15, status=TaskStatus.IN_PROGRESS, **hours) for k in "ABC"]
    name = KPIS["progress"].name
    [text] = _found(KpiTrigger(kpi="progress", op="below", value=50), *late)
    assert f"tiene {name} en 20{fmt.NBSP}%, por debajo de 50{fmt.NBSP}%" in text
    assert _found(KpiTrigger(kpi="progress", op="above", value=50), *late) == []
    # Sin presupuesto no hay coste previsto: no se sabe si lo ha cruzado.
    assert _found(KpiTrigger(kpi="eac", op="above", value=1), *late) == []
    assert _found(KpiTrigger(kpi="no_existe", op="above", value=1), *late) == []


def test_health_needs_data() -> None:
    analysis = analyze(project((task("A"),)), seed_name="rutinas", iterations=50)

    def told(status: HealthStatus, level: Literal["YELLOW", "ORANGE", "RED"]) -> list[str]:
        state = replace(analysis, health=replace(analysis.health, overall=status))
        return [m.detail for m in find_matches(HealthTrigger(level=level), state, KPIS, "EUR")]

    assert told(HealthStatus.RED, "ORANGE") == ["está «crítico»"]
    assert told(HealthStatus.ORANGE, "ORANGE") == ["está «en riesgo»"]
    assert told(HealthStatus.YELLOW, "ORANGE") == []
    # Sin datos no se avisa de nada: no se sabe cómo va.
    assert told(HealthStatus.UNKNOWN, "YELLOW") == []


def test_summaries() -> None:
    data = project((task("A", end=-3), task("B", end=-4)))
    trigger = ItemTrigger(kind="overdue", days=1)
    found = find_matches(trigger, analyze(data, seed_name="x", iterations=50), KPIS, "EUR")
    assert summary_of(trigger, found[:1]) == "«A» venció hace 3 días"
    assert summary_of(trigger, found) == "2 tareas vencidas"


def test_every_template_is_valid_and_reads_well() -> None:
    names = {t.key: t.name for t in report_templates().values()}
    for template in routine_templates():
        body = RoutineIn(
            project_id=uuid.uuid4() if template.needs_project else None,
            trigger=template.trigger,
            action=template.action,
        )
        text = f"{describe_trigger(body.trigger, KPIS)}, {describe_action(body.action, names)}"
        assert "None" not in text and text[0].isupper()


# ── De una frase a una rutina ───────────────────────────────────────────────
def _said(question: str, *, has_project: bool = False) -> str | None:
    def kpi(text: str) -> str | None:
        return next((w for w in text.split() if w in KPIS), None)

    found = read_routine(
        question, find_kpi=kpi, template=lambda _: "weekly", has_project=has_project
    )
    if found is None:
        return None
    body = RoutineIn(trigger=found[0], action=found[1], project_id=uuid.uuid4())
    names = {"weekly": "Informe semanal"}
    return f"{describe_trigger(body.trigger, KPIS)}, {describe_action(body.action, names)}"


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        (
            "Avísame cuando una tarea lleve 5 días bloqueada",
            "Cuando una tarea lleva 5 días o más bloqueada, te avisa",
        ),
        (
            "Avísame cuando una tarea lleve más de 5 días bloqueada",
            "Cuando una tarea lleva 6 días o más bloqueada, te avisa",
        ),
        (
            "Avisa a quien dirige el proyecto cada vez que se bloquee una tarea",
            "Cuando se bloquea una tarea, avisa a quien dirige el proyecto",
        ),
        (
            "Recuérdame cada viernes a las 10 revisar los riesgos",
            "Cada viernes a las 10:00, te avisa: «Revisar los riesgos»",
        ),
        (
            "Recuerda al equipo cada jueves a las 5 que ponga al día sus tareas",
            "Cada jueves a las 17:00, avisa a todo el equipo: «Ponga al día sus tareas»",
        ),
        (
            "Todos los días a las 8 y media recuérdame mirar la bandeja",
            "Cada día laborable a las 8:30, te avisa: «Mirar la bandeja»",
        ),
        (
            "Recuérdame pagar la nómina el 28 de cada mes",
            "El día 28 de cada mes a las 8:00, te avisa: «Pagar la nómina»",
        ),
        (
            "Envíame el informe el último día del mes",
            "El último día laborable del mes a las 8:00, crea el informe «Informe semanal» "
            "y te avisa",
        ),
        (
            "todos los martes a las 12 crea el informe y avisa al equipo",
            "Cada martes a las 12:00, crea el informe «Informe semanal» y avisa a todo el equipo",
        ),
        (
            "Crea la tarea «Revisar el registro» el primer día de cada mes",
            "El día 1 de cada mes a las 8:00, crea la tarea «Revisar el registro»",
        ),
        (
            "Avisa a cada responsable dos días antes de que venza su tarea",
            "Cuando a una tarea le quedan 2 días o menos, avisa a cada responsable",
        ),
        (
            "Avísame si el SPI baja de 0,9",
            "Cuando Rendimiento de plazo (SPI) baja de 0,90, te avisa",
        ),
        (
            "Avísame en cuanto un proyecto esté en riesgo",
            "Cuando un proyecto pasa a «en riesgo» o peor, te avisa",
        ),
        (
            "Avísame cuando una decisión lleve una semana sin tomar",
            "Cuando una decisión lleva 7 días vencida sin tomar, te avisa",
        ),
        ("¿Qué tareas vencen cada lunes?", None),
        ("Crea una tarea para preparar la reunión de los lunes", None),
        ("Crea una tarea para avisar a Marta cuando vuelva", None),
        ("Prepara el informe semanal", None),
        ("¿Qué pasa si se bloquea la integración?", None),
        ("Avísame cuando puedas", None),
    ],
)
def test_phrases(question: str, expected: str | None) -> None:
    assert _said(question) == expected


@pytest.mark.parametrize(
    ("question", "level"),
    [
        ("Avísame cuando el portal pase a rojo", "RED"),
        ("Avísame si se pone en rojo", "RED"),
        ("Dime cuando el portal esté muy mal", "RED"),
        ("Avísame cuando el portal pase a estar en riesgo", "ORANGE"),
        ("Avísame si el portal empeora", "ORANGE"),
        ("Avísame si va mal", "ORANGE"),
        ("Avísame en cuanto deje de ir bien", "YELLOW"),
        # Se habla de otra cosa, aunque sea del mismo proyecto.
        ("Avísame cuando haya un riesgo crítico", None),
        ("Avísame cuando la tarea C4 esté en riesgo", None),
        ("Avísame si el objetivo va mal", None),
    ],
)
def test_the_state_of_a_named_project(question: str, level: str | None) -> None:
    said = _said(question, has_project=True)
    if level is None:
        assert said is None
    else:
        name = {"RED": "crítico", "ORANGE": "en riesgo", "YELLOW": "a vigilar"}[level]
        assert said is not None and f"«{name}»" in said and said.endswith("te avisa")
    # Sin saber de qué proyecto se habla no se adivina.
    assert _said(question) is None


def test_unsupported_rhythms_are_recognized() -> None:
    assert is_unsupported("Cada dos semanas envíame el informe semanal")
    assert is_unsupported("Avísame cada hora")
    assert not is_unsupported("¿Qué hay que hacer cada dos semanas?")


# ── API ─────────────────────────────────────────────────────────────────────
async def _runs(api: Api, routine: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = await api.get(f"/routines/{routine}/runs")
    return found


async def _tick(api: Api, hours: float = 0) -> int:
    """Pasa el tiempo y se ejecuta lo que toque."""
    return await run_due_routines(api.context, utcnow() + dt.timedelta(hours=hours, seconds=1))


async def test_crud(admin: Api) -> None:
    pid = await sample(admin)
    created = await admin.post("/routines", {"trigger": WEEKLY, "action": TELL_ME}, expect=201)
    assert created["name"] == "Revisar los riesgos" and created["is_mine"] and created["can_manage"]
    assert created["when"] == "Cada lunes a las 8:00" and created["project"] is None
    assert dt.datetime.fromisoformat(created["next_run_at"]) > utcnow()

    path = f"/routines/{created['id']}"
    report = {"kind": "report", "template": "weekly", "to": "team"}
    body = {"name": "Los lunes", "project_id": pid, "trigger": WEEKLY, "action": report}
    changed = await admin.put(path, body)
    assert changed["name"] == "Los lunes" and changed["project"]["id"] == pid
    assert changed["then"] == "crea el informe «Informe semanal» y avisa a todo el equipo"

    paused = await admin.patch(path, {"is_enabled": False})
    assert not paused["is_enabled"] and paused["next_run_at"] is None
    assert (await admin.patch(path, {"is_enabled": True}))["next_run_at"]
    assert [r["id"] for r in await admin.get("/routines", params={"project_id": pid})] == [
        created["id"]
    ]
    await admin.delete(path)
    assert await admin.get("/routines") == []
    await admin.get(f"{path}/runs", expect=404)
    actions = {a["action"] for a in await admin.get("/activity")}
    assert {f"routine.{a}" for a in ("created", "updated", "paused", "resumed", "deleted")} <= (
        actions
    )


@pytest.mark.parametrize(
    ("body", "message"),
    [
        ({"trigger": WEEKLY, "action": {"kind": "notify"}}, "mensaje"),
        ({"trigger": WEEKLY, "action": {**TELL_ME, "to": "owner"}}, "responsable"),
        ({"trigger": WEEKLY, "action": {**TELL_ME, "to": "team"}}, "elige un proyecto"),
        ({"trigger": WEEKLY, "action": {"kind": "task", "title": "X"}}, "en qué proyecto"),
        ({"trigger": WEEKLY, "action": {"kind": "report", "template": "weekly"}}, "un solo"),
        ({"trigger": WEEKLY, "action": {"kind": "report", "template": "nada"}}, "no existe"),
        ({"trigger": {**WEEKLY, "at": "25:00"}, "action": TELL_ME}, ""),
        (
            {
                "trigger": {"kind": "kpi", "kpi": "nada", "op": "below", "value": 1},
                "action": {"kind": "notify"},
            },
            "indicador",
        ),
    ],
)
async def test_impossible_routines(admin: Api, body: dict[str, Any], message: str) -> None:
    answer = await admin.post("/routines", body, expect=422)
    assert message in str(answer)


async def test_a_portfolio_report_does_not_take_a_project(admin: Api) -> None:
    pid = await sample(admin)
    action = {"kind": "report", "template": "portfolio"}
    body = {"project_id": pid, "trigger": WEEKLY, "action": action}
    assert "cartera" in str(await admin.post("/routines", body, expect=422))
    await admin.post("/routines", {"trigger": WEEKLY, "action": action}, expect=201)


async def test_there_is_a_limit_per_person(admin: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("app.services.routines._MAX_PER_PERSON", 1)
    body = {"trigger": WEEKLY, "action": TELL_ME}
    await admin.post("/routines", body, expect=201)
    await admin.post("/routines", body, expect=409)


async def test_templates(admin: Api) -> None:
    pid = await sample(admin)
    for template in await admin.get("/routines/templates"):
        body = {
            "name": template["name"],
            "project_id": pid if template["needs_project"] else None,
            "trigger": template["trigger"],
            "action": template["action"],
        }
        created = await admin.post("/routines", body, expect=201)
        assert (created["when"], created["then"]) == (template["when"], template["then"])


# ── Ejecución ───────────────────────────────────────────────────────────────
async def test_reminder(admin: Api) -> None:
    created = await admin.post("/routines", {"trigger": WEEKLY, "action": TELL_ME}, expect=201)
    assert await _tick(admin) == 0
    assert await _tick(admin, hours=24 * 7) == 1
    [run] = await _runs(admin, created["id"])
    assert (run["status"], run["summary"]) == ("done", "Aviso enviado a ti.")
    [notice] = await notices(admin)
    assert notice["title"] == "Revisar los riesgos" and notice["is_priority"]
    assert notice["kind"] == "routine" and notice["body"] == "Rutina «Revisar los riesgos»"


async def test_missed_runs_happen_once(admin: Api) -> None:
    body = {"trigger": {**WEEKLY, "every": "day"}, "action": TELL_ME}
    created = await admin.post("/routines", body, expect=201)
    # El servidor vuelve tras tres semanas parado.
    assert await _tick(admin, hours=24 * 21) == 1
    assert await _tick(admin, hours=24 * 21) == 0
    assert len(await _runs(admin, created["id"])) == 1


async def test_report_routine(admin: Api) -> None:
    pid = await sample(admin)
    marta = await admin.invite("Marta", "MEMBER")
    await share(admin, pid, marta, "VIEWER")
    action = {"kind": "report", "template": "weekly", "to": "team"}
    body = {"project_id": pid, "trigger": WEEKLY, "action": action}
    created = await admin.post("/routines", body, expect=201)
    run = await admin.post(f"/routines/{created['id']}/run")
    assert run["status"] == "done" and "Aviso a 2 personas" in run["summary"]
    [report] = await admin.get("/reports")
    assert run["link"] == f"/reports/{report['id']}"
    [notice] = [n for n in await notices(marta) if n["kind"] == "routine"]
    assert notice["title"] == f"Informe listo: {report['title']}" and not notice["is_priority"]
    assert notice["actor"] == admin.me["name"]
    assert (await marta.get(run["link"]))["id"] == report["id"]
    # Probarla no cambia cuándo toca.
    [listed] = await admin.get("/routines")
    assert listed["next_run_at"] == created["next_run_at"]
    assert listed["last_run"]["id"] == run["id"]


async def test_task_routine(admin: Api) -> None:
    pid = await sample(admin)
    action = {"kind": "task", "title": "Revisar riesgos", "owner": "Marta", "due_in": 2}
    body = {"project_id": pid, "trigger": {**WEEKLY, "every": "month"}, "action": action}
    created = await admin.post("/routines", body, expect=201)
    run = await admin.post(f"/routines/{created['id']}/run")
    [added] = [
        t for t in await admin.get(f"/projects/{pid}/tasks") if t["title"] == "Revisar riesgos"
    ]
    assert added["owner"] == "Marta" and added["planned_start"] == TODAY.isoformat()
    # Jueves 24 + 2 laborables: lunes 28.
    assert added["planned_end"] == "2026-12-28"
    assert run["link"] == f"/projects/{pid}/plan?item={added['key']}"
    async with admin.context.db.sessions() as db:
        rows = await db.scalars(select(AuditLog).where(AuditLog.action == "task.created"))
        assert created["id"] in {r.detail.get("routine_id") for r in rows}


async def test_conditions_only_tell_what_is_new(admin: Api) -> None:
    pid = await sample(admin)
    trigger = {"kind": "blocked", "days": 2}
    body = {"trigger": trigger, "action": {"kind": "notify"}}
    created = await admin.post("/routines", body, expect=201)
    # La primera comprobación es inmediata.
    assert await _tick(admin) == 1
    [run] = await _runs(admin, created["id"])
    assert run["summary"].startswith("Aviso a ti: «Integración» (PDC) lleva") is False
    assert "«Integración» lleva" in run["summary"]
    [notice] = await notices(admin)
    assert notice["title"].startswith("«Integración» lleva")
    assert notice["link"] == f"/projects/{pid}/plan?item=C"

    # Sin novedades no hay avisos ni se llena el historial.
    assert await _tick(admin, hours=1) == 1
    assert len(await _runs(admin, created["id"])) == 1

    await admin.task(pid, "Firma", status="BLOCKED", blocked_since=iso(-4))
    assert await _tick(admin, hours=2.1) == 1
    [notice] = await notices(admin)
    assert notice["title"] == "«Firma» lleva 4 días bloqueada" and notice["count"] == 2
    assert "Siguen igual: «Integración»" in notice["body"]

    # A mano cuenta todo, aunque ya se hubiera avisado.
    run = await admin.post(f"/routines/{created['id']}/run")
    assert "«Integración»" in run["summary"] and "«Firma»" in run["summary"]


async def test_nothing_to_tell_when_run_by_hand(admin: Api) -> None:
    await sample(admin)
    trigger = {"kind": "health", "level": "RED"}
    created = await admin.post(
        "/routines", {"trigger": trigger, "action": {"kind": "notify"}}, expect=201
    )
    run = await admin.post(f"/routines/{created['id']}/run")
    assert (run["status"], run["summary"]) == ("idle", "Nada cumple la condición ahora mismo.")
    assert await notices(admin) == []


async def test_each_owner_only_gets_their_own(admin: Api) -> None:
    pid = await sample(admin)
    marta, luis = await admin.invite("Marta", "MEMBER"), await admin.invite("Luis", "MEMBER")
    for person in (marta, luis):
        await share(admin, pid, person, "EDITOR")
    await admin.task(pid, "De Marta", owner="Marta", planned_end=iso(-3), status="IN_PROGRESS")
    await admin.task(pid, "De Luis", owner="Luis", planned_end=iso(-2), status="IN_PROGRESS")
    await admin.task(pid, "De nadie", owner="Persona externa", planned_end=iso(-2))
    body = {
        "trigger": {"kind": "overdue", "days": 1},
        "action": {"kind": "notify", "to": "owner", "message": "Ponle una fecha nueva."},
    }
    await admin.post("/routines", body, expect=201)
    await _tick(admin)
    for person, title in ((marta, "De Marta"), (luis, "De Luis")):
        [notice] = [n for n in await notices(person) if n["kind"] == "routine"]
        assert title in notice["title"] and notice["body"].startswith("Ponle una fecha nueva.")
        others = {"De Marta", "De Luis", "De nadie"} - {title}
        assert not any(o in notice["title"] + notice["body"] for o in others)


# ── Permisos ────────────────────────────────────────────────────────────────
async def test_readers_can_only_remind_themselves(admin: Api) -> None:
    pid = await sample(admin)
    reader = await admin.invite("Lectora", "VIEWER")
    await share(admin, pid, reader, "VIEWER")
    mine = {"project_id": pid, "trigger": {"kind": "overdue", "days": 1}}
    await reader.post("/routines", {**mine, "action": {"kind": "notify"}}, expect=201)
    lead = {"kind": "notify", "to": "lead"}
    await reader.post("/routines", {**mine, "action": lead}, expect=403)


async def test_editing_the_project_is_needed_to_bother_others(admin: Api) -> None:
    pid = await sample(admin)
    member = await admin.invite("Luis", "MEMBER")
    await share(admin, pid, member, "VIEWER")
    body = {"trigger": {"kind": "blocked", "days": 1}, "action": {"kind": "notify", "to": "team"}}
    await member.post("/routines", {**body, "project_id": pid}, expect=403)
    # Sobre todos sus proyectos sí puede, pero solo actúa donde puede editar.
    created = await member.post("/routines", body, expect=201)
    run = await member.post(f"/routines/{created['id']}/run")
    assert (run["status"], run["summary"]) == ("idle", "No hay proyectos abiertos.")


async def test_who_sees_and_changes_a_routine(admin: Api) -> None:
    pid = await sample(admin)
    marta, luis = await admin.invite("Marta", "MEMBER"), await admin.invite("Luis", "MEMBER")
    await share(admin, pid, marta, "EDITOR")
    private = {"trigger": WEEKLY, "action": TELL_ME}
    shared = {**private, "project_id": pid, "action": {**TELL_ME, "to": "team"}}
    await marta.post("/routines", private, expect=201)
    created = await marta.post("/routines", shared, expect=201)
    path = f"/routines/{created['id']}"

    # Los avisos que alguien se pone a sí mismo son cosa suya.
    assert [r["id"] for r in await admin.get("/routines")] == [created["id"]]
    assert await luis.get("/routines") == []
    await luis.get(f"{path}/runs", expect=404)

    # Administrar permite pausarla o borrarla, no decidir qué hace en nombre de otra persona.
    await admin.put(path, shared, expect=403)
    await admin.post(f"{path}/run", expect=403)
    assert not (await admin.patch(path, {"is_enabled": False}))["is_enabled"]
    await share(admin, pid, luis, "EDITOR")
    [seen] = await luis.get("/routines")
    assert not seen["is_mine"] and not seen["can_manage"] and seen["owner"] == "Marta"
    await luis.delete(path, expect=403)
    await admin.delete(path)


async def test_losing_access_pauses_the_routine(admin: Api) -> None:
    pid = await sample(admin)
    marta = await admin.invite("Marta", "MEMBER")
    await share(admin, pid, marta, "EDITOR")
    body = {
        "project_id": pid,
        "trigger": {"kind": "blocked", "days": 1},
        "action": {"kind": "notify"},
    }
    created = await marta.post("/routines", body, expect=201)
    await admin.delete(f"/projects/{pid}/members/{marta.me['id']}")
    await _tick(marta)
    [routine] = await marta.get("/routines")
    assert not routine["is_enabled"] and routine["last_run"]["status"] == "failed"
    [notice] = [n for n in await notices(marta) if n["kind"] == "routine"]
    assert "se ha pausado" in notice["title"] and notice["link"] == "/routines"
    # Ni el aviso ni el historial cuentan nada del proyecto.
    [run] = await _runs(marta, created["id"])
    assert "Portal" not in f"{notice['title']}{notice['body']}{run['summary']}"


async def test_a_closed_account_stops_its_routines(admin: Api) -> None:
    marta = await admin.invite("Marta", "MEMBER")
    created = await marta.post("/routines", {"trigger": WEEKLY, "action": TELL_ME}, expect=201)
    async with admin.context.db.sessions() as db:
        await db.execute(update(AppUser).where(AppUser.name == "Marta").values(is_active=False))
        await db.commit()
    assert await _tick(admin, hours=24 * 7) == 1
    async with admin.context.db.sessions() as db:
        routine = await db.get_one(Routine, uuid.UUID(created["id"]))
        assert not routine.is_enabled
        assert (await db.scalars(select(RoutineRun))).all() == []


async def test_losing_the_right_to_write_stops_shared_routines(admin: Api) -> None:
    pid = await sample(admin)
    marta = await admin.invite("Marta", "MEMBER")
    await share(admin, pid, marta, "EDITOR")
    body = {"trigger": {"kind": "blocked", "days": 1}, "action": {"kind": "notify", "to": "lead"}}
    await marta.post("/routines", body, expect=201)
    async with admin.context.db.sessions() as db:
        await db.execute(
            update(AppUser).where(AppUser.name == "Marta").values(role=UserRole.VIEWER)
        )
        await db.commit()
    await _tick(admin)
    [routine] = await marta.get("/routines")
    assert not routine["is_enabled"] and "permiso de lectura" in routine["last_run"]["summary"]


# ── Fallos ──────────────────────────────────────────────────────────────────
async def test_a_failure_leaves_nothing_half_done_and_ends_up_pausing(
    admin: Api, monkeypatch: pytest.MonkeyPatch
) -> None:
    pid = await sample(admin)
    before = len(await admin.get(f"/projects/{pid}/tasks"))
    body = {
        "project_id": pid,
        "trigger": {**WEEKLY, "every": "day"},
        "action": {"kind": "task", "title": "Revisar"},
    }
    created = await admin.post("/routines", body, expect=201)

    async def broken(*_: Any, **__: Any) -> None:
        raise RuntimeError("secreto interno")

    monkeypatch.setattr(routine_runs, "commit_change", broken)
    for number in range(1, 6):
        assert await _tick(admin, hours=24 * 7 * number) == 1
    runs = await _runs(admin, created["id"])
    assert {(r["status"], r["summary"]) for r in runs} == {
        ("failed", "Ha fallado por un error interno.")
    }
    assert len(runs) == 5 and len(await admin.get(f"/projects/{pid}/tasks")) == before
    [routine] = await admin.get("/routines")
    assert not routine["is_enabled"]
    assert any("se ha pausado" in n["title"] for n in await notices(admin))


async def test_two_servers_do_not_repeat_the_work(admin: Api) -> None:
    created = await admin.post("/routines", {"trigger": WEEKLY, "action": TELL_ME}, expect=201)
    async with admin.context.db.sessions() as db:
        routine = await db.get_one(Routine, uuid.UUID(created["id"]))
        taken = routine.next_run_at
        assert taken is not None
        first = await routine_runs.claim(admin.context, routine, taken + dt.timedelta(days=7))
        second = await routine_runs.claim(admin.context, routine, taken + dt.timedelta(days=7))
    assert (first, second) == (True, False)


async def test_closed_projects_are_left_alone(admin: Api) -> None:
    pid = await sample(admin)
    body = {
        "project_id": pid,
        "trigger": WEEKLY,
        "action": {"kind": "report", "template": "weekly"},
    }
    created = await admin.post("/routines", body, expect=201)
    await admin.patch(f"/projects/{pid}", {"status": "CLOSED"})
    run = await admin.post(f"/routines/{created['id']}/run")
    assert (run["status"], run["summary"]) == ("idle", "El proyecto está cerrado o archivado.")
    assert await admin.get("/reports") == []


# ── Copiloto y demo ─────────────────────────────────────────────────────────
async def test_copilot_prepares_a_routine(admin: Api) -> None:
    pid = await sample(admin)
    question = "Avísame cuando una tarea lleve 5 días bloqueada"
    proposal, path = await propose(admin, pid, question)
    assert proposal["title"] == "Crear la rutina «Tareas bloqueadas»"
    assert proposal["details"][:2] == [
        ["Cuándo", "Cuando una tarea lleva 5 días o más bloqueada"],
        ["Qué hace", "Te avisa"],
    ]
    assert await admin.get("/routines") == []
    applied = await admin.post(path)
    [routine] = await admin.get("/routines")
    assert applied["result"] == routine["id"] and routine["project"]["id"] == pid
    assert routine["trigger"] == {"kind": "blocked", "days": 5}


async def test_copilot_watches_the_state_of_a_project(admin: Api) -> None:
    pid = await sample(admin)
    name = (await admin.get(f"/projects/{pid}"))["name"]
    await admin.project("Otro proyecto")
    proposal, path = await propose(admin, None, f"Avísame cuando {name} pase a rojo")
    assert proposal["details"][:2] == [
        ["Cuándo", "Cuando un proyecto llega a «crítico»"],
        ["Qué hace", "Te avisa"],
    ]
    await admin.post(path)
    [routine] = await admin.get("/routines")
    assert routine["trigger"] == {"kind": "health", "level": "RED"}
    assert routine["project"]["id"] == pid


async def test_copilot_asks_which_project(admin: Api) -> None:
    await sample(admin)
    await admin.project("Otro proyecto")
    events = await ask(admin, "Cada lunes recuerda al equipo que actualice sus tareas")
    assert final(events)["note"].startswith("¿De qué proyecto?")
    events = await ask(admin, "Cada dos semanas envíame el informe semanal")
    assert "cada día laborable, cada semana o cada mes" in final(events)["note"]


async def test_model_can_propose_a_routine(admin: Api) -> None:
    pid = await sample(admin)
    report = {"kind": "report", "template": "weekly"}
    llm = use(
        admin,
        tools(call("propose_routine", trigger=WEEKLY, action={**TELL_ME, "to": "owner"})),
        tools(call("propose_routine", trigger=WEEKLY, action=report)),
        answer(("Rutina preparada.", "RECOMMENDATION", [])),
    )
    proposal, path = await propose(admin, pid, "Un informe cada lunes")
    # El primer intento no era posible: el error vuelve al modelo y lo corrige.
    assert "Solo se puede avisar a cada responsable" in str(llm.sessions[0].results[0])
    assert proposal["title"] == "Crear la rutina «Informe semanal»"
    assert (await admin.post(path))["status"] == "applied"
    assert (await admin.get("/routines"))[0]["project"]["id"] == pid


async def test_demo_comes_with_routines(demo: Api) -> None:
    routines = await demo.get("/routines")
    assert [r["is_enabled"] for r in routines].count(False) == 1
    assert any(not r["is_mine"] for r in routines)
    stuck = next(r for r in routines if r["trigger"]["kind"] == "blocked")
    past = await _runs(demo, stuck["id"])
    assert past and all(r["link"] for r in past)
    # Lo que ya se contó no se repite: solo se compara con lo de hoy.
    await _tick(demo, hours=1.1)
    assert await _runs(demo, stuck["id"]) == past
