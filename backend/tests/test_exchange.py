"""Importar y exportar en Excel sin perder ni inventar datos."""

from __future__ import annotations

import io
from typing import Any

import pytest
from openpyxl import Workbook, load_workbook

from app.services import exchange
from tests.api import Api
from tests.test_api_projects import iso, sample


def book(sheets: dict[str, list[list[Any]]]) -> bytes:
    wb = Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        sheet = wb.create_sheet(name)
        for row in rows:
            sheet.append(row)
    buffer = io.BytesIO()
    wb.save(buffer)
    return buffer.getvalue()


async def upload(api: Api, project: str, payload: bytes, *, expect: int = 200, **form: Any) -> Any:
    path = f"/projects/{project}/import" + ("" if form else "/preview")
    return await api.call(
        "POST", path, expect=expect, files={"file": ("Plan.xlsx", payload)}, data=form
    )


async def tasks_of(api: Api, project: str) -> dict[str, dict[str, Any]]:
    return {t["key"]: t for t in await api.get(f"/projects/{project}/tasks")}


async def test_preview_reports_problems_and_changes_nothing(
    admin: Api, messy_project_plan: bytes
) -> None:
    project = await admin.project()
    preview = await upload(admin, project, messy_project_plan)
    [plan] = preview["sources"]
    assert plan["source"] == "project_plan"
    assert plan["created"] == ["T-001", "T-002", "T-003", "T-004", "T-005"]
    assert {q["reason"] for q in plan["quarantined"]} >= {"probable_subtotal_row"}
    # Cuatro de nueve filas en cuarentena: el bloque no es fiable.
    assert plan["is_reliable"] is False
    assert await tasks_of(admin, project) == {}


async def test_unreliable_import_turns_health_into_unknown(
    admin: Api, messy_project_plan: bytes
) -> None:
    project = await admin.project()
    await upload(admin, project, messy_project_plan, sources=["project_plan"])
    health = (await admin.get(f"/projects/{project}/overview"))["health"]
    schedule = next(d for d in health["dimensions"] if d["dimension"] == "SCHEDULE")
    assert schedule["status"] == "UNKNOWN"


async def test_export_and_import_again_changes_nothing(admin: Api) -> None:
    project = await sample(admin)
    await admin.post(
        f"/projects/{project}/risks",
        {"description": "Proveedor inestable", "probability": "HIGH", "impact": "HIGH"},
        expect=201,
    )
    before = await tasks_of(admin, project)
    response = await admin.get(f"/projects/{project}/export")
    preview = await upload(admin, project, response.content)
    for source in preview["sources"]:
        assert source["quarantined"] == []
        if source["source"] != "budget":
            assert (source["created"], source["updated"], source["absent"]) == ([], [], [])
    await upload(
        admin,
        project,
        response.content,
        sources=["project_plan", "risks", "resources", "budget"],
        remove_absent="true",
    )
    after = await tasks_of(admin, project)
    ignored = {"updated_at", "position"}
    for key, task in before.items():
        assert {k: v for k, v in after[key].items() if k not in ignored} == {
            k: v for k, v in task.items() if k not in ignored
        }


async def test_columns_missing_from_the_file_keep_their_data(admin: Api) -> None:
    project = await sample(admin)
    payload = book(
        {"Tareas": [["ID", "Tarea", "Fin Planificado", "Estado"], ["B", "Nuevo", iso(12), "WIP"]]}
    )
    await upload(admin, project, payload, sources=["project_plan"])
    tasks = await tasks_of(admin, project)
    assert tasks["B"]["title"] == "Nuevo"
    assert tasks["B"]["owner"] == "Marta"
    # Las tareas que no venían en el fichero siguen ahí.
    assert len(tasks) == 4


async def test_absent_rows_are_deleted_only_on_request(admin: Api) -> None:
    project = await sample(admin)
    payload = book(
        {"Tareas": [["ID", "Tarea", "Fin Planificado", "Estado"], ["B", "Nuevo", iso(12), "WIP"]]}
    )
    [preview] = (await upload(admin, project, payload))["sources"]
    assert sorted(preview["absent"]) == ["A", "C", "M"]
    await upload(admin, project, payload, sources=["project_plan"], remove_absent="true")
    assert list(await tasks_of(admin, project)) == ["B"]


@pytest.mark.parametrize(
    ("values", "expected"),
    [
        # Columna con formato de porcentaje: Excel guarda fracciones.
        ([1, 0.5, 0], [100, 50, 0]),
        ([100, 50, 0], [100, 50, 0]),
        # Todo a cero no demuestra ninguna escala.
        ([0, 0, 0], [0, 0, 0]),
    ],
)
async def test_percent_scale_is_decided_for_the_whole_column(
    admin: Api, values: list[float], expected: list[float]
) -> None:
    project = await admin.project()
    header = ["ID", "Tarea", "Fin Planificado", "Estado", "Avance"]
    status = "Terminada" if values[0] else "Pendiente"
    rows = [
        ["A", "A", iso(1), status, values[0]],
        ["B", "B", iso(1), "En curso", values[1]],
        ["C", "C", iso(1), "Pendiente", values[2]],
    ]
    await upload(admin, project, book({"Tareas": [header, *rows]}), sources=["project_plan"])
    assert [t["progress_pct"] for t in (await tasks_of(admin, project)).values()] == expected


async def test_text_that_looks_like_a_formula_stays_text(admin: Api) -> None:
    project = await admin.project()
    await admin.task(project, '=HYPERLINK("http://evil","x")')
    response = await admin.get(f"/projects/{project}/export")
    cell = load_workbook(io.BytesIO(response.content))["Tareas"]["B2"]
    assert cell.data_type == "s"


async def test_citation_names_the_imported_file(admin: Api, clean_resources: bytes) -> None:
    project = await sample(admin)
    await upload(admin, project, clean_resources, sources=["resources"])
    health = (await admin.get(f"/projects/{project}/overview"))["health"]
    team = next(d for d in health["dimensions"] if d["dimension"] == "RESOURCES")
    assert any("importado de Plan.xlsx" in r["evidence"]["citation"] for r in team["reasons"])


async def test_files_that_are_not_excel_get_a_clear_message(admin: Api) -> None:
    project = await admin.project()
    error = await upload(admin, project, b"no soy un excel", expect=422)
    assert "Excel" in error["detail"]
    await upload(admin, project, b"", expect=422)
    unknown = await upload(admin, project, book({"Hoja": [["Color"], ["rojo"]]}), expect=422)
    assert "plantilla" in unknown["detail"]


async def test_oversized_archives_are_rejected(admin: Api, monkeypatch: pytest.MonkeyPatch) -> None:
    project = await admin.project()
    monkeypatch.setattr(exchange, "_MAX_UNCOMPRESSED", 1000)
    error = await upload(admin, project, book({"Tareas": [["x"] * 50] * 50}), expect=422)
    assert "descomprimirlo" in error["detail"]


async def test_template_can_be_imported_as_is(admin: Api) -> None:
    project = await admin.project()
    template = await admin.get("/import/template")
    preview = await upload(admin, project, template.content)
    plan = next(s for s in preview["sources"] if s["source"] == "project_plan")
    assert plan["created"] == ["T-1"]
