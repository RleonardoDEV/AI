"""Líneas base, reajuste y copia de un plan, desde la API y desde el copiloto."""

from __future__ import annotations

import datetime as dt
from typing import Any

import pytest
from sqlalchemy import func, select

from app.intelligence.schedule.calendar import WorkCalendar
from app.models import AuditLog, Baseline
from app.schemas.domain import TaskStatus
from app.services.baselines import MAX_BASELINES
from app.services.duplicate import Mover
from tests.api import Api
from tests.factories import TODAY, day
from tests.test_api_projects import iso, sample
from tests.test_assistant import ask, final, propose, texts
from tests.test_collaboration import notices, share
from tests.test_demo import visit


async def baseline(api: Api, project: str, name: str = "Plan inicial", **extra: Any) -> Any:
    return await api.post(f"/projects/{project}/baselines", {"name": name, **extra}, expect=201)


async def tasks(api: Api, project: str) -> dict[str, dict[str, Any]]:
    return {t["key"]: t for t in await api.get(f"/projects/{project}/tasks")}


async def edit(api: Api, project: str, key: str, **changes: Any) -> None:
    task = (await tasks(api, project))[key]
    await api.patch(f"/projects/{project}/tasks/{task['id']}", changes)


async def window(api: Api, project: str, key: str) -> tuple[str | None, str | None]:
    task = (await tasks(api, project))[key]
    return task["planned_start"], task["planned_end"]


async def compare(api: Api, project: str, saved: Any) -> Any:
    return await api.get(f"/projects/{project}/baselines/{saved['id']}/comparison")


# ── Líneas base ─────────────────────────────────────────────────────────────
class TestBaselines:
    async def test_first_one_is_the_reference(self, admin: Api) -> None:
        project = await sample(admin)
        first = await baseline(admin, project)
        assert first == {
            "id": first["id"],
            "name": "Plan inicial",
            "taken_on": iso(0),
            "created_at": first["created_at"],
            "author": "Ada",
            "is_automatic": False,
            "is_reference": True,
            "tasks": 3,
            "end": iso(20),
            "hours": 300,
        }
        second = await baseline(admin, project, "Revisión de enero")
        assert not second["is_reference"]
        listed = await admin.get(f"/projects/{project}/baselines")
        assert [b["name"] for b in listed] == ["Revisión de enero", "Plan inicial"]

    async def test_there_is_only_one_reference(self, admin: Api) -> None:
        project = await sample(admin)
        first = await baseline(admin, project)
        second = await baseline(admin, project, "Replanificación", is_reference=True)
        path = f"/projects/{project}/baselines"

        async def reference() -> list[str]:
            return [b["name"] for b in await admin.get(path) if b["is_reference"]]

        assert await reference() == ["Replanificación"]
        await admin.patch(f"{path}/{first['id']}", {"is_reference": True})
        assert await reference() == ["Plan inicial"]
        renamed = await admin.patch(f"{path}/{first['id']}", {"name": "Contrato"})
        assert (renamed["name"], renamed["is_reference"]) == ("Contrato", True)
        await admin.patch(f"{path}/{first['id']}", {"is_reference": False})
        assert await reference() == []
        await admin.delete(f"{path}/{second['id']}")
        assert len(await admin.get(path)) == 1

    async def test_an_empty_plan_cannot_be_saved(self, admin: Api) -> None:
        project = await admin.project()
        error = await admin.post(f"/projects/{project}/baselines", {"name": "Nada"}, expect=422)
        assert "no tiene tareas" in error["detail"]

    async def test_number_is_limited(self, admin: Api, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("app.services.baselines.MAX_BASELINES", 2)
        assert MAX_BASELINES > 2
        project = await sample(admin)
        await baseline(admin, project, "1")
        await baseline(admin, project, "2")
        await admin.post(f"/projects/{project}/baselines", {"name": "3"}, expect=409)

    async def test_who_can_only_read_cannot_save(self, admin: Api) -> None:
        project = await sample(admin)
        saved = await baseline(admin, project)
        leo = await admin.invite("Leo")
        path = f"/projects/{project}/baselines"
        await leo.get(path, expect=403)
        await share(admin, project, leo, "VIEWER")
        assert len(await leo.get(path)) == 1
        await compare(leo, project, saved)
        await leo.post(path, {"name": "Mía"}, expect=403)
        await leo.patch(f"{path}/{saved['id']}", {"name": "Mía"}, expect=403)
        await leo.delete(f"{path}/{saved['id']}", expect=403)
        await leo.post(f"{path}/{saved['id']}/restore", expect=403)
        await leo.post(f"/projects/{project}/replan", {"revision": "", "as_of": iso(0)}, expect=403)

    async def test_belongs_to_its_project(self, admin: Api) -> None:
        one, other = await sample(admin), await admin.project("Otro")
        saved = await baseline(admin, one)
        for method, path in (
            ("GET", "/comparison"),
            ("POST", "/restore"),
            ("DELETE", ""),
        ):
            await admin.call(method, f"/projects/{other}/baselines/{saved['id']}{path}", expect=404)

    async def test_names_do_not_reach_the_audit_log(self, admin: Api) -> None:
        project = await sample(admin)
        saved = await baseline(admin, project, "Despido de Marta")
        await admin.delete(f"/projects/{project}/baselines/{saved['id']}")
        async with admin.context.db.sessions() as db:
            rows = await db.scalars(
                select(AuditLog.detail).where(AuditLog.action.startswith("baseline."))
            )
            details = rows.all()
        assert len(details) == 2
        assert "Marta" not in str(details)


# ── Comparación ─────────────────────────────────────────────────────────────
class TestComparison:
    async def test_nothing_changed(self, admin: Api) -> None:
        project = await sample(admin)
        result = await compare(admin, project, await baseline(admin, project))
        assert result["changes"] == []
        assert result["unchanged"] == 4
        assert result["end_days"] == 0
        assert result["summary"][1] == (
            "Ninguna tarea ha cambiado de alcance, fechas ni responsable."
        )
        assert "sigue siendo de 300" in result["summary"][2]

    async def test_progress_is_not_a_change_of_plan(self, admin: Api) -> None:
        project = await sample(admin)
        saved = await baseline(admin, project)
        await edit(admin, project, "B", progress_pct=80, actual_hours=140)
        await edit(admin, project, "C", status="DONE")
        assert (await compare(admin, project, saved))["changes"] == []

    async def test_every_kind_of_change(self, admin: Api) -> None:
        project = await sample(admin)
        saved = await baseline(admin, project)
        await edit(admin, project, "B", planned_end=iso(17), estimated_hours=200, owner="Leo")
        await edit(admin, project, "C", status="CANCELLED")
        await edit(admin, project, "M", title="Salida a producción", planned_end=iso(27))
        await admin.task(
            project, "Formación", key="F", estimated_hours=20, planned_end=iso(24), depends_on=["B"]
        )
        await admin.post(
            f"/projects/{project}/budget",
            {"item": "Curso", "category": "Formación", "planned_amount": 6000},
            expect=201,
        )
        result = await compare(admin, project, saved)
        changes = {c["key"]: c for c in result["changes"]}
        assert {k: c["kinds"] for k, c in changes.items()} == {
            "B": ["dates", "hours", "owner"],
            "C": ["removed"],
            "M": ["dates", "title"],
            "F": ["added"],
        }
        assert result["unchanged"] == 1
        assert changes["B"]["days"] == 5
        assert changes["B"]["before"]["owner"] == "Marta"
        assert changes["B"]["after"] == {
            "title": "Desarrollo",
            "owner": "Leo",
            "start": iso(-24),
            "end": iso(17),
            "hours": 200,
        }
        assert changes["C"]["after"] is None and changes["C"]["days"] is None
        assert changes["F"]["before"] is None and changes["F"]["finish"] is not None
        assert (result["end_before"], result["end_after"]) == (iso(20), iso(27))
        assert result["end_days"] == 5
        assert (result["hours_added"], result["hours_removed"], result["hours_revised"]) == (
            20,
            60,
            40,
        )
        assert (result["hours_before"], result["hours_after"]) == (300, 300)
        assert {"category": "Formación", "before": 0, "after": 6000} in result["budget"]
        text = " ".join(result["summary"]).replace("\u00a0", " ")
        assert "5 días laborables más tarde" in text
        assert "Hay 1 tarea nueva, 1 retirada, 2 con otras fechas" in text
        assert "+10 %" in text

    async def test_removed_tasks_keep_what_they_were(self, admin: Api) -> None:
        project = await sample(admin)
        saved = await baseline(admin, project)
        task = (await tasks(admin, project))["C"]
        await admin.delete(f"/projects/{project}/tasks/{task['id']}")
        [change] = (await compare(admin, project, saved))["changes"]
        assert (change["title"], change["before"]["hours"]) == ("Integración", 60)

    async def test_cancelled_before_the_photo_does_not_count(self, admin: Api) -> None:
        project = await sample(admin)
        await edit(admin, project, "C", status="CANCELLED")
        saved = await baseline(admin, project)
        assert (saved["tasks"], saved["hours"]) == (2, 240)
        assert (await compare(admin, project, saved))["changes"] == []


class TestReference:
    async def test_gantt_shows_it(self, admin: Api) -> None:
        project = await sample(admin)
        before = await admin.get(f"/projects/{project}/schedule")
        assert before["reference"] is None
        await baseline(admin, project)
        await edit(admin, project, "B", planned_end=iso(17))
        await admin.task(project, "Nueva", key="N", planned_end=iso(24))
        after = await admin.get(f"/projects/{project}/schedule")
        assert after["reference"] == {"name": "Plan inicial", "taken_on": iso(0)}
        assert after["revision"] != before["revision"]
        rows = {t["key"]: t for t in after["tasks"]}
        assert (rows["B"]["baseline_end"], rows["B"]["planned_end"]) == (iso(10), iso(17))
        assert rows["N"]["baseline_end"] is None

    async def test_moving_the_plan_does_not_improve_the_numbers(self, admin: Api) -> None:
        """Con línea base, retrasar fechas no hace que el proyecto parezca al día."""
        project = await sample(admin)

        async def spi() -> float:
            overview = await admin.get(f"/projects/{project}/overview")
            return float(overview["summary"]["spi"])

        before = await spi()
        await edit(admin, project, "B", planned_end=iso(60))
        without = await spi()
        assert without > before
        await edit(admin, project, "B", planned_end=iso(10))
        await baseline(admin, project)
        await edit(admin, project, "B", planned_end=iso(60))
        assert await spi() == pytest.approx(before)

    async def test_plan_growth_needs_a_reference(self, admin: Api) -> None:
        project = await sample(admin)

        async def growth() -> dict[str, Any]:
            overview = await admin.get(f"/projects/{project}/overview")
            found: dict[str, Any] = next(k for k in overview["kpis"] if k["key"] == "plan_growth")
            return found

        assert (await growth())["value"] is None
        await baseline(admin, project)
        assert (await growth())["value"] == 0
        await edit(admin, project, "B", estimated_hours=220)
        assert (await growth())["value"] == pytest.approx(20)


# ── Volver a una versión ────────────────────────────────────────────────────
class TestRestore:
    async def test_dates_come_back_and_the_current_plan_is_saved(self, admin: Api) -> None:
        project = await sample(admin)
        saved = await baseline(admin, project)
        await edit(admin, project, "B", planned_end=iso(17), estimated_hours=200)
        await edit(admin, project, "M", planned_end=iso(30))
        await admin.task(project, "Nueva", key="N", planned_end=iso(24))
        result = await admin.post(f"/projects/{project}/baselines/{saved['id']}/restore")
        assert result["moved"] == 2
        assert (await tasks(admin, project))["B"]["planned_end"] == iso(10)
        # Solo fechas: ni las horas revisadas ni lo añadido después se tocan.
        assert (await tasks(admin, project))["B"]["estimated_hours"] == 200
        assert "N" in await tasks(admin, project)
        previous = result["saved"]
        assert previous["is_automatic"] and not previous["is_reference"]
        # Y se puede deshacer.
        await admin.post(f"/projects/{project}/baselines/{previous['id']}/restore")
        assert (await tasks(admin, project))["B"]["planned_end"] == iso(17)

    async def test_nothing_to_restore(self, admin: Api) -> None:
        project = await sample(admin)
        saved = await baseline(admin, project)
        error = await admin.post(f"/projects/{project}/baselines/{saved['id']}/restore", expect=409)
        assert "ya tiene las fechas" in error["detail"]

    async def test_only_the_last_automatic_ones_are_kept(self, admin: Api) -> None:
        project = await sample(admin)
        first = await baseline(admin, project)
        for turn in range(13):
            await edit(admin, project, "B", planned_end=iso(11 + turn))
            await admin.post(f"/projects/{project}/baselines/{first['id']}/restore")
        async with admin.context.db.sessions() as db:
            automatic = await db.scalar(select(func.count()).where(Baseline.is_automatic))
            manual = await db.scalar(select(func.count()).where(Baseline.is_automatic.is_(False)))
        assert (automatic, manual) == (10, 1)


# ── Reajuste ────────────────────────────────────────────────────────────────
async def late(api: Api) -> str:
    """Dos tareas a la vez de la misma persona y otra que espera a las dos."""
    project = await api.project(start_date=iso(-20), target_end=iso(20))
    await api.post(f"/projects/{project}/resources", {"name": "Marta"}, expect=201)
    common = {"owner": "Marta", "estimated_hours": 40}
    await api.task(project, "Uno", key="A", planned_start=iso(-10), planned_end=iso(-6), **common)
    await api.task(project, "Dos", key="B", planned_start=iso(0), planned_end=iso(6), **common)
    await api.task(
        project, "Cierre", key="M", milestone=True, planned_end=iso(8), depends_on=["A", "B"]
    )
    return project


class TestReplan:
    async def test_preview_changes_nothing(self, admin: Api) -> None:
        project = await late(admin)
        before = await tasks(admin, project)
        plan = await admin.post(f"/projects/{project}/replan/preview")
        assert await tasks(admin, project) == before
        moves = {m["key"]: m for m in plan["moves"]}
        # La atrasada empieza hoy; la otra espera a que Marta quede libre.
        assert (moves["A"]["start"], moves["A"]["end"]) == (iso(0), iso(6))
        assert moves["A"]["reason"] == "past"
        assert (moves["B"]["start"], moves["B"]["reason"]) == (iso(7), "capacity")
        assert "Marta" in moves["B"]["detail"]
        assert moves["M"]["end"] == moves["B"]["end"]
        assert plan["before"]["overloaded_weeks"] > plan["after"]["overloaded_weeks"] == 0
        assert plan["after"]["planned_end"] == moves["M"]["end"]
        assert plan["kept"] == 0
        assert plan["assumptions"]

    async def test_apply_and_undo(self, admin: Api) -> None:
        project = await late(admin)
        original = {k: await window(admin, project, k) for k in "ABM"}
        plan = await admin.post(f"/projects/{project}/replan/preview")
        body = {"revision": plan["revision"], "as_of": plan["as_of"]}
        result = await admin.post(f"/projects/{project}/replan", body)
        assert result["moved"] == 3
        # Sin ninguna línea base anterior, la foto previa pasa a ser la referencia.
        assert result["saved"]["is_automatic"] and result["saved"]["is_reference"]
        for move in plan["moves"]:
            start, end = await window(admin, project, move["key"])
            assert (start, end) == (move["start"], move["end"])
        # Lo que se acaba de reajustar no necesita más cambios.
        again = await admin.post(f"/projects/{project}/replan/preview")
        assert again["moves"] == []
        body = {"revision": again["revision"], "as_of": again["as_of"]}
        await admin.post(f"/projects/{project}/replan", body, expect=409)
        # Y se puede volver.
        await admin.post(f"/projects/{project}/baselines/{result['saved']['id']}/restore")
        assert {k: await window(admin, project, k) for k in "ABM"} == original

    async def test_a_plan_that_changed_is_not_applied(self, admin: Api) -> None:
        project = await late(admin)
        plan = await admin.post(f"/projects/{project}/replan/preview")
        await edit(admin, project, "B", estimated_hours=80)
        body = {"revision": plan["revision"], "as_of": plan["as_of"]}
        error = await admin.post(f"/projects/{project}/replan", body, expect=409)
        assert "ha cambiado" in error["detail"]
        # Tampoco lo calculado otro día.
        plan = await admin.post(f"/projects/{project}/replan/preview")
        body = {"revision": plan["revision"], "as_of": iso(-1)}
        await admin.post(f"/projects/{project}/replan", body, expect=409)
        assert await admin.get(f"/projects/{project}/baselines") == []

    async def test_some_tasks_can_stay(self, admin: Api) -> None:
        project = await late(admin)
        path = f"/projects/{project}/replan/preview"
        plan = await admin.post(path, {"keep": ["B"]})
        assert "B" not in {m["key"] for m in plan["moves"]}
        assert plan["kept"] == 1
        await admin.post(path, {"keep": ["ZZ"]}, expect=422)

    async def test_nothing_left_to_plan(self, admin: Api) -> None:
        project = await admin.project()
        await admin.task(project, "Hecha", status="DONE", planned_end=iso(-1))
        error = await admin.post(f"/projects/{project}/replan/preview", expect=422)
        assert "No queda trabajo" in error["detail"]

    async def test_who_has_new_dates_gets_one_notice(self, admin: Api) -> None:
        project = await late(admin)
        marta = await admin.invite("Marta")
        await share(admin, project, marta)
        await marta.post("/inbox", {"action": "archive"})
        plan = await admin.post(f"/projects/{project}/replan/preview")
        body = {"revision": plan["revision"], "as_of": plan["as_of"]}
        await admin.post(f"/projects/{project}/replan", body)
        [notice] = await notices(marta)
        assert notice["kind"] == "plan"
        assert notice["title"] == "2 tareas tuyas tienen fechas nuevas en Portal de clientes"
        assert notice["body"] == "Uno, Dos"
        assert notice["link"] == f"/projects/{project}/plan"
        # Quien lo hace no se avisa a sí mismo.
        assert await notices(admin) == []


# ── Copia ───────────────────────────────────────────────────────────────────
class TestMover:
    def test_keeps_the_workdays_between_dates(self) -> None:
        # Del jueves 24 de diciembre al lunes 11 de enero hay 12 días laborables.
        mover = Mover(WorkCalendar(), TODAY, day(1, 11, 2027))
        assert mover.day(TODAY) == day(1, 11, 2027)
        assert mover.day(day(12, 25)) == day(1, 12, 2027)
        # Cinco días de trabajo, con un fin de semana en medio, siguen siendo cinco.
        assert mover.window(TODAY, day(12, 30)) == (day(1, 11, 2027), day(1, 15, 2027))

    def test_weekend_dates_go_to_the_next_workday(self) -> None:
        saturday = day(12, 26)
        mover = Mover(WorkCalendar(), saturday, saturday)
        assert mover.day(saturday) == day(12, 28)

    def test_can_go_back(self) -> None:
        mover = Mover(WorkCalendar(), TODAY, day(12, 14))
        assert mover.window(TODAY, day(12, 25)) == (day(12, 14), day(12, 15))


class TestDuplicate:
    async def copy(self, api: Api, project: str, **body: Any) -> Any:
        return await api.post(
            f"/projects/{project}/duplicate",
            {"name": "Portal, segunda fase", "start_date": "2027-02-01", **body},
            expect=201,
        )

    async def test_same_plan_on_other_dates_and_not_started(self, admin: Api) -> None:
        project = await sample(admin)
        await admin.patch(f"/projects/{project}", {"client": "Acme", "manager": "Ada"})
        copy = await self.copy(admin, project)
        assert copy["id"] != project
        assert (copy["name"], copy["client"], copy["manager"]) == (
            "Portal, segunda fase",
            "Acme",
            "Ada",
        )
        assert copy["start_date"] == "2027-02-01"
        old, new = await tasks(admin, project), await tasks(admin, copy["id"])
        assert list(new) == list(old)
        assert new["A"]["planned_start"] == "2027-02-01"
        calendar = WorkCalendar()
        for key, task in new.items():
            assert task["status"] == "NOT_STARTED"
            assert task["progress_pct"] is None and task["actual_hours"] is None
            assert task["actual_start"] is None and task["blocked_reason"] is None
            assert task["owner"] == old[key]["owner"]
            assert task["depends_on"] == old[key]["depends_on"]
            assert task["estimated_hours"] == old[key]["estimated_hours"]
            if task["planned_start"]:
                spans = [
                    calendar.count(
                        *(dt.date.fromisoformat(t[f]) for f in ("planned_start", "planned_end"))
                    )
                    for t in (old[key], task)
                ]
                assert spans[0] == spans[1]
        team = await admin.get(f"/projects/{copy['id']}/resources")
        assert [p["name"] for p in team] == ["Marta"]
        assert await admin.get(f"/projects/{copy['id']}/budget") == []
        # El original no cambia.
        assert old["A"]["status"] == TaskStatus.DONE

    async def test_without_the_team(self, admin: Api) -> None:
        project = await sample(admin)
        copy = await self.copy(admin, project, include=[])
        assert {t["owner"] for t in (await tasks(admin, copy["id"])).values()} == {None}
        assert await admin.get(f"/projects/{copy['id']}/resources") == []

    async def test_risks_and_budget_start_from_zero(self, admin: Api) -> None:
        project = await sample(admin)
        await admin.post(
            f"/projects/{project}/risks",
            {
                "description": "El proveedor se retrasa",
                "probability": "HIGH",
                "impact": "HIGH",
                "owner": "Marta",
                "status": "CLOSED",
                "mitigation": "Penalización",
            },
            expect=201,
        )
        await admin.post(
            f"/projects/{project}/budget",
            {
                "item": "Personal · 11/2026",
                "category": "Personal",
                "period": "2026-11",
                "planned_amount": 5000,
                "actual_amount": 4000,
            },
            expect=201,
        )
        copy = await self.copy(admin, project, include=["risks", "budget"])
        [risk] = await admin.get(f"/projects/{copy['id']}/risks")
        assert (risk["status"], risk["owner"], risk["mitigation"]) == (
            "OPEN",
            None,
            "Penalización",
        )
        lines = {b["item"]: b for b in await admin.get(f"/projects/{copy['id']}/budget")}
        assert set(lines) == {"Desarrollo", "Personal · 02/2027"}
        assert lines["Personal · 02/2027"]["period"] == "2027-02"
        assert all(b["actual_amount"] is None for b in lines.values())

    async def test_cancelled_work_is_left_behind(self, admin: Api) -> None:
        project = await sample(admin)
        await edit(admin, project, "C", status="CANCELLED")
        copy = await self.copy(admin, project)
        new = await tasks(admin, copy["id"])
        assert "C" not in new
        assert new["M"]["depends_on"] == ["B"]

    async def test_needs_a_plan_a_free_code_and_permission(self, admin: Api) -> None:
        empty = await admin.project("Vacío")
        body = {"name": "Copia", "start_date": "2027-02-01"}
        await admin.post(f"/projects/{empty}/duplicate", body, expect=422)
        project = await sample(admin)
        await admin.post(f"/projects/{project}/duplicate", {**body, "code": "PDC"}, expect=409)
        await admin.post(
            f"/projects/{project}/duplicate", {**body, "start_date": "9000-01-01"}, expect=422
        )
        leo = await admin.invite("Leo")
        await leo.post(f"/projects/{project}/duplicate", body, expect=403)
        eva = await admin.invite("Eva", role="VIEWER")
        await share(admin, project, eva, "VIEWER")
        await eva.post(f"/projects/{project}/duplicate", body, expect=403)
        # Quien puede leerlo y crear proyectos, puede copiarlo: la copia es suya.
        await share(admin, project, leo, "VIEWER")
        copy = await leo.post(f"/projects/{project}/duplicate", body, expect=201)
        assert copy["can_edit"]


# ── Copiloto ────────────────────────────────────────────────────────────────
class TestCopilot:
    async def test_what_changed_since_the_first_plan(self, admin: Api) -> None:
        project = await sample(admin)
        await baseline(admin, project)
        await edit(admin, project, "M", planned_end=iso(27))
        events = await ask(admin, "¿Qué ha cambiado desde el plan inicial?", project_id=project)
        said = [t.replace("\u00a0", " ") for t in texts(events)]
        assert said[0].startswith("Desde «Plan inicial», del 24 dic 2026: el fin planificado")
        assert "5 días laborables más tarde" in said[0]
        assert any("«Salida» (5 días laborables más tarde)" in t for t in said)

    async def test_without_a_baseline_it_says_so(self, admin: Api) -> None:
        project = await sample(admin)
        events = await ask(admin, "¿Qué ha cambiado desde el plan inicial?", project_id=project)
        answer = final(events)
        assert "ninguna línea base" in (answer["note"] or "") + " ".join(texts(events))

    async def test_replan_is_proposed_and_applied(self, admin: Api) -> None:
        project = await late(admin)
        before = await tasks(admin, project)
        proposal, path = await propose(admin, project, "Reajusta el plan")
        assert proposal["title"] == "Reajustar el plan de Portal de clientes"
        assert ["Tareas que se mueven", "3"] in proposal["details"]
        assert await tasks(admin, project) == before
        applied = await admin.post(path)
        assert applied["result"] == "3 tareas movidas"
        assert (await tasks(admin, project))["A"]["planned_start"] == iso(0)
        await admin.post(path, expect=409)

    async def test_an_old_replan_is_not_applied(self, admin: Api) -> None:
        project = await late(admin)
        _, path = await propose(admin, project, "Replanifica el proyecto")
        await edit(admin, project, "B", estimated_hours=80)
        error = await admin.post(path, expect=409)
        assert "ha cambiado" in error["detail"]

    async def test_who_only_reads_gets_no_proposal(self, admin: Api) -> None:
        project = await late(admin)
        leo = await admin.invite("Leo")
        await share(admin, project, leo, "VIEWER")
        events = await ask(leo, "Reajusta el plan", project_id=project)
        assert not [e for e, _ in events if e == "proposal"]
        assert "hay que mover 3 tareas" in texts(events)[0]

    async def test_a_plan_that_fits_needs_nothing(self, admin: Api) -> None:
        project = await admin.project()
        await admin.task(project, "Uno", planned_start=iso(4), planned_end=iso(8))
        events = await ask(admin, "Reajusta el plan", project_id=project)
        assert "no hay nada que mover" in texts(events)[0]


# ── Demo ────────────────────────────────────────────────────────────────────
async def test_demo_has_its_initial_plans(anon: Api) -> None:
    demo = await visit(anon)
    projects = {p["code"]: p["id"] for p in await demo.get("/projects")}
    for code, project in projects.items():
        saved = await demo.get(f"/projects/{project}/baselines")
        if code == "ISO":
            assert saved == []
            continue
        [first] = saved
        assert (first["name"], first["is_reference"]) == ("Plan inicial", True)
    portal = projects["PORTAL"]
    [first] = await demo.get(f"/projects/{portal}/baselines")
    result = await compare(demo, portal, first)
    kinds = {c["key"]: c["kinds"] for c in result["changes"]}
    assert kinds == {"C5": ["hours"], "D2": ["dates"], "D3": ["added"], "E3": ["added"]}
    plan = await demo.post(f"/projects/{portal}/replan/preview")
    assert plan["moves"] and plan["after"]["overloaded_weeks"] == 0
