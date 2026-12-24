"""Intercambio con Excel: importar con vista previa y exportar para ida y vuelta.

La importación nunca borra por omisión: una columna que no está en el fichero no
vacía el dato que ya había, y una fila ausente solo se elimina si se pide.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import io
import zipfile
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from openpyxl import Workbook
from openpyxl.utils.exceptions import InvalidFileException
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app import labels
from app.errors import InvalidError
from app.ingestion.excel.mapping import SchemaMappingError, load_mapping
from app.ingestion.excel.parser import ParseResult, parse_workbook
from app.intelligence.health.engine import ProjectData
from app.models import BudgetEntry, IngestionRun, Project, Resource, Risk, Task, utcnow
from app.schemas.domain import TaskRow, TaskStatus
from app.services.sheets import Column, write_table

MAX_BYTES = 10 * 1024 * 1024
# Un .xlsx es un zip: uno pequeño puede descomprimirse en gigas.
_MAX_UNCOMPRESSED = 200 * 1024 * 1024
_MAX_ROWS = 20_000


@dataclass(frozen=True, slots=True)
class _Target:
    model: Any
    # Campo de la fila que la identifica y su columna en la base.
    row_key: str
    column_key: str
    # Campo canónico → columna de la base, si se llaman distinto.
    renames: dict[str, str]


_TARGETS: dict[str, _Target | None] = {
    "project_plan": _Target(Task, "task_id", "key", {"task_id": "key", "task": "title"}),
    "risks": _Target(Risk, "risk_id", "key", {"risk_id": "key"}),
    "resources": _Target(Resource, "resource", "name", {"resource": "name"}),
    # Las partidas no tienen identificador: se sustituyen todas.
    "budget": None,
}
SOURCES = tuple(_TARGETS)


@dataclass(frozen=True, slots=True)
class SourceChange:
    """Qué pasaría al aplicar un bloque del fichero."""

    source: str
    result: ParseResult
    created: tuple[str, ...]
    updated: tuple[str, ...]
    unchanged: int
    # Están en el proyecto y no en el fichero.
    absent: tuple[str, ...]


def _check_archive(payload: bytes) -> None:
    if len(payload) > MAX_BYTES:
        raise InvalidError(f"El fichero supera los {MAX_BYTES // 1024 // 1024} MB.")
    try:
        with zipfile.ZipFile(io.BytesIO(payload)) as archive:
            size = sum(info.file_size for info in archive.infolist())
    except zipfile.BadZipFile as exc:
        raise InvalidError("El fichero no es un Excel válido (.xlsx).") from exc
    if size > _MAX_UNCOMPRESSED:
        raise InvalidError("El fichero es demasiado grande al descomprimirlo.")


def _scale_progress(rows: Sequence[Any]) -> tuple[Any, ...]:
    """Excel guarda «50 %» como 0,5. La escala se decide por columna, no por celda."""
    values = [r.progress_pct for r in rows if r.progress_pct is not None]
    finished = [r.progress_pct for r in rows if r.status is TaskStatus.DONE]
    is_fraction = (
        bool(values) and max(values) <= 1 and (any(0 < v < 1 for v in values) or 1 in finished)
    )
    if not is_fraction:
        return tuple(rows)
    return tuple(
        r
        if r.progress_pct is None
        else r.model_copy(update={"progress_pct": round(r.progress_pct * 100, 2)})
        for r in rows
    )


def read_workbook(payload: bytes) -> dict[str, ParseResult]:
    """Detecta qué contiene el libro. Una hoja solo alimenta un bloque."""
    _check_archive(payload)
    found: dict[str, ParseResult] = {}
    problems: list[str] = []
    for source in SOURCES:
        try:
            found[source] = parse_workbook(payload, load_mapping(source))
        except SchemaMappingError as exc:
            problems.append(str(exc))
        except (InvalidFileException, KeyError, ValueError, OSError) as exc:
            raise InvalidError("No se puede leer el fichero. Ábrelo en Excel y guárdalo.") from exc
    best: dict[str, str] = {}
    for source, result in found.items():
        current = best.get(result.sheet_name)
        if current is None or len(result.column_map) > len(found[current].column_map):
            best[result.sheet_name] = source
    found = {source: found[source] for source in SOURCES if source in best.values()}
    if not found:
        raise InvalidError(
            "No se reconoce ninguna hoja. Descarga la plantilla para ver las columnas esperadas."
        )
    for source, result in found.items():
        if len(result.rows) > _MAX_ROWS:
            raise InvalidError(f"La hoja «{result.sheet_name}» supera las {_MAX_ROWS} filas.")
        if source == "project_plan":
            found[source] = _replace_rows(result, _scale_progress(result.rows))
    return found


def _replace_rows(result: ParseResult, rows: tuple[Any, ...]) -> ParseResult:
    return ParseResult(
        mapping_name=result.mapping_name,
        sheet_name=result.sheet_name,
        header_row=result.header_row,
        rows=rows,
        quarantined=result.quarantined,
        column_map=result.column_map,
        missing_columns=result.missing_columns,
        unmapped_headers=result.unmapped_headers,
    )


def _values(row: Any, target: _Target, fields: Sequence[str]) -> dict[str, Any]:
    """Columnas de la base para una fila. Solo lo que el fichero trae."""
    data = {}
    for field in fields:
        value = getattr(row, field)
        if isinstance(value, tuple):
            value = list(value)
        data[target.renames.get(field, field)] = value
    return data


def _fields(result: ParseResult) -> list[str]:
    missing = set(result.missing_columns)
    model = type(result.rows[0]) if result.rows else None
    if model is None:
        return []
    contract = {c.field for c in load_mapping(result.mapping_name).columns}
    return [f for f in model.model_fields if f in contract and f not in missing]


async def _existing(db: AsyncSession, target: _Target, project: Project) -> dict[str, Any]:
    rows = await db.scalars(select(target.model).where(target.model.project_id == project.id))
    return {getattr(r, target.column_key): r for r in rows}


async def preview_changes(
    db: AsyncSession, project: Project, results: dict[str, ParseResult]
) -> list[SourceChange]:
    changes = []
    for source, result in results.items():
        target = _TARGETS[source]
        if target is None:
            created = tuple(str(r.item) for r in result.rows)  # type: ignore[attr-defined]
            changes.append(SourceChange(source, result, created, (), 0, ()))
            continue
        current = await _existing(db, target, project)
        fields = _fields(result)
        created_keys, updated_keys, unchanged, seen = [], [], 0, set()
        for row in result.rows:
            key = getattr(row, target.row_key)
            seen.add(key)
            item = current.get(key)
            if item is None:
                created_keys.append(key)
            elif any(getattr(item, k) != v for k, v in _values(row, target, fields).items()):
                updated_keys.append(key)
            else:
                unchanged += 1
        absent = tuple(k for k in current if k not in seen)
        changes.append(
            SourceChange(
                source, result, tuple(created_keys), tuple(updated_keys), unchanged, absent
            )
        )
    return changes


async def apply_import(
    db: AsyncSession,
    project: Project,
    results: dict[str, ParseResult],
    *,
    filename: str,
    payload: bytes,
    user_id: Any,
    remove_absent: bool,
    quarantine_limit: float,
) -> None:
    """Aplica los bloques elegidos. No confirma: lo hace quien llama."""
    digest = hashlib.sha256(payload).hexdigest()
    now = utcnow()
    unreliable = set(project.unreliable_sources or ())
    for source, result in results.items():
        target = _TARGETS[source]
        if target is None:
            await db.execute(delete(BudgetEntry).where(BudgetEntry.project_id == project.id))
            for row in result.rows:
                db.add(
                    BudgetEntry(
                        tenant_id=project.tenant_id, project_id=project.id, **row.model_dump()
                    )
                )
        else:
            current = await _existing(db, target, project)
            fields = _fields(result)
            seen = set()
            for position, row in enumerate(result.rows, start=1):
                key = getattr(row, target.row_key)
                if key in seen:
                    # Identificador repetido: manda la primera aparición.
                    continue
                seen.add(key)
                item = current.get(key)
                if item is None:
                    item = target.model(tenant_id=project.tenant_id, project_id=project.id)
                    db.add(item)
                for name, value in _values(row, target, fields).items():
                    setattr(item, name, value)
                if target.model is Task:
                    item.position = float(position)
            if remove_absent:
                for key, item in current.items():
                    if key not in seen:
                        await db.delete(item)
        if result.quarantine_ratio > quarantine_limit:
            unreliable.add(source)
        else:
            unreliable.discard(source)
        project.sources = {
            **(project.sources or {}),
            source: {"filename": filename, "at": now.isoformat()},
        }
        db.add(
            IngestionRun(
                tenant_id=project.tenant_id,
                project_id=project.id,
                source=source,
                filename=filename,
                content_hash=digest,
                valid_rows=len(result.rows),
                quarantined_rows=len(result.quarantined),
                report={"sheet": result.sheet_name, "reasons": result.reasons()},
                user_id=user_id,
            )
        )
    project.unreliable_sources = sorted(unreliable)


# ── Exportación ─────────────────────────────────────────────────────────────
def _yes_no(value: bool) -> str:
    return "Sí" if value else "No"


def _task_line(t: TaskRow) -> tuple[Any, ...]:
    return (
        t.task_id,
        t.task,
        t.phase,
        t.owner,
        labels.TASK_STATUS[t.status],
        labels.LEVEL[t.priority] if t.priority else None,
        t.progress_pct,
        t.planned_start,
        t.planned_end,
        t.actual_start,
        t.actual_end,
        t.estimated_hours,
        t.actual_hours,
        _yes_no(t.milestone),
        _yes_no(t.critical),
        ", ".join(t.depends_on) or None,
        t.blocked_since,
        t.blocked_reason,
    )


_Lines = Callable[[ProjectData], list[tuple[Any, ...]]]
_SHEETS: tuple[tuple[str, tuple[Column, ...], _Lines], ...] = (
    (
        "Tareas",
        (
            Column("ID", 10),
            Column("Tarea", 46),
            Column("Fase", 20),
            Column("Responsable", 20),
            Column("Estado", 13),
            Column("Prioridad", 11),
            Column("Avance (%)", 11),
            Column("Inicio Planificado", 13, "date"),
            Column("Fin Planificado", 13, "date"),
            Column("Inicio Real", 13, "date"),
            Column("Fin Real", 13, "date"),
            Column("Horas Estimadas", 11, "hours"),
            Column("Horas Reales", 11, "hours"),
            Column("Hito", 8),
            Column("Critica", 9),
            Column("Depende De", 18),
            Column("Bloqueada Desde", 13, "date"),
            Column("Motivo del Bloqueo", 40),
        ),
        lambda data: [_task_line(t) for t in data.tasks],
    ),
    (
        "Riesgos",
        (
            Column("ID", 10),
            Column("Descripcion", 60, wrap=True),
            Column("Categoria", 18),
            Column("Probabilidad", 13),
            Column("Impacto", 11),
            Column("Estado", 13),
            Column("Responsable", 20),
            Column("Mitigacion", 60, wrap=True),
            Column("Fecha Identificacion", 14, "date"),
            Column("Fecha Limite", 13, "date"),
        ),
        lambda data: [
            (
                r.risk_id,
                r.description,
                r.category,
                labels.LEVEL[r.probability] if r.probability else None,
                labels.LEVEL[r.impact] if r.impact else None,
                labels.RISK_STATUS[r.status],
                r.owner,
                r.mitigation,
                r.identified_on,
                r.due_date,
            )
            for r in data.risks
        ],
    ),
    (
        "Equipo",
        (
            Column("Nombre", 24),
            Column("Rol", 22),
            Column("Dedicacion", 12),
            Column("Disponible Desde", 13, "date"),
            Column("Disponible Hasta", 13, "date"),
            Column("Dias Ausencia", 11),
            Column("Recurso Clave", 11),
        ),
        lambda data: [
            (
                p.resource,
                p.role,
                p.allocation_pct,
                p.available_from,
                p.available_to,
                p.absence_days,
                _yes_no(p.key_resource),
            )
            for p in data.resources
        ],
    ),
    (
        "Presupuesto",
        (
            Column("Concepto", 40),
            Column("Categoria", 20),
            Column("Periodo", 12),
            Column("Importe Planificado", 15, "currency"),
            Column("Importe Real", 15, "currency"),
            Column("Horas Planificadas", 12, "hours"),
            Column("Horas Reales", 12, "hours"),
            Column("Moneda", 9),
        ),
        lambda data: [
            (
                b.item,
                b.category,
                b.period,
                b.planned_amount,
                b.actual_amount,
                b.planned_hours,
                b.actual_hours,
                b.currency,
            )
            for b in data.budget
        ],
    ),
    (
        "Registro",
        (
            Column("ID", 10),
            Column("Tipo", 12),
            Column("Título", 56, wrap=True),
            Column("Estado", 12),
            Column("Severidad", 11),
            Column("Responsable", 20),
            Column("Abierta", 13, "date"),
            Column("Límite", 13, "date"),
            Column("Cerrada", 13, "date"),
            Column("Impacto (días)", 11),
            Column("Impacto (coste)", 13, "currency"),
        ),
        lambda data: [
            (
                i.item_id,
                labels.REGISTER_KIND[i.kind],
                i.title,
                labels.REGISTER_STATUS[i.status],
                labels.LEVEL[i.severity] if i.severity else None,
                i.owner,
                i.raised_on,
                i.due_date,
                i.closed_on,
                i.impact_days,
                i.impact_cost,
            )
            for i in data.register or ()
        ],
    ),
)


def export_workbook(data: ProjectData) -> bytes:
    """Libro con las cabeceras que la propia importación reconoce."""
    book = Workbook()
    book.remove(book.active)
    for name, columns, lines in _SHEETS:
        sheet = book.create_sheet(name)
        rows = lines(data)
        write_table(sheet, columns, rows)
        sheet.freeze_panes = "C2"
        if rows:
            sheet.auto_filter.ref = sheet.dimensions
    buffer = io.BytesIO()
    book.save(buffer)
    return buffer.getvalue()


def template_workbook(today: dt.date) -> bytes:
    """Plantilla vacía, con una tarea de ejemplo que enseña el formato."""
    example = TaskRow(
        task_id="T-1",
        task="Ejemplo: bórrame",
        phase="Diseño",
        owner="Nombre",
        status=TaskStatus.NOT_STARTED,
        planned_start=today,
        planned_end=today + dt.timedelta(days=7),
        estimated_hours=24,
    )
    return export_workbook(ProjectData(project_name="Plantilla", as_of=today, tasks=(example,)))
