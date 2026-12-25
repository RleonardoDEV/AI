"""Objetivos de la demostración. El punto de partida sale del histórico, no se inventa."""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.dev.demo.portfolio import CARMEN, DIEGO, ELENA
from app.intelligence.goals import KeyResult, Reading, value_at_start
from app.intelligence.kpi.catalog import builtin_kpis
from app.models import AppUser, Goal, Project
from app.services.goals import write_results
from app.services.kpis import MetricHistory, combined_history
from app.services.snapshots import load_history

_WEEK = dt.timedelta(days=7)


class _Builder:
    def __init__(self, history: Mapping[Any, Any], people: Mapping[str, AppUser], today: dt.date):
        self.history, self.people, self.today = history, people, today
        self.kpis = builtin_kpis()

    def goal(
        self,
        name: str,
        why: str,
        owner: str,
        projects: Sequence[Project],
        weeks: tuple[int, int],
        results: Sequence[KeyResult],
        *,
        is_portfolio: bool = False,
    ) -> Goal:
        """`weeks`: cuándo empieza y cuándo acaba, en semanas desde hoy."""
        person, tenant_id = self.people[owner], projects[0].tenant_id
        starts_on = self.today + weeks[0] * _WEEK
        past: MetricHistory = combined_history(projects, self.history)
        goal = Goal(
            tenant_id=tenant_id,
            name=name,
            description=why,
            owner_id=person.id,
            created_by=person.id,
            starts_on=starts_on,
            ends_on=self.today + weeks[1] * _WEEK,
            scope=[] if is_portfolio else [str(p.id) for p in projects],
        )
        write_results(goal, [self._started(r, past, starts_on) for r in results])
        return goal

    def _started(self, result: KeyResult, past: MetricHistory, starts_on: dt.date) -> KeyResult:
        if result.kpi is None or starts_on > self.today:
            return result
        start = value_at_start(self.kpis[result.kpi], {}, past, starts_on)
        return result.model_copy(update={"start": start})

    def measured(self, key: str, target: float, name: str | None = None) -> KeyResult:
        kpi = self.kpis[key]
        identifier = f"kr{key.replace('_', '')}"[:32]
        return KeyResult(
            id=identifier, name=name or kpi.name, unit=kpi.unit, kpi=key, target=target
        )

    def noted(
        self, identifier: str, name: str, unit: str, target: float, values: Mapping[int, float]
    ) -> KeyResult:
        """Lo que alguien ha ido anotando: semanas hacia atrás y valor."""
        log = tuple(
            Reading(on=self.today - weeks * _WEEK, value=value)
            for weeks, value in sorted(values.items(), reverse=True)
        )
        first = log[0].value
        return KeyResult(id=identifier, name=name, unit=unit, start=first, target=target, log=log)


async def add_goals(
    db: AsyncSession,
    projects: Mapping[str, Project],
    people: Mapping[str, AppUser],
    today: dt.date,
) -> None:
    everything = list(projects.values())
    history = await load_history(db, [p.id for p in everything], before=today)
    make = _Builder(history, people, today)
    closed = make.goal(
        "Dejar el almacén listo para la automatización",
        "Cerrar la obra y la instalación eléctrica antes de que lleguen los equipos.",
        ELENA,
        [projects["ALMACEN"]],
        (-9, -3),
        [
            make.measured("progress", 45, "Avance de la primera mitad"),
            make.measured("on_time_delivery", 95),
        ],
    )
    _close(closed, today, {"progress": 48.1, "on_time_delivery": 100.0})
    db.add_all(
        [
            make.goal(
                "Cumplir las fechas que prometemos",
                "Menos sorpresas de última hora: que lo planificado se entregue cuando toca.",
                CARMEN,
                everything,
                (-8, 5),
                [
                    make.measured("on_time_delivery", 90),
                    make.measured("delay_probability", 20),
                    make.measured("milestones_hit", 90),
                ],
                is_portfolio=True,
            ),
            make.goal(
                "Terminar la migración sin cortes",
                "Mover los sistemas que quedan y mantener el ritmo que llevamos.",
                DIEGO,
                [projects["NUBE"]],
                (-10, 4),
                [
                    make.measured("progress", 100),
                    make.measured("delay_probability", 15),
                    make.noted(
                        "krcortes", "Horas de corte del servicio", "hours", 0, {10: 6, 5: 2, 1: 1}
                    ),
                ],
            ),
            make.goal(
                "Clientes que volverían a trabajar con nosotros",
                "Lo que opinan se pregunta en cada entrega. Aquí se anota la media.",
                CARMEN,
                [projects["PORTAL"], projects["RESERVAS"], projects["SEDE"]],
                (-9, 8),
                [
                    make.noted(
                        "krencuesta",
                        "Satisfacción de los clientes (sobre 10)",
                        "number",
                        8.5,
                        {9: 7.6, 6: 7.7, 3: 7.9, 1: 8.0},
                    ),
                    make.noted(
                        "krrenovadas", "Contratos renovados", "count", 6, {9: 2, 4: 3, 1: 4}
                    ),
                ],
            ),
            make.goal(
                "Certificar la ISO 27001 a la primera",
                "Llegar a la auditoría externa sin no conformidades graves abiertas.",
                ELENA,
                [projects["ISO"]],
                (2, 16),
                [make.measured("progress", 100)],
            ),
            closed,
        ]
    )


def _close(goal: Goal, today: dt.date, finals: Mapping[str, float]) -> None:
    write_results(
        goal,
        [
            KeyResult.model_validate(r).model_copy(update={"final": finals[r["kpi"]]})
            for r in goal.results
        ],
    )
    goal.closed_at = dt.datetime.combine(today - 3 * _WEEK, dt.time(9), dt.UTC)
