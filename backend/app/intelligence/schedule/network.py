"""Red de tareas y paso hacia delante, compartidos por CPM y Monte Carlo.

Hay un solo paso hacia delante. La proyección determinista es ese mismo paso con
una única muestra y sin variabilidad, de modo que el Gantt y la simulación nunca
pueden contar historias distintas.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from typing import Literal

import numpy as np

from app import formatting as fmt
from app.intelligence.schedule.calendar import ROUNDING, FloatArray, TimeGrid, WorkCalendar
from app.schemas.domain import ResourceRow, TaskRow, TaskStatus

HOURS_PER_DAY = 8.0
# Avance máximo que se atribuye a una tarea abierta sin porcentaje declarado:
# "casi terminada" no es "terminada".
_MAX_INFERRED_PROGRESS = 0.9
# Una ausencia deja un ritmo casi nulo, para que la curva siga siendo creciente. Ha de
# quedar muy por debajo del margen de redondeo, o las vacaciones sumarían un día.
_NO_CAPACITY = 1e-9
# Media jornada de holgura al decidir si las horas caben en una ventana.
_FITS = 0.5
_HORIZON_DAYS = 2600

ProgressSource = Literal["status", "declared", "hours", "elapsed", "none"]


@dataclass(frozen=True, slots=True)
class PlanIssue:
    """Defecto del plan que afecta al cálculo. Se reporta, no se corrige."""

    kind: str
    task_key: str | None
    detail: str


@dataclass(frozen=True, slots=True)
class CapacityWindow:
    """Tramo de fechas en el que una persona rinde a otro ritmo (0 = ausente)."""

    start: dt.date
    end: dt.date
    rate: float


@dataclass(frozen=True, slots=True)
class Adjustments:
    """Cambios de un escenario What-If. La red base no lleva ninguno."""

    # Clave de tarea → días laborables de espera añadidos.
    hold: Mapping[str, float] = field(default_factory=dict)
    # Clave de tarea → multiplicador del trabajo pendiente.
    effort: Mapping[str, float] = field(default_factory=dict)
    # Responsable → tramos con otra capacidad.
    capacity: Mapping[str, tuple[CapacityWindow, ...]] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class Node:
    row: TaskRow
    preds: tuple[int, ...]
    planned_start: float
    planned_finish: float
    duration: float
    # Días de trabajo efectivo que pide la tarea entera. Es la ventana planificada,
    # salvo que esta ya cuente con ausencias de su responsable.
    work_days: float
    progress: float
    progress_source: ProgressSource
    done_start: float | None = None
    done_finish: float | None = None
    # Días laborables que lleva bloqueada. None si no se conoce la fecha.
    blocked_age: float | None = None
    hold: float = 0.0
    effort: float = 1.0
    # Ventana de la línea base de referencia, para medir el avance contra ella.
    reference: tuple[float, float] | None = None

    @property
    def key(self) -> str:
        return self.row.task_id

    @property
    def has_dates(self) -> bool:
        """Sin ellas, `planned_start` y `planned_finish` son un supuesto y no el plan."""
        return bool(self.row.planned_start or self.row.planned_end)

    @property
    def window(self) -> tuple[float, float]:
        """Fechas contra las que se mide si se va al día."""
        return self.reference or (self.planned_start, self.planned_finish)

    @property
    def is_done(self) -> bool:
        return self.row.status is TaskStatus.DONE

    @property
    def remaining(self) -> float:
        """Lo que queda, en días de trabajo efectivo de su responsable."""
        return self.work_days * (1 - self.progress) * self.effort


@dataclass(frozen=True, slots=True)
class CapacityCurve:
    """Trabajo acumulado que una persona puede hacer desde hoy.

    Durante una ausencia la curva se aplana: el trabajo iniciado no avanza y el
    fin se desplaza exactamente los días que falta.
    """

    times: FloatArray
    work: FloatArray

    def advance(self, start: FloatArray, amount: FloatArray | float) -> FloatArray:
        done = np.interp(start, self.times, self.work)
        # Lo que cabe justo antes de una ausencia no la cruza por un redondeo.
        return np.interp(done + np.maximum(amount - ROUNDING, 0.0), self.work, self.times)

    def available(self, start: float, end: float) -> float:
        """Días de trabajo efectivo entre dos momentos."""
        first, last = np.interp([start, max(start, end)], self.times, self.work)
        return float(last - first)


@dataclass(frozen=True)
class Network:
    grid: TimeGrid
    as_of: dt.date
    now: float
    nodes: tuple[Node, ...]
    issues: tuple[PlanIssue, ...]
    capacity: Mapping[str, CapacityCurve] = field(default_factory=dict)

    @property
    def index(self) -> dict[str, int]:
        return {n.key: i for i, n in enumerate(self.nodes)}

    @property
    def open_nodes(self) -> list[Node]:
        return [n for n in self.nodes if not n.is_done]

    @cached_property
    def supposed(self) -> frozenset[str]:
        """Tareas cuya fecha prevista no sale de nada que esté escrito en el plan.

        Sin fechas propias hay que saber cuánto dura y detrás de qué va. Si falta algo, se
        calcula como si pudiera empezar ya: sirve para no ignorarla, no como previsión suya.
        """
        found: set[str] = set()
        # Van en orden: lo que una tarea tiene delante ya está mirado.
        for node in self.nodes:
            row = node.row
            if node.has_dates or (node.is_done and row.actual_end):
                continue
            lasts = row.milestone or row.estimated_hours or row.effort_days
            before = [self.nodes[p].key for p in node.preds]
            if not lasts or not before or not found.isdisjoint(before):
                found.add(node.key)
        return frozenset(found)

    @property
    def can_be_projected(self) -> bool:
        """False si de nada de lo pendiente se sabe cuándo: el fin sería inventado."""
        pending = self.open_nodes
        return not pending or any(n.key not in self.supposed for n in pending)


@dataclass(frozen=True, slots=True)
class ForwardPass:
    """Comienzo, reanudación y fin de cada tarea en cada muestra."""

    start: list[FloatArray]
    resume: list[FloatArray]
    finish: list[FloatArray]


def _progress(
    task: TaskRow, start: float, work_days: float, now: float
) -> tuple[float, ProgressSource]:
    """Fracción completada, con el origen de la cifra."""
    if (known := _known_progress(task)) is not None:
        return known
    if task.status is TaskStatus.IN_PROGRESS and work_days > 0:
        elapsed = (now - start) / work_days
        return float(np.clip(elapsed, 0.0, _MAX_INFERRED_PROGRESS)), "elapsed"
    return 0.0, "none"


def _known_progress(task: TaskRow) -> tuple[float, ProgressSource] | None:
    """Avance que se deduce de los datos de la tarea, sin mirar el calendario."""
    if task.status is TaskStatus.DONE:
        return 1.0, "status"
    if task.progress_pct is not None:
        return min(task.progress_pct / 100, 0.99), "declared"
    if task.status is TaskStatus.NOT_STARTED:
        return 0.0, "status"
    if task.estimated_hours and task.actual_hours is not None:
        return min(task.actual_hours / task.estimated_hours, _MAX_INFERRED_PROGRESS), "hours"
    return None


def _planned_window(
    task: TaskRow, grid: TimeGrid, now: float, issues: list[PlanIssue]
) -> tuple[float, float, float]:
    """(inicio, fin, duración) planificados en el eje de días laborables."""
    from_hours = max(1.0, float(np.ceil((task.estimated_hours or 0) / HOURS_PER_DAY)))

    if task.milestone:
        anchor = task.planned_end or task.planned_start
        time = grid.finish_time(anchor) if anchor else now + 1
        return time, time, 0.0

    start = grid.start_time(task.planned_start) if task.planned_start else None
    finish = grid.finish_time(task.planned_end) if task.planned_end else None

    if start is None and finish is None:
        issues.append(PlanIssue("no_dates", task.task_id, "Sin fechas planificadas."))
        return now, now + from_hours, from_hours
    if start is None:
        assert finish is not None
        return finish - from_hours, finish, from_hours
    if finish is None:
        return start, start + from_hours, from_hours
    if finish <= start:
        if task.planned_start and task.planned_end and task.planned_end < task.planned_start:
            issues.append(
                PlanIssue("inverted_dates", task.task_id, "La fecha de fin es anterior al inicio.")
            )
        return start, start + 1, 1.0
    return start, finish, finish - start


def _topological_order(
    tasks: dict[str, TaskRow], preds: dict[str, list[str]], issues: list[PlanIssue]
) -> list[str]:
    """Orden de cálculo. Un ciclo se corta y se reporta; nunca bloquea."""
    keys = list(tasks)
    position = {k: i for i, k in enumerate(keys)}
    pending = {k: set(preds[k]) for k in keys}
    successors: dict[str, list[str]] = {k: [] for k in keys}
    for key, items in preds.items():
        for p in items:
            successors[p].append(key)

    ready = [k for k in keys if not pending[k]]
    order: list[str] = []
    placed: set[str] = set()
    while len(order) < len(keys):
        if not ready:
            # Todo lo que queda está en un ciclo o depende de uno. Se corta por
            # la tarea con menos dependencias sin resolver.
            stuck = min(
                (k for k in keys if k not in placed), key=lambda k: (len(pending[k]), position[k])
            )
            others = fmt.join([f"«{tasks[k].task}»" for k in sorted(pending[stuck])])
            issues.append(
                PlanIssue(
                    "dependency_cycle",
                    stuck,
                    f"Dependencia circular con {others}. Se ignora para calcular.",
                )
            )
            preds[stuck] = [p for p in preds[stuck] if p not in pending[stuck]]
            pending[stuck].clear()
            ready.append(stuck)
        key = ready.pop(0)
        if key in placed:
            continue
        placed.add(key)
        order.append(key)
        for s in successors[key]:
            if key in pending[s]:
                pending[s].discard(key)
                if not pending[s]:
                    ready.append(s)
    return order


def dedication(person: ResourceRow | None) -> float:
    """Parte de la jornada que dedica al proyecto, de 0 a 1."""
    return min(person.allocation_pct or 100, 100) / 100 if person else 1.0


def _capacity_curves(
    resources: Sequence[ResourceRow],
    extra: Mapping[str, tuple[CapacityWindow, ...]],
    grid: TimeGrid,
    now: float,
) -> dict[str, CapacityCurve]:
    """Curva solo para quien no rinde al ritmo previsto en algún momento."""
    rates = {r.resource: min(1.0, 100 / max(100.0, r.allocation_pct or 0)) for r in resources}
    windows: dict[str, list[CapacityWindow]] = {name: [] for name in (*rates, *extra)}
    for person in resources:
        windows[person.resource] += [CapacityWindow(a, b, 0.0) for a, b in person.absences]
    for name, added in extra.items():
        windows[name] += added

    curves: dict[str, CapacityCurve] = {}
    for name, items in windows.items():
        rate = rates.get(name, 1.0)
        daily = np.full(_HORIZON_DAYS, rate)
        for window in items:
            first = max(0, int(grid.start_time(window.start) - now))
            last = int(grid.finish_time(window.end) - now)
            if last > first:
                # Multiplica: una ausencia dentro de un tramo lento sigue siendo ausencia.
                daily[first:last] *= max(window.rate, _NO_CAPACITY)
        if np.all(daily == 1.0):
            continue
        curves[name] = CapacityCurve(
            times=now + np.arange(_HORIZON_DAYS + 1, dtype=np.float64),
            work=np.concatenate(([0.0], np.cumsum(daily))),
        )
    return curves


def _work_days(
    task: TaskRow,
    start: float,
    finish: float,
    now: float,
    person: ResourceRow | None,
    curve: CapacityCurve | None,
) -> float:
    """Días de trabajo efectivo que pide la tarea.

    Una ventana de tres semanas con una de vacaciones puede estar bien pensada o no.
    Lo dicen las horas: si caben en los días en que la persona está, el plan ya lo
    había tenido en cuenta y no hay que retrasarlo otra vez.
    """
    if task.effort_days:
        return task.effort_days
    if curve is None or not task.is_open or not task.estimated_hours or finish <= now:
        return finish - start
    spent, ahead = max(0.0, now - start), curve.available(max(now, start), finish)
    needed = task.estimated_hours / (HOURS_PER_DAY * dedication(person))
    known = _known_progress(task)
    # Sin avance conocido se supone que hasta hoy se ha trabajado al ritmo previsto.
    left = needed * (1 - known[0]) if known else needed - spent
    return spent + ahead if left <= ahead + _FITS else finish - start


def build_network(
    tasks: Sequence[TaskRow],
    as_of: dt.date,
    *,
    resources: Sequence[ResourceRow] = (),
    calendar: WorkCalendar | None = None,
    adjustments: Adjustments | None = None,
    reference: Mapping[str, tuple[dt.date, dt.date]] | None = None,
) -> Network:
    calendar = calendar or WorkCalendar()
    adjustments = adjustments or Adjustments()
    issues: list[PlanIssue] = []
    active = [t for t in tasks if t.status is not TaskStatus.CANCELLED]
    known = {t.task_id for t in active}
    cancelled = {t.task_id for t in tasks} - known

    dates = [d for t in active for d in (t.planned_start, t.actual_start, t.planned_end) if d]
    grid = calendar.grid(min([*dates, as_of]))
    now = grid.start_time(as_of)

    preds: dict[str, list[str]] = {}
    for task in active:
        kept = []
        for dep in dict.fromkeys(task.depends_on):
            if dep == task.task_id:
                issues.append(PlanIssue("dependency_cycle", dep, "La tarea depende de sí misma."))
            elif dep in known:
                kept.append(dep)
            elif dep not in cancelled:
                detail = f"Depende de «{dep}», que no existe."
                issues.append(PlanIssue("missing_dependency", task.task_id, detail))
        preds[task.task_id] = kept

    by_key = {t.task_id: t for t in active}
    order = _topological_order(by_key, preds, issues)
    position = {k: i for i, k in enumerate(order)}
    team = {r.resource: r for r in resources}
    leaves = {r.resource: r.available_to for r in resources if r.available_to}
    # Con lo que el plan podía contar: sin los cambios del escenario que se simula.
    curves = _capacity_curves(resources, {}, grid, now)

    nodes: list[Node] = []
    for key in order:
        task = by_key[key]
        start, finish, duration = _planned_window(task, grid, now, issues)
        person = team.get(task.owner or "")
        work_days = (
            0.0
            if task.milestone
            else _work_days(task, start, finish, now, person, curves.get(task.owner or ""))
        )
        progress, source = _progress(task, start, work_days, now)
        done_start = done_finish = None
        if task.status is TaskStatus.DONE:
            if task.actual_end is None:
                issues.append(PlanIssue("done_without_end", key, "Terminada sin fecha de fin."))
            end_day = task.actual_end or min(task.planned_end or as_of, as_of)
            done_finish = grid.finish_time(end_day)
            begin = task.actual_start or task.planned_start
            done_start = min(grid.start_time(begin) if begin else done_finish, done_finish)
        elif (
            (leave := leaves.get(task.owner or ""))
            and task.planned_end
            and leave < task.planned_end
        ):
            issues.append(
                PlanIssue(
                    "owner_unavailable",
                    key,
                    f"{task.owner} deja el proyecto el {fmt.short_date(leave)}, "
                    "antes del fin previsto.",
                )
            )
        window = (reference or {}).get(key)
        blocked_age = None
        if task.status is TaskStatus.BLOCKED and task.blocked_since:
            blocked_age = max(0.0, now - grid.start_time(task.blocked_since))
        nodes.append(
            Node(
                row=task,
                preds=tuple(position[p] for p in preds[key]),
                planned_start=start,
                planned_finish=finish,
                duration=duration,
                work_days=work_days,
                progress=progress,
                progress_source=source,
                done_start=done_start,
                done_finish=done_finish,
                blocked_age=blocked_age,
                hold=adjustments.hold.get(key, 0.0),
                effort=adjustments.effort.get(key, 1.0),
                reference=(
                    (grid.start_time(window[0]), grid.finish_time(window[1])) if window else None
                ),
            )
        )

    return Network(
        grid=grid,
        as_of=as_of,
        now=now,
        nodes=tuple(nodes),
        issues=tuple(issues),
        capacity=(
            _capacity_curves(resources, adjustments.capacity, grid, now)
            if adjustments.capacity
            else curves
        ),
    )


def forward(
    network: Network,
    *,
    samples: int = 1,
    multipliers: Mapping[int, FloatArray] | None = None,
    block_wait: Mapping[int, FloatArray] | None = None,
    use_capacity: bool = True,
    as_planned: bool = False,
) -> ForwardPass:
    """Calcula comienzo y fin de cada tarea en `samples` escenarios.

    Con `as_planned` se ignora el estado real y se parte del plan original. Es
    el punto de partida con el que se mide cuánto aporta cada factor de retraso.
    """
    now = np.full(samples, network.now)
    never = np.full(samples, -np.inf)
    starts: list[FloatArray] = []
    resumes: list[FloatArray] = []
    finishes: list[FloatArray] = []

    for i, node in enumerate(network.nodes):
        if node.done_finish is not None:
            assert node.done_start is not None
            starts.append(np.full(samples, node.done_start))
            resumes.append(starts[-1])
            finishes.append(np.full(samples, node.done_finish))
            continue

        ready = never
        for p in node.preds:
            ready = np.maximum(ready, finishes[p])
        factor = multipliers[i] if multipliers and i in multipliers else 1.0
        curve = network.capacity.get(node.row.owner or "") if use_capacity else None

        if as_planned:
            begin = np.maximum(ready, node.planned_start)
            ahead = max(0.0, node.planned_finish - max(node.planned_start, network.now))
            starts.append(begin)
            resumes.append(begin)
            finishes.append(begin + (node.duration - ahead) + ahead * factor)
            continue

        if node.row.milestone:
            # Un hito abierto y ya vencido no puede cumplirse antes de hoy.
            time = np.maximum(np.maximum(ready, node.planned_finish), network.now + 1) + node.hold
            starts.append(time)
            resumes.append(time)
            finishes.append(time)
            continue

        work = node.remaining * factor
        status = node.row.status
        begun = status is not TaskStatus.NOT_STARTED and node.progress > 0
        # Quien ya empezó sigue desde hoy; quien no, respeta su inicio previsto.
        # Sin esto, estar bloqueada podría adelantar una tarea futura.
        floor = network.now if begun or status is TaskStatus.IN_PROGRESS else node.planned_start
        resume = np.maximum(now, floor)
        if status is TaskStatus.BLOCKED:
            wait = block_wait[i] if block_wait and i in block_wait else 0.0
            resume = np.maximum(resume, now + wait)
        if status is not TaskStatus.IN_PROGRESS:
            resume = np.maximum(resume, ready)
        resume = resume + node.hold

        real_start = node.row.actual_start or node.row.planned_start
        if begun and real_start:
            starts.append(np.minimum(np.full(samples, network.grid.start_time(real_start)), resume))
        else:
            starts.append(resume)
        resumes.append(resume)
        finishes.append(curve.advance(resume, work) if curve else resume + work)

    return ForwardPass(starts, resumes, finishes)
