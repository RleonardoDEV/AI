"""Constructores breves para los tests de los motores.

Fecha de referencia: jueves 24 de diciembre de 2026.
"""

from __future__ import annotations

import datetime as dt
from typing import Any

from app.intelligence.health.engine import ProjectData
from app.schemas.domain import BudgetRow, ResourceRow, RiskRow, TaskRow, TaskStatus

TODAY = dt.date(2026, 12, 24)


def day(month: int, number: int, year: int = 2026) -> dt.date:
    return dt.date(year, month, number)


def task(key: str, start: dt.date | None, end: dt.date | None, **extra: Any) -> TaskRow:
    deps = extra.pop("deps", ())
    return TaskRow(
        task_id=key,
        task=extra.pop("title", f"Tarea {key}"),
        planned_start=start,
        planned_end=end,
        status=extra.pop("status", TaskStatus.NOT_STARTED),
        depends_on=tuple(deps),
        **extra,
    )


def done(key: str, start: dt.date, end: dt.date, finished: dt.date, **extra: Any) -> TaskRow:
    return task(
        key, start, end, status=TaskStatus.DONE, actual_start=start, actual_end=finished, **extra
    )


def project(
    tasks: tuple[TaskRow, ...],
    *,
    resources: tuple[ResourceRow, ...] = (),
    risks: tuple[RiskRow, ...] = (),
    budget: tuple[BudgetRow, ...] = (),
    **extra: Any,
) -> ProjectData:
    return ProjectData(
        project_name="Proyecto de prueba",
        as_of=extra.pop("as_of", TODAY),
        tasks=tasks,
        resources=resources,
        risks=risks,
        budget=budget,
        **extra,
    )
