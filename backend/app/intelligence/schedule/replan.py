"""Reajuste del plan: pone el trabajo pendiente en fechas que se pueden cumplir.

Es una heurística en serie con capacidad, de la misma familia que la redistribución de
Microsoft Project o el autoprogramador de Jira: ordena las tareas y coloca cada una en
el primer hueco que respeta sus dependencias y las horas libres de su responsable.

Nunca cambia quién lleva una tarea, recorta trabajo ni toca lo terminado. Cada
movimiento dice por qué, y repetirlo sobre su propio resultado no mueve nada.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum

import numpy as np

from app import formatting as fmt
from app.intelligence.grading import plural
from app.intelligence.schedule.calendar import whole_days
from app.intelligence.schedule.network import HOURS_PER_DAY, Network, Node, dedication
from app.intelligence.schedule.planner import DEFAULT_BLOCK_WAIT, Passes, project_dates
from app.intelligence.schedule.workload import OVERLOAD_PCT
from app.schemas.domain import Level, ResourceRow, TaskRow, TaskStatus

# Hasta dónde se busca hueco: unos cinco años de días laborables.
_REACH = 1300
# Tope de vueltas hasta que nada se mueve. Lo normal es que baste con una.
_ROUNDS = 8
# Diferencias de horas que son redondeo y no una sobrecarga.
_SLACK_HOURS = 0.05
_PRIORITY = {Level.HIGH: 0, Level.MEDIUM: 1, None: 1, Level.LOW: 2}


class MoveReason(StrEnum):
    # Su fecha ya ha pasado y no ha empezado.
    PAST = "past"
    # Está en curso y lo que queda acaba en otra fecha.
    PROGRESS = "progress"
    DEPENDENCY = "dependency"
    BLOCKED = "blocked"
    # Su responsable tiene esa semana ocupada con otras tareas.
    CAPACITY = "capacity"
    ABSENCE = "absence"
    EARLIER = "earlier"
    UNDATED = "undated"


# Lo que explica por qué algo no empieza ya, tuviera o no fechas.
_WAITING = (MoveReason.DEPENDENCY, MoveReason.BLOCKED, MoveReason.CAPACITY)


@dataclass(frozen=True, slots=True)
class ReplanOptions:
    # Adelanta lo que no tenga nada delante. Sin esto solo se retrasa lo necesario.
    pull_forward: bool = False
    # Tareas que no se mueven.
    keep: frozenset[str] = frozenset()


@dataclass(frozen=True, slots=True)
class Move:
    key: str
    title: str
    owner: str | None
    milestone: bool
    before: tuple[dt.date | None, dt.date | None]
    after: tuple[dt.date, dt.date]
    # Días laborables que se mueve el fin. None si no tenía fecha.
    days: int | None
    reason: MoveReason
    detail: str
    # Días de trabajo efectivo que caben en la ventana nueva. None en un hito.
    effort_days: float | None


@dataclass(frozen=True, slots=True)
class Replan:
    moves: tuple[Move, ...]
    # Tareas abiertas que se quedan como estaban.
    kept: int
    warnings: tuple[str, ...]
    assumptions: tuple[str, ...]

    def applied_to(self, tasks: Sequence[TaskRow]) -> tuple[TaskRow, ...]:
        """El plan con las fechas nuevas donde cambian."""
        moves = {m.key: m for m in self.moves}
        return tuple(
            t.model_copy(
                update={
                    "planned_start": move.after[0],
                    "planned_end": move.after[1],
                    "effort_days": move.effort_days,
                }
            )
            if (move := moves.get(t.task_id))
            else t
            for t in tasks
        )


@dataclass(slots=True)
class _Slot:
    """Sitio que le toca a una tarea, en días laborables desde el origen del plan."""

    # Cuándo empieza o se retoma el trabajo, y el primer día libre tras él.
    start: int
    done: int
    # Fin que lleva el plan. Va por detrás de `done` si acabaría antes de lo previsto.
    end: int
    reason: MoveReason | None = None
    detail: str = ""


class _Diary:
    """Agenda de una persona: horas que puede dar cada semana y las que ya tiene."""

    def __init__(self, person: ResourceRow | None, days: Sequence[dt.date]) -> None:
        self.person = person
        self.daily = HOURS_PER_DAY * dedication(person)
        self.weeks = [d - dt.timedelta(days=d.weekday()) for d in days]
        self.present = [not self._is_away(d) for d in days]
        self.room: dict[dt.date, float] = defaultdict(float)
        for week, here in zip(self.weeks, self.present, strict=True):
            self.room[week] += self.daily * here
        self.used: dict[dt.date, float] = defaultdict(float)
        self.busy: dict[dt.date, list[Node]] = defaultdict(list)

    def _is_away(self, day: dt.date) -> bool:
        # Que alguien deje el proyecto no impide planificar: se avisa aparte.
        person = self.person
        if person is None:
            return False
        if person.available_from and day < person.available_from:
            return True
        return any(a <= day <= b for a, b in person.absences)

    def spread(self, first: int, last: int, hours: float) -> dict[dt.date, float]:
        """Horas por semana si el trabajo se reparte por igual entre los días que está."""
        inside = [i for i in range(first, last) if self.present[i]] or [first]
        load: dict[dt.date, float] = defaultdict(float)
        for i in inside:
            load[self.weeks[i]] += hours / len(inside)
        return load

    def limit(self, week: dt.date) -> float:
        return self.room[week] * OVERLOAD_PCT / 100 + _SLACK_HOURS

    def clash(self, load: Mapping[dt.date, float]) -> dt.date | None:
        """Primera semana en la que no cabe.

        Una tarea que por sí sola pide más de lo que la persona puede dar cabe si no
        tiene nada más esa semana: esperar no lo arreglaría.
        """
        for week in sorted(load):
            if self.used[week] > _SLACK_HOURS and self.used[week] + load[week] > self.limit(week):
                return week
        return None

    def book(self, node: Node, load: Mapping[dt.date, float]) -> None:
        for week, hours in load.items():
            self.used[week] += hours
            self.busy[week].append(node)

    def release(self, node: Node, load: Mapping[dt.date, float]) -> None:
        for week, hours in load.items():
            self.used[week] -= hours
            self.busy[week].remove(node)


def _titles(nodes: Sequence[Node]) -> str:
    names = [f"«{n.row.task}»" for n in nodes[:2]]
    if len(nodes) > 2:
        return f"{', '.join(names)} y {plural(len(nodes) - 2, 'tarea más', 'tareas más')}"
    return " y ".join(names)


@dataclass
class _Planner:
    network: Network
    passes: Passes
    team: Mapping[str, ResourceRow]
    options: ReplanOptions
    slots: dict[int, _Slot] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.nodes = self.network.nodes
        self.now = int(self.network.now)
        self.days = self.network.grid.days(self.now, _REACH)
        self.diaries: dict[str, _Diary] = {}
        # Dónde está cada tarea antes de colocarla: primero, donde dice el plan.
        self.windows = [self._planned(n) for n in self.nodes]
        self.after: dict[int, list[int]] = defaultdict(list)
        for i, node in enumerate(self.nodes):
            for p in node.preds:
                self.after[p].append(i)
        # Todo lo que depende de cada tarea, directa o indirectamente, en un mapa de bits.
        # Los nodos vienen en orden de dependencias.
        self.below = [0] * len(self.nodes)
        for i in reversed(range(len(self.nodes))):
            for j in self.after[i]:
                self.below[i] |= 1 << j | self.below[j]

    # ── Ayudas ──────────────────────────────────────────────────────────
    def diary(self, owner: str) -> _Diary:
        if owner not in self.diaries:
            self.diaries[owner] = _Diary(self.team.get(owner), self.days)
        return self.diaries[owner]

    def _done_by(self, node: Node, start: int) -> int:
        """Primer día libre tras lo que queda de la tarea, si se retoma en `start`."""
        curve = self.network.capacity.get(node.row.owner or "")
        time = (
            float(curve.advance(np.array([float(start)]), node.remaining)[0])
            if curve
            else start + node.remaining
        )
        return max(start + 1, whole_days(time))

    def hours(self, node: Node) -> float:
        """Horas pendientes, igual que en el gráfico de carga."""
        if node.row.estimated_hours:
            return node.row.estimated_hours * (1 - node.progress)
        share = dedication(self.team.get(node.row.owner or ""))
        return node.remaining * HOURS_PER_DAY * share

    def load(self, node: Node, start: int, done: int) -> dict[dt.date, float]:
        last = min(done - self.now, _REACH)
        first = min(max(0, start - self.now), last - 1)
        return self.diary(node.row.owner or "").spread(first, last, self.hours(node))

    def ready(self, i: int) -> tuple[int, Node | None]:
        """Cuándo acaba la última de las que espera."""
        ends = [(self.slots[p].end, p) for p in self.nodes[i].preds]
        if not ends:
            return 0, None
        end, p = max(ends, key=lambda pair: pair[0])
        return end, self.nodes[p]

    def _planned(self, node: Node) -> tuple[int, int]:
        return int(node.planned_start), whole_days(node.planned_finish)

    # ── Colocación ──────────────────────────────────────────────────────
    def run(self, rank: Callable[[int], tuple[float, ...]]) -> _Planner:
        self._schedule(rank)
        self._settle(rank)
        if self.options.pull_forward:
            self._advance()
            self._settle(rank)
        return self

    def _settle(self, rank: Callable[[int], tuple[float, ...]]) -> None:
        """Repite desde lo encontrado hasta que nada se mueve.

        Lo que ya está empezado no se aparta, pero puede estar esperando a otra tarea:
        hasta colocarla no se sabe qué semanas ocupará. La segunda vuelta sí lo sabe.
        """
        for _ in range(_ROUNDS):
            found = self.slots
            for i, slot in found.items():
                if self._can_move(i) and not self.nodes[i].row.milestone:
                    self.windows[i] = slot.start, slot.end
            begun = {i: s for i, s in found.items() if self._can_move(i) and self._is_begun(i)}
            self._schedule(rank, begun)
            is_stable = True
            for i, slot in self.slots.items():
                if (slot.start, slot.end) == (found[i].start, found[i].end):
                    # Si no se ha movido, vale el motivo que ya tenía.
                    self.slots[i] = found[i]
                else:
                    is_stable = False
            if is_stable:
                return

    def _is_begun(self, i: int) -> bool:
        return 0 < self.nodes[i].progress < 1

    def _can_move(self, i: int) -> bool:
        node = self.nodes[i]
        started = node.row.status is TaskStatus.IN_PROGRESS and not node.row.milestone
        return not (node.is_done or node.key in self.options.keep or started)

    def _schedule(
        self, rank: Callable[[int], tuple[float, ...]], expected: Mapping[int, _Slot] | None = None
    ) -> None:
        """Coloca todo desde cero. `expected`: sitio que se guarda a lo ya empezado."""
        self.slots, self.diaries = {}, {}
        expected = dict(expected or {})
        for i, slot in expected.items():
            self._book(i, slot)
        waiting: dict[int, int] = {}
        for i, node in enumerate(self.nodes):
            if node.is_done:
                assert node.done_start is not None and node.done_finish is not None
                end = whole_days(node.done_finish)
                self.slots[i] = _Slot(int(node.done_start), end, end)
            elif node.key in self.options.keep:
                self._hold(i)
            elif node.row.status is TaskStatus.IN_PROGRESS and not node.row.milestone:
                # Ya está en marcha: no espera a nadie ni se aparta.
                self._continue(i)
        for i, node in enumerate(self.nodes):
            if i not in self.slots:
                waiting[i] = sum(p not in self.slots for p in node.preds)
        ready = [i for i, count in waiting.items() if count == 0]
        while ready:
            # Lo que ya se empezó pasa delante: no se deja a medias por algo nuevo.
            i = min(ready, key=lambda k: (self.nodes[k].progress == 0, rank(k)))
            ready.remove(i)
            if i in expected:
                self._release(i, expected.pop(i))
            # Lo que depende de esta tarea se moverá con ella: no puede quitarle el sitio.
            later = [k for k in expected if self.below[i] >> k & 1]
            for k in later:
                self._release(k, expected[k])
            slot = self._place(i, early=False)
            for k in later:
                self._book(k, expected[k])
            self._put(i, slot)
            for j in self.after[i]:
                if j in waiting:
                    waiting[j] -= 1
                    if waiting[j] == 0:
                        ready.append(j)

    def _advance(self) -> None:
        """Lleva cada tarea al primer hueco libre, sin retrasar a nadie."""
        movable = [i for i in range(len(self.nodes)) if self._can_move(i)]
        has_moved = True
        while has_moved:
            has_moved = False
            for i in movable:
                current = self.slots[i]
                self._release(i, current)
                found = self._place(i, early=True)
                is_better = (found.end, found.start) < (current.end, current.start)
                has_moved |= is_better
                self._put(i, found if is_better else current)

    def _put(self, i: int, slot: _Slot) -> None:
        self.slots[i] = slot
        self._book(i, slot)

    def _takes_time(self, i: int, slot: _Slot) -> bool:
        row = self.nodes[i].row
        return row.owner is not None and not row.milestone and slot.done > self.now

    def _book(self, i: int, slot: _Slot) -> None:
        if self._takes_time(i, slot):
            node = self.nodes[i]
            self.diary(node.row.owner or "").book(node, self.load(node, slot.start, slot.done))

    def _release(self, i: int, slot: _Slot) -> None:
        if self._takes_time(i, slot):
            node = self.nodes[i]
            self.diary(node.row.owner or "").release(node, self.load(node, slot.start, slot.done))

    def _hold(self, i: int) -> None:
        start, end = self.windows[i]
        self._put(i, _Slot(start, end, end))

    def _continue(self, i: int) -> None:
        node = self.nodes[i]
        done = self._done_by(node, self.now)
        end = done if self.options.pull_forward else max(done, self.windows[i][1])
        self._put(i, _Slot(self.now, done, end, MoveReason.PROGRESS, self._left(node)))

    def _left(self, node: Node) -> str:
        days = max(1, round(node.remaining))
        left = fmt.quantity(round(100 * (1 - node.progress)), "pct")
        return f"Queda un {left}: {plural(days, 'día de trabajo', 'días de trabajo')}."

    def _place(self, i: int, *, early: bool) -> _Slot:
        """Primer sitio en el que cabe. Con `early`, aunque sea antes de lo previsto."""
        node = self.nodes[i]
        return self._mark(i) if node.row.milestone else self._fit(i, early=early)

    def _mark(self, i: int) -> _Slot:
        """Un hito se cumple cuando acaba lo que espera. No se adelanta."""
        node = self.nodes[i]
        planned = self.windows[i][1]
        ready, before = self.ready(i)
        slot = _Slot(planned, planned, planned)
        if planned < self.now + 1:
            slot = self._late(node, self.now + 1)
        if ready > slot.end and before is not None:
            slot = _Slot(ready, ready, ready, MoveReason.DEPENDENCY, self._waits(before, ready))
        return slot

    def _late(self, node: Node, time: int) -> _Slot:
        anchor = node.row.planned_start or node.row.planned_end
        if anchor is None:
            return _Slot(time, time, time, MoveReason.UNDATED, "No tenía fechas.")
        detail = (
            f"Su fecha, el {fmt.day_month(anchor)}, ya ha pasado."
            if node.row.milestone
            else f"Debía haber empezado el {fmt.day_month(anchor)}."
        )
        return _Slot(time, time, time, MoveReason.PAST, detail)

    def _waits(self, before: Node, ready: int) -> str:
        end = self.network.grid.finish_date(ready)
        verb = "se cumple" if before.row.milestone else "acaba"
        return f"Espera a «{before.row.task}», que {verb} el {fmt.day_month(end)}."

    def _fit(self, i: int, *, early: bool) -> _Slot:
        node = self.nodes[i]
        row, grid = node.row, self.network.grid
        start, end = self.windows[i]
        planned_start = self._planned(node)[0]
        is_blocked = row.status is TaskStatus.BLOCKED
        begun = node.progress > 0
        floor = self.now if begun or early else start
        slot = _Slot(floor, floor, floor)
        if (row.planned_start or row.planned_end) is None or (
            planned_start < self.now and not begun
        ):
            slot = self._late(node, max(floor, self.now))
        back = self.now + int(DEFAULT_BLOCK_WAIT)
        if is_blocked and back > slot.start:
            detail = (
                "Está bloqueada: se cuenta con retomarla el "
                f"{fmt.day_month(grid.start_date(back))}."
            )
            slot = _Slot(back, back, back, MoveReason.BLOCKED, detail)
        ready, before = self.ready(i)
        if ready > slot.start and before is not None:
            detail = self._waits(before, ready)
            slot = _Slot(ready, ready, ready, MoveReason.DEPENDENCY, detail)
        if row.owner and not begun:
            self._find_room(node, slot)
        slot.done = slot.end = self._done_by(node, slot.start)
        if not early and (begun or slot.start == start):
            slot.end = max(slot.end, end)
        if slot.start < planned_start and not begun:
            slot.reason = MoveReason.EARLIER
            slot.detail = (
                f"Puede empezar en cuanto acabe «{before.row.task}»."
                if before is not None and ready == slot.start
                else "Nada le impide empezar antes."
            )
        return slot

    def _find_room(self, node: Node, slot: _Slot) -> None:
        """Retrasa el inicio hasta que su responsable esté y tenga horas."""
        name = node.row.owner or ""
        diary, first = self.diary(name), slot.start
        while slot.start - self.now < _REACH - 1:
            offset = slot.start - self.now
            if not diary.present[offset]:
                back = next((k for k in range(offset, _REACH) if diary.present[k]), None)
                if back is None:
                    break
                slot.start = self.now + back
                slot.reason = MoveReason.ABSENCE
                slot.detail = f"{name} no está hasta el {fmt.day_month(self.days[back])}."
                continue
            load = self.load(node, slot.start, self._done_by(node, slot.start))
            week = diary.clash(load)
            if week is None:
                return
            slot.start += 1
            slot.reason = MoveReason.CAPACITY
            others = [n for n in diary.busy[week] if n is not node]
            slot.detail = (
                f"{name} tiene ocupada la semana del {fmt.day_month(week)} con {_titles(others)}."
            )
        # Sin hueco en años: mejor una fecha con aviso que ninguna.
        slot.start = first

    # ── Resultado ───────────────────────────────────────────────────────
    def cost(self) -> tuple[int, int, int]:
        """Lo mejor es acabar antes; a igualdad, mover menos."""
        slips = [
            max(0, self.slots[i].end - self._planned(n)[1])
            for i, n in enumerate(self.nodes)
            if not n.is_done
        ]
        return max(s.end for s in self.slots.values()), sum(slips), sum(s > 0 for s in slips)

    def move(self, i: int) -> Move | None:
        node, slot = self.nodes[i], self.slots[i]
        row, grid = node.row, self.network.grid
        if node.is_done or node.key in self.options.keep:
            return None
        planned_start, planned_end = self._planned(node)
        # Lo que ya empezó conserva su inicio: solo cambia cuándo acaba.
        begun = row.status is TaskStatus.IN_PROGRESS or node.progress > 0
        undated = row.planned_end is None
        same_start = begun or slot.start == planned_start or row.milestone
        if same_start and slot.end == planned_end and not undated:
            return None
        end = grid.finish_date(slot.end)
        if row.milestone:
            start = end
        elif begun and row.planned_start and row.planned_start <= self.network.as_of:
            start = row.planned_start
        else:
            start = grid.start_date(slot.start)
        reason, detail = self._explain(node, slot, moved_start=not same_start)
        return Move(
            key=node.key,
            title=row.task,
            owner=row.owner,
            milestone=row.milestone,
            before=(row.planned_start, row.planned_end),
            after=(start, end),
            days=None if undated else slot.end - planned_end,
            reason=reason,
            detail=detail,
            effort_days=None if row.milestone else round(node.work_days, 8),
        )

    def _explain(self, node: Node, slot: _Slot, *, moved_start: bool) -> tuple[MoveReason, str]:
        row = node.row
        if row.planned_end is None:
            missing = "fechas" if row.planned_start is None else "fecha de fin"
            guess = (
                ""
                if row.milestone or row.estimated_hours or row.effort_days
                else " ni horas: se cuenta un día"
            )
            waits = slot.detail if slot.reason in _WAITING else ""
            return MoveReason.UNDATED, f"No tenía {missing}{guess}. {waits}".rstrip()
        person = self.team.get(row.owner or "")
        first, last = self.days[slot.start - self.now], self.network.grid.finish_date(slot.done)
        away = [
            (a, b)
            for a, b in (person.absences if person and not row.milestone else ())
            if a <= last and b >= first
        ]
        note = ""
        if away:
            start, end = away[0]
            period = (
                f"el {fmt.day_month(start)}"
                if start == end
                else f"del {fmt.day_month(start)} al {fmt.day_month(end)}"
            )
            note = f"{row.owner} no está {period}."
        if slot.reason is None or (slot.reason is MoveReason.PROGRESS and away):
            reason = MoveReason.ABSENCE if away else MoveReason.PROGRESS
            return reason, " ".join(filter(None, (slot.detail or self._left(node), note)))
        return slot.reason, " ".join(filter(None, (slot.detail, note if moved_start else "")))


def _by_slack(planner: _Planner) -> Callable[[int], tuple[float, ...]]:
    """Primero lo que tiene que empezar antes para no mover el fin."""

    def rank(i: int) -> tuple[float, ...]:
        node = planner.nodes[i]
        urgency = _PRIORITY[node.row.priority]
        return round(planner.passes.latest_start(i), 3), urgency, node.planned_start, i

    return rank


def _by_priority(planner: _Planner) -> Callable[[int], tuple[float, ...]]:
    """Primero lo que el equipo ha marcado como más importante."""

    def rank(i: int) -> tuple[float, ...]:
        node = planner.nodes[i]
        latest = round(planner.passes.latest_start(i), 3)
        urgency = 0 if node.row.critical else _PRIORITY[node.row.priority]
        return urgency, latest, node.planned_start, i

    return rank


def _task_warnings(planner: _Planner, i: int) -> list[str]:
    node, slot = planner.nodes[i], planner.slots[i]
    row, person = node.row, planner.team.get(node.row.owner or "")
    notes = []
    if node.key in planner.options.keep:
        ready, before = planner.ready(i)
        if slot.done <= planner.now:
            notes.append(f"«{row.task}» está fijada en una fecha que ya ha pasado.")
        elif before is not None and ready > slot.start:
            notes.append(
                f"«{row.task}» está fijada y empieza antes de que acabe «{before.row.task}»."
            )
    if row.owner is None or slot.done <= planner.now:
        return notes
    load = planner.load(node, slot.start, slot.done)
    diary = planner.diary(row.owner)
    if any(hours > diary.limit(week) for week, hours in load.items()):
        daily = planner.hours(node) / max(1, slot.done - slot.start)
        notes.append(
            f"«{row.task}» pide {fmt.quantity(daily, 'hours')} al día y {row.owner} puede dar "
            f"{fmt.quantity(diary.daily, 'hours')}: hay que repartirla o darle más plazo."
        )
    end = planner.network.grid.finish_date(slot.done)
    if person and person.available_to and end > person.available_to:
        notes.append(
            f"{row.owner} deja el proyecto el {fmt.day_month(person.available_to)} y "
            f"«{row.task}» acaba después: hay que reasignarla."
        )
    return notes


def _crowded(planner: _Planner) -> list[str]:
    """Quien seguirá sobrecargado porque ya lleva varias tareas a la vez."""
    notes = []
    for name, diary in sorted(planner.diaries.items()):
        weeks = [w for w, used in diary.used.items() if used > diary.limit(w)]
        fixed = dict.fromkeys(n.key for w in weeks for n in diary.busy[w] if len(diary.busy[w]) > 1)
        if fixed:
            nodes = [n for n in planner.nodes if n.key in fixed]
            notes.append(
                f"{name} seguirá por encima de su capacidad "
                f"{plural(len(weeks), 'semana', 'semanas')}: {_titles(nodes)} coinciden y no se "
                "pueden mover."
            )
    return notes


def _warnings(planner: _Planner) -> list[str]:
    nodes = [(i, n) for i, n in enumerate(planner.nodes) if not n.is_done and not n.row.milestone]
    notes = [note for i, _ in nodes for note in _task_warnings(planner, i)]
    notes += _crowded(planner)
    unowned = sum(not n.row.owner for _, n in nodes)
    if unowned:
        notes.append(
            f"{plural(unowned, 'tarea no tiene', 'tareas no tienen')} responsable: no se puede "
            "comprobar si cabe en su agenda."
        )
    return notes


def _assumptions(network: Network, options: ReplanOptions) -> tuple[str, ...]:
    notes = [
        "Cada tarea conserva a su responsable y sus días de trabajo.",
        "Semana laboral de lunes a viernes, con los festivos del espacio y las ausencias "
        "del equipo.",
        f"Se admite hasta un {fmt.quantity(OVERLOAD_PCT, 'pct')} de carga por semana.",
    ]
    if any(n.row.status is TaskStatus.BLOCKED for n in network.open_nodes):
        notes.append(
            f"Lo bloqueado se retoma en {plural(int(DEFAULT_BLOCK_WAIT), 'día', 'días')} "
            "laborables."
        )
    notes.append(
        "Se adelanta lo que no espera a nadie. Los hitos no se adelantan."
        if options.pull_forward
        else "No se adelanta nada: solo se retrasa lo necesario."
    )
    return tuple(notes)


def replan(
    network: Network,
    resources: Sequence[ResourceRow] = (),
    options: ReplanOptions | None = None,
) -> Replan:
    """Fechas nuevas para lo que queda por hacer. No modifica nada."""
    options = options or ReplanOptions()
    if not network.open_nodes:
        return Replan((), 0, (), ())
    passes = project_dates(network)
    team = {r.resource: r for r in resources}
    attempts = []
    # Ninguna regla de orden gana siempre: se prueban dos y se queda la mejor.
    for rule in (_by_slack, _by_priority):
        planner = _Planner(network, passes, team, options)
        attempts.append(planner.run(rule(planner)))
    best = min(attempts, key=lambda a: a.cost())

    moves = [m for i in range(len(best.nodes)) if (m := best.move(i)) is not None]
    moves.sort(key=lambda m: (m.after, m.key))
    return Replan(
        moves=tuple(moves),
        kept=len(network.open_nodes) - len(moves),
        warnings=tuple(_warnings(best)),
        assumptions=_assumptions(network, options),
    )
