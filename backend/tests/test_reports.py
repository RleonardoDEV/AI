"""Informes: qué contienen, quién los ve, cómo se editan y cómo salen de aquí."""

from __future__ import annotations

import io
import json
import re
from itertools import pairwise
from typing import Any

import pytest
from docx import Document
from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.worksheet import Worksheet
from pptx import Presentation
from pypdf import PdfReader

from app.charts.result import Category
from app.formatting import chance
from app.llm.base import llm_error
from app.reports.plot import spread, value_height, value_scale
from app.reports.render import FORMATS
from app.reports.templates import report_templates
from app.services.sheets import Column, write_table
from tests.api import Api
from tests.factories import day
from tests.llm import FakeSession, answer
from tests.test_api_projects import sample
from tests.test_assistant import ask, final, only, use

Report = dict[str, Any]


async def make(api: Api, template: str = "weekly", *projects: str, **extra: Any) -> Report:
    body = {"template": template, "project_ids": list(projects), **extra}
    report: Report = await api.post("/reports", body, expect=201)
    return report


async def export(api: Api, report: Report, kind: str) -> bytes:
    response = await api.get(f"/reports/{report['id']}/export", params={"format": kind})
    assert response.headers["content-type"].startswith(FORMATS[kind].split(";")[0])  # type: ignore[index]
    return bytes(response.content)


def blocks(report: Report, kind: str) -> list[dict[str, Any]]:
    return [b for b in report["blocks"] if b["type"] == kind]


def edits(report: Report, **changes: dict[str, Any]) -> list[dict[str, Any]]:
    """El contenido tal como lo devuelve el editor al guardar, con unos cambios por bloque."""
    result = []
    for block in report["blocks"]:
        if block["type"] in ("heading", "text"):
            edit = {"type": block["type"], "id": block["id"], "text": block["text"]}
        else:
            edit = {"type": "keep", "id": block["id"]}
        result.append(edit | changes.get(block["id"], {}))
    return result


# ── Contenido ───────────────────────────────────────────────────────────────
async def test_catalog_offers_templates_and_topics(admin: Api) -> None:
    catalog = await admin.get("/reports/catalog")
    assert [t["key"] for t in catalog["templates"]] == list(report_templates())
    assert {"summary", "attention", "forecast"} <= {t["key"] for t in catalog["topics"]}


async def test_every_statement_can_be_traced(admin: Api) -> None:
    project = await sample(admin)
    report = await make(admin, "weekly", project)
    assert report["title"] == "Portal de clientes: informe semanal"
    assert report["status"] == "DRAFT" and report["author"] == "Ada" and report["can_edit"]
    assert report["excerpt"].startswith("Portal de clientes está ")
    texts = blocks(report, "statements")
    assert texts and all(b["engine"] == "local" for b in texts)
    for block in texts:
        known = {e["evidence_id"] for e in block["evidence"]}
        for item in block["items"]:
            assert item["evidence_ids"] and set(item["evidence_ids"]) <= known
            assert item["unverified"] == []
    [health] = blocks(report, "health")
    assert [r["code"] for r in health["rows"]] == ["PDC"]
    assert {b["data"]["title"] for b in blocks(report, "chart")} >= {"Avance semanal"}


async def test_scope_must_fit_the_template(admin: Api) -> None:
    denied = await admin.post("/reports", {"template": "portfolio"}, expect=422)
    assert "ningún proyecto" in denied["detail"]
    project = await sample(admin)
    denied = await admin.post("/reports", {"template": "weekly"}, expect=422)
    assert "un solo proyecto" in denied["detail"]
    await admin.post("/reports", {"template": "inventada"}, expect=422)
    report = await make(admin, "portfolio")
    assert report["project_id"] is None and [p["id"] for p in report["projects"]] == [project]


async def test_only_who_sees_every_project_sees_the_report(admin: Api) -> None:
    mine, other = await sample(admin), await admin.project("Otro proyecto")
    berta, vera = await admin.invite("Berta"), await admin.invite("Vera", "VIEWER")
    for person, role in ((berta, "EDITOR"), (vera, "VIEWER")):
        await admin.put(f"/projects/{mine}/members/{person.me['id']}", {"role": role})
    whole, single = await make(admin, "portfolio"), await make(admin, "weekly", mine)

    assert {r["id"] for r in await admin.get("/reports")} == {whole["id"], single["id"]}
    assert [r["id"] for r in await berta.get("/reports")] == [single["id"]]
    await berta.get(f"/reports/{whole['id']}", expect=404)
    await berta.get(f"/reports/{whole['id']}/export", expect=404)
    denied = await berta.post(
        "/reports", {"template": "finance", "project_ids": [other]}, expect=403
    )
    assert denied["code"] == "project_denied"

    # Quien puede editar el proyecto puede editar su informe; quien solo lee, solo lee.
    assert (await berta.get(f"/reports/{single['id']}"))["can_edit"] is True
    assert (await vera.get(f"/reports/{single['id']}"))["can_edit"] is False
    await vera.patch(f"/reports/{single['id']}", {"version": 1, "title": "Mío"}, expect=403)
    await vera.post("/reports", {"template": "weekly", "project_ids": [mine]}, expect=403)

    await admin.delete(f"/projects/{mine}/members/{berta.me['id']}")
    await berta.get(f"/reports/{single['id']}", expect=404)


# ── Edición ─────────────────────────────────────────────────────────────────
async def test_text_can_be_edited_but_figures_cannot(admin: Api) -> None:
    report = await make(admin, "weekly", await sample(admin))
    path = f"/reports/{report['id']}"
    [first, *_] = blocks(report, "statements")
    chart = blocks(report, "chart")[0]
    body = {
        "version": report["version"],
        "title": "Semana 52",
        "blocks": [
            {"type": "text", "text": "Nota de Ada: **ojo** con la integración."},
            *edits(
                report,
                **{
                    first["id"]: {
                        "items": [
                            {"source": 1, "text": "Vamos con 99 días de retraso."},
                            {"source": 0, "text": first["items"][0]["text"]},
                        ]
                    },
                    chart["id"]: {"title": "Cómo avanzamos", "width": "full"},
                },
            ),
        ],
    }
    saved = await admin.patch(path, body)
    assert saved["title"] == "Semana 52" and saved["version"] > report["version"]
    note, summary = saved["blocks"][0], saved["blocks"][1]
    assert note["text"].startswith("Nota de Ada")
    changed, same = summary["items"]
    assert changed["edited"] and changed["unverified"] == ["99"]
    assert same == first["items"][0]
    renamed = next(b for b in saved["blocks"] if b["id"] == chart["id"])
    assert (renamed["data"]["title"], renamed["width"]) == ("Cómo avanzamos", "full")
    assert renamed["data"]["series"] == chart["data"]["series"]

    # Los datos no viajan de vuelta: intentar mandarlos es un error, no un cambio.
    forged = edits(saved, **{chart["id"]: {"data": {"series": []}}})
    await admin.patch(path, {"version": saved["version"], "blocks": forged}, expect=422)


async def test_two_people_editing_do_not_overwrite_each_other(admin: Api) -> None:
    report = await make(admin, "weekly", await sample(admin))
    path = f"/reports/{report['id']}"
    await admin.patch(path, {"version": report["version"], "title": "Primera"})
    late = await admin.patch(path, {"version": report["version"], "title": "Tarde"}, expect=409)
    assert late["code"] == "version"
    assert (await admin.get(path))["title"] == "Primera"


async def test_a_closed_report_does_not_change(admin: Api) -> None:
    project = await sample(admin)
    report = await make(admin, "weekly", project)
    path = f"/reports/{report['id']}"
    closed = await admin.patch(path, {"version": report["version"], "status": "FINAL"})
    before = closed["blocks"]
    await admin.task(project, "Tarea nueva", key="Z", owner="Marta")
    denied = await admin.patch(path, {"version": closed["version"], "title": "No"}, expect=409)
    assert denied["code"] == "final"
    await admin.post(f"{path}/refresh", {"version": closed["version"]}, expect=409)
    assert (await admin.get(path))["blocks"] == before
    reopened = await admin.patch(path, {"version": closed["version"], "status": "DRAFT"})
    assert reopened["status"] == "DRAFT"


async def test_refresh_brings_new_data_and_keeps_what_people_wrote(admin: Api) -> None:
    project = await sample(admin)
    report = await make(admin, "weekly", project)
    path = f"/reports/{report['id']}"
    chart = blocks(report, "chart")[0]
    added = await admin.post(
        f"{path}/blocks",
        {
            "version": report["version"],
            "recipe": {"kind": "chart", "chart": "task_status"},
            "index": 0,
        },
        expect=201,
    )
    assert added["blocks"][0]["data"]["title"] == "Estado de las tareas"
    saved = await admin.patch(
        path,
        {
            "version": added["version"],
            "blocks": [
                *edits(added, **{chart["id"]: {"title": "Mi título"}}),
                {"type": "text", "text": "Escrito a mano."},
            ],
        },
    )
    before = {c["label"]: c for c in saved["blocks"][0]["data"]["categories"]}
    assert "Cancelada" not in before
    await admin.task(project, "Extra", key="Z", status="CANCELLED")
    fresh = await admin.post(f"{path}/refresh", {"version": saved["version"]})
    assert fresh["blocks"][0]["data"] != saved["blocks"][0]["data"]
    assert (
        next(b for b in fresh["blocks"] if b["id"] == chart["id"])["data"]["title"] == "Mi título"
    )
    assert fresh["blocks"][-1]["text"] == "Escrito a mano."

    copy = await admin.post(f"{path}/duplicate", expect=201)
    assert copy["id"] != report["id"] and copy["blocks"][-1]["text"] == "Escrito a mano."
    await admin.delete(path)
    assert [r["id"] for r in await admin.get("/reports", params={"project_id": project})] == [
        copy["id"]
    ]


async def test_an_archived_project_can_still_be_reported(admin: Api) -> None:
    """El informe de cierre se suele escribir cuando el proyecto ya no cuenta."""
    await sample(admin)
    old = await sample(admin)
    portfolio = await make(admin, "portfolio")
    await admin.post(f"/projects/{old}/archive")
    closing = await make(admin, "weekly", old)
    await admin.post(f"/reports/{closing['id']}/refresh", {"version": closing["version"]})
    # En el de la cartera, en cambio, desaparece al ponerlo al día.
    assert len(blocks(portfolio, "health")[0]["rows"]) == 2
    fresh = await admin.post(
        f"/reports/{portfolio['id']}/refresh", {"version": portfolio["version"]}
    )
    assert len(blocks(fresh, "health")[0]["rows"]) == 1


async def test_unknown_pieces_are_refused(admin: Api) -> None:
    report = await make(admin, "blank", await sample(admin))
    path = f"/reports/{report['id']}"
    for recipe in (
        {"kind": "chart", "chart": "no_existe"},
        {"kind": "topic", "topic": "no_existe"},
        {"kind": "kpis", "keys": ["no_existe"]},
        {"kind": "chart"},
    ):
        await admin.post(
            f"{path}/blocks", {"version": report["version"], "recipe": recipe}, expect=422
        )


# ── Redacción con IA ────────────────────────────────────────────────────────
async def test_writing_needs_a_provider(admin: Api) -> None:
    report = await make(admin, "weekly", await sample(admin))
    block = blocks(report, "statements")[0]
    denied = await admin.post(f"/reports/{report['id']}/blocks/{block['id']}/write", expect=422)
    assert denied["code"] == "no_ai"


async def test_model_writes_only_what_the_report_supports(admin: Api) -> None:
    report = await make(admin, "weekly", await sample(admin))
    summary = blocks(report, "statements")[0]

    def write(session: FakeSession) -> str:
        sources = json.loads(session.prompt.split("Conclusiones:\n")[1].split("\n\nQué se pide")[0])
        lead = next(s for s in sources if "bloqueada" in s["text"])
        return answer(
            ("La integración frena al resto.", "INFERENCE", lead["evidence_ids"]),
            ("Costará 987654 euros más.", "FACT", lead["evidence_ids"]),
            ("El cliente está contento.", "FACT", ["ev_inventada"]),
        )

    llm = use(admin, write)
    path = f"/reports/{report['id']}/blocks/{summary['id']}/write"
    written = await admin.post(path, {"instruction": "Más breve"})
    block = next(b for b in written["blocks"] if b["id"] == summary["id"])
    first, second = block["items"]
    assert block["engine"] == "Modelo de prueba"
    assert first["text"] == "La integración frena al resto." and first["unverified"] == []
    assert second["unverified"] == ["987654"]
    assert "Más breve" in llm.sessions[0].prompt
    # El resto del informe no se toca.
    assert [b for b in written["blocks"] if b["id"] != summary["id"]] == [
        b for b in report["blocks"] if b["id"] != summary["id"]
    ]


async def test_a_failed_model_leaves_the_report_as_it_was(admin: Api) -> None:
    report = await make(admin, "weekly", await sample(admin))
    summary = blocks(report, "statements")[0]
    use(admin, llm_error("busy"))
    failed = await admin.post(f"/reports/{report['id']}/blocks/{summary['id']}/write", expect=503)
    assert failed["detail"]
    assert (await admin.get(f"/reports/{report['id']}"))["blocks"] == report["blocks"]


async def test_the_assistant_prepares_a_report_and_the_person_creates_it(admin: Api) -> None:
    project = await sample(admin)
    events = await ask(admin, "Prepárame el informe para el comité", project_id=project)
    [proposal] = only(events, "proposal")
    assert proposal["title"] == "Crear el informe «Portal de clientes: comité de seguimiento»"
    assert proposal["project_id"] == project and await admin.get("/reports") == []
    start, done = events[0][1], events[-1][1]
    path = f"/assistant/conversations/{start['conversation_id']}/messages/{done['id']}/proposals"
    applied = await admin.post(f"{path}/{proposal['id']}/apply")
    [report] = await admin.get("/reports")
    assert applied["result"] == report["id"] and report["template"] == "steering"

    events = await ask(admin, "Necesito un informe económico de la cartera")
    [proposal] = only(events, "proposal")
    assert proposal["project_id"] is None and ["Proyectos", "Todos (1)"] in proposal["details"]

    vera = await admin.invite("Vera", "VIEWER")
    await admin.put(f"/projects/{project}/members/{vera.me['id']}", {"role": "VIEWER"})
    events = await ask(vera, "Prepara el informe semanal", project_id=project)
    assert only(events, "proposal") == [] and "lectura" in final(events)["note"]


# ── Exportación ─────────────────────────────────────────────────────────────
# Restos de programa que nunca deben llegar a quien lee.
_LEAKS = re.compile(r"\b(?:None|nan|NaN|undefined|HealthStatus|ClaimType|ev_[0-9a-f]+)\b|\{\w*\}")


def _texts(kind: str, content: bytes) -> str:
    match kind:
        case "pdf":
            return "\n".join(p.extract_text() for p in PdfReader(io.BytesIO(content)).pages)
        case "docx":
            word = Document(io.BytesIO(content))
            cells = [c.text for t in word.tables for r in t.rows for c in r.cells]
            return "\n".join([*(p.text for p in word.paragraphs), *cells])
        case "pptx":
            deck = Presentation(io.BytesIO(content))
            shapes = [s for slide in deck.slides for s in slide.shapes]
            assert all(
                s.left >= 0
                and s.top >= 0
                and s.left + s.width <= deck.slide_width
                and s.top + s.height <= deck.slide_height
                for s in shapes
                if s.name != "Decorativo"
            )
            return "\n".join(s.text_frame.text for s in shapes if s.has_text_frame)
        case "xlsx":
            book = load_workbook(io.BytesIO(content))
            return "\n".join(
                str(c.value)
                for w in book
                for row in w.iter_rows()
                for c in row
                if c.value is not None
            )
        case _:
            return content.decode()


@pytest.mark.parametrize("kind", list(FORMATS))
async def test_every_template_exports_in_every_format(demo: Api, kind: str) -> None:
    ids = {p["code"]: p["id"] for p in await demo.get("/projects")}
    for template in report_templates().values():
        chosen = [ids["ERP"]] if "project" in template.scopes else []
        report = await make(demo, template.key, *chosen)
        text = _texts(kind, await export(demo, report, kind))
        plain = re.sub(r"\s+", " ", text)
        assert report["title"].split(":")[0] in plain
        assert not _LEAKS.search(plain), (template.key, _LEAKS.search(plain))
        for heading, block in pairwise(report["blocks"]):
            # En una diapositiva o una hoja con un solo gráfico, manda el título del gráfico.
            if heading["type"] == "heading" and (
                block["type"] != "chart" or kind not in ("pptx", "xlsx")
            ):
                assert heading["text"] in plain, (template.key, heading["text"])
        assert "demostración" in plain or "inventad" in plain


def test_the_last_value_is_not_crossed_out_by_the_target() -> None:
    above, below = 100 - 10, 100 + 19
    assert value_height(100, [], 200) == above
    # El objetivo pasa justo por donde iría el valor: se escribe debajo del punto.
    assert value_height(100, [85], 200) == below
    # Lejos no molesta, ni por arriba ni por abajo.
    assert value_height(100, [40, 160], 200) == above
    # Debajo ya no cabe, o también hay una línea: mejor encima.
    assert value_height(190, [175], 200) == 180
    assert value_height(100, [85, 125], 200) == above


@pytest.mark.parametrize(
    ("values", "unit", "ticks"),
    [
        # Medias tareas, cuartos de hora o «23 mil» para 22.500 no son marcas de un eje.
        ([0, 10], "count", (0, 5, 10)),
        ([0, 1], "hours", (0, 1)),
        ([0, 0.1], "chance", (0, 1)),
        ([0, 1], "pct", (0, 0.5, 1)),
        ([0.97, 1.05], "ratio", (0.96, 0.98, 1, 1.02, 1.04, 1.06)),
        ([20_000, 29_000], "currency", (20_000, 25_000, 30_000)),
        ([0, 1_000_000], "currency", (0, 250_000, 500_000, 750_000, 1_000_000)),
        ([1_000_000, 1_900_000], "currency", (1_000_000, 1_500_000, 2_000_000)),
    ],
)
def test_axis_marks_say_what_they_are(
    values: list[float], unit: str, ticks: tuple[float, ...]
) -> None:
    assert value_scale(values, 0, 100, zero=False, unit=unit).ticks == ticks


def test_dates_are_placed_by_the_days_between_them() -> None:
    def at(*days: int | None) -> list[float]:
        return spread(
            [
                Category(key=str(i), label="", date=day(12, d) if d else None)
                for i, d in enumerate(days)
            ],
            0,
            100,
        )

    assert at(1, 6, 11, 21) == [0, 25, 50, 100]
    # Sin fechas, o si alguna falta, a pasos iguales.
    assert at(None, None, None) == [0, 50, 100] == at(1, None, 21)
    assert at(1) == [50] and at() == []


async def test_an_empty_project_can_be_exported(admin: Api) -> None:
    project = await admin.project("Vacío")
    for template in report_templates().values():
        chosen = [project] if "project" in template.scopes else []
        report = await make(admin, template.key, *chosen)
        for kind in FORMATS:
            assert not _LEAKS.search(_texts(kind, await export(admin, report, kind)))


async def test_text_from_people_is_never_code(admin: Api) -> None:
    project = await sample(admin)
    hostile = '<script>alert(1)</script> & "=1+1" [x](javascript:alert(1))'
    await admin.task(project, "=HYPERLINK(1)", key="H", owner="Marta", planned_end="2026-12-20")
    report = await make(admin, "weekly", project, title=hostile)
    saved = await admin.patch(
        f"/reports/{report['id']}",
        {
            "version": report["version"],
            "blocks": [{"type": "text", "text": hostile}, *edits(report)],
        },
    )
    page = (await export(admin, saved, "html")).decode()
    assert "<script" not in page and "&lt;script&gt;" in page
    notes = (await export(admin, saved, "md")).decode()
    assert not re.search(r"(?<!\\)<script|(?<!\\)\]\(javascript:", notes)
    book = load_workbook(io.BytesIO(await export(admin, saved, "xlsx")))
    assert all(c.data_type != "f" for w in book for row in w.iter_rows() for c in row)
    for kind in ("pdf", "docx", "pptx"):
        assert "<script>alert(1)</script>" in re.sub(
            r"\s+", " ", _texts(kind, await export(admin, saved, kind))
        )


async def test_in_excel_a_forecast_is_a_number_that_never_reads_as_certain(demo: Api) -> None:
    report = next(r for r in await demo.get("/reports") if r["template"] == "portfolio")
    book = load_workbook(io.BytesIO(await export(demo, report, "xlsx")))
    sheet = book["Próximos hitos"]
    head = next(row for row in sheet.iter_rows() if row[0].value == "Hito")
    column = next(cell.column for cell in head if cell.value == "Probabilidad de retraso")
    chances = [
        sheet.cell(row=row, column=column)
        for row in range(head[0].row + 1, sheet.max_row)
        if sheet.cell(row=row, column=column).value is not None
    ]
    assert chances and all(isinstance(cell.value, int | float) for cell in chances)
    # Los mismos límites y las mismas palabras que en pantalla y en los demás formatos.
    assert chances[0].number_format == '[>=99.5]"más del 99 %";[>=0.5]0" %";"menos del 1 %"'
    assert [chance(v).replace("\xa0", " ") for v in (99.5, 99.4, 0.5, 0.4)] == [
        "más del 99 %",
        "99 %",
        "1 %",
        "menos del 1 %",
    ]


def test_a_header_has_room_for_all_its_lines() -> None:
    sheet = Workbook().active
    assert isinstance(sheet, Worksheet)
    row = write_table(sheet, [Column("Proyecto", 34), Column("Avance", 14)], [["Portal", 73.9]])
    write_table(sheet, [Column("Tareas abiertas vencidas", 14)], [[4]], top=row)
    assert [sheet.row_dimensions[top].height for top in (1, row)] == [18, 48]


async def test_file_names_are_safe(admin: Api) -> None:
    report = await make(admin, "weekly", await sample(admin), title='Informe "Ñandú" / 2026\n')
    response = await admin.get(f"/reports/{report['id']}/export", params={"format": "pdf"})
    assert response.headers["content-disposition"] == (
        'attachment; filename="informe-nandu-2026-2026-12-24.pdf"'
    )


async def test_the_demo_comes_with_reports(demo: Api) -> None:
    reports = await demo.get("/reports")
    assert {(r["template"], r["status"]) for r in reports} == {
        ("portfolio", "DRAFT"),
        ("steering", "FINAL"),
        ("weekly", "DRAFT"),
    }
    assert all(r["can_edit"] and r["excerpt"] for r in reports)
