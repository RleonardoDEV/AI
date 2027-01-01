"""Pronóstico de fechas y probabilidad de retraso.

Produce una probabilidad con su explicación. Cada factor se activa por turno
sobre las mismas muestras aleatorias, así que las contribuciones suman
exactamente la probabilidad final y están en sus mismas unidades (docs/05 §4).

El resultado es reproducible: la semilla depende solo del proyecto.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import zlib
from collections.abc import Sequence
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from app.intelligence.schedule.calendar import FloatArray
from app.intelligence.schedule.network import ForwardPass, Network, forward
from app.schemas.domain import RiskRow, RiskStatus, TaskStatus

MODEL_PATH = Path(__file__).parent / "model.yaml"


@lru_cache(maxsize=1)
def load_model(path: Path = MODEL_PATH) -> dict[str, Any]:
    return yaml.safe_load(path.read_text(encoding="utf-8"))  # type: ignore[no-any-return]


@dataclass(frozen=True, slots=True)
class DelayFactor:
    key: str
    label: str
    # Puntos de probabilidad que añade (o resta) este factor.
    points: float
    detail: str


@dataclass(frozen=True, slots=True)
class MilestoneForecast:
    key: str
    title: str
    planned: dt.date
    p50: dt.date
    p80: dt.date
    delay_probability: float


@dataclass(frozen=True, slots=True)
class DateBin:
    date: dt.date
    probability: float
    cumulative: float


@dataclass(frozen=True, slots=True)
class DelayForecast:
    model_id: str
    model_version: str
    features_hash: str
    iterations: int
    tolerance_workdays: int
    as_of: dt.date
    committed_end: dt.date
    # Probabilidad, en porcentaje, de acabar más tarde de lo tolerado.
    delay_probability: float
    p10: dt.date
    p50: dt.date
    p80: dt.date
    p90: dt.date
    base_probability: float
    factors: tuple[DelayFactor, ...]
    milestones: tuple[MilestoneForecast, ...]
    histogram: tuple[DateBin, ...]
    # Fracción de simulaciones en las que cada tarea marcó la fecha final.
    criticality: dict[str, float]
    assumptions: tuple[str, ...]

    @property
    def delay_days_p50(self) -> int:
        return (self.p50 - self.committed_end).days

    @property
    def delay_days_p80(self) -> int:
        return (self.p80 - self.committed_end).days

    @property
    def next_milestone(self) -> MilestoneForecast | None:
        return self.milestones[0] if self.milestones else None


def _stream(seed: int, name: str) -> np.random.Generator:
    """Generador propio de cada tarea o riesgo.

    Añadir o quitar una tarea no altera las muestras de las demás: al comparar
    un escenario con la línea base, la diferencia es el cambio y no el azar.
    """
    return np.random.default_rng([seed, zlib.crc32(name.encode())])


def _seed(name: str) -> int:
    return zlib.crc32(name.encode())


def _history(network: Network) -> tuple[FloatArray, int]:
    """Cuánto duraron las tareas cerradas frente a lo previsto."""
    ratios = [
        (n.done_finish - n.done_start) / n.duration
        for n in network.nodes
        if n.done_finish is not None
        and n.done_start is not None
        and n.duration >= 1
        and n.row.actual_start
        and n.row.actual_end
        and n.done_finish > n.done_start
    ]
    return np.clip(np.array(ratios, dtype=np.float64), 0.25, 4.0), len(ratios)


def _duration_parameters(network: Network, model: dict[str, Any]) -> tuple[float, float, int]:
    """Mediana y dispersión del multiplicador, combinando histórico y prior."""
    config = model["duration"]
    prior_mean = float(np.log(config["prior_median"]))
    prior_sigma, weight = config["prior_sigma"], config["prior_weight"]
    ratios, count = _history(network)
    if count == 0:
        return prior_mean, prior_sigma, 0
    logs = np.log(ratios)
    mean = (weight * prior_mean + logs.sum()) / (weight + count)
    variance = (weight * prior_sigma**2 + ((logs - mean) ** 2).sum()) / (weight + count)
    return float(mean), float(np.sqrt(variance)), count


def _block_waits(
    network: Network, model: dict[str, Any], seed: int, samples: int
) -> dict[int, FloatArray]:
    config = model["blocked_wait_workdays"]
    waits: dict[int, FloatArray] = {}
    for i, node in enumerate(network.nodes):
        if node.row.status is not TaskStatus.BLOCKED:
            continue
        extra = config["age_factor"] * min(node.blocked_age or 0.0, config["age_cap"])
        low, mode, high = config["min"], config["mode"] + extra, config["max"] + extra
        waits[i] = _stream(seed, f"block:{node.key}").triangular(low, mode, high, samples)
    return waits


@dataclass(frozen=True, slots=True)
class _RiskDraw:
    delay: FloatArray
    due: float | None


def _risk_draws(
    risks: Sequence[RiskRow],
    network: Network,
    model: dict[str, Any],
    seed: int,
    samples: int,
) -> list[_RiskDraw]:
    config = model["risks"]
    draws = []
    for risk in risks:
        if not risk.is_open or risk.probability is None or risk.impact is None:
            continue
        chance = config["probability"][risk.probability.value]
        if risk.status is RiskStatus.MITIGATING:
            chance *= config["mitigating_factor"]
        happens = _stream(seed, f"risk:{risk.risk_id}").random(samples) < chance
        draws.append(
            _RiskDraw(
                delay=happens * float(config["impact_workdays"][risk.impact.value]),
                due=network.grid.finish_time(risk.due_date) if risk.due_date else None,
            )
        )
    return draws


def _project_finish(result: ForwardPass) -> FloatArray:
    return np.stack(result.finish).max(axis=0)


def _criticality(network: Network, result: ForwardPass, end: FloatArray) -> dict[str, float]:
    """Recorre cada muestra desde el final siguiendo la cadena que la retrasó."""
    count = len(network.nodes)
    on_path = [np.isclose(f, end) for f in result.finish]
    for i in range(count - 1, -1, -1):
        node = network.nodes[i]
        if node.is_done:
            continue
        for p in node.preds:
            drives = np.isclose(result.finish[p], result.resume[i])
            on_path[p] = on_path[p] | (on_path[i] & drives)
    return {
        node.key: round(float(on_path[i].mean()), 3)
        for i, node in enumerate(network.nodes)
        if not node.is_done and on_path[i].any()
    }


def _histogram(network: Network, finish: FloatArray, bins: int = 28) -> tuple[DateBin, ...]:
    """Distribución de la fecha de fin, en tramos de igual número de laborables.

    Agrupar por días naturales dejaría barras vacías en los fines de semana.
    """
    days = np.ceil(finish - 1e-9).astype(np.int64)
    low = int(np.min(days))
    # Las colas extremas dejarían casi todo el gráfico vacío: se suman al borde.
    top = int(np.percentile(days, 99))
    width = max(1, int(np.ceil((top - low + 1) / bins)))
    count = (top - low) // width + 1
    position = np.minimum((days - low) // width, count - 1)
    share = np.bincount(position, minlength=count) / len(days)
    cumulative = np.cumsum(share)
    return tuple(
        DateBin(
            date=network.grid.finish_date(low + (i + 1) * width - 1),
            probability=round(float(share[i]) * 100, 2),
            cumulative=round(float(cumulative[i]) * 100, 1),
        )
        for i in range(count)
    )


def features_hash(network: Network, risks: Sequence[RiskRow], committed: dt.date) -> str:
    """Huella de los datos de entrada: permite auditar con qué se predijo."""
    payload = {
        "as_of": str(network.as_of),
        "committed": str(committed),
        "tasks": [n.row.model_dump(mode="json") for n in network.nodes],
        "risks": [r.model_dump(mode="json") for r in risks if r.is_open],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()[:16]


def _plural(count: int, singular: str, plural: str) -> str:
    return f"{count} {singular if count == 1 else plural}"


def _factor_details(
    network: Network, risks: Sequence[RiskRow], median: float, closed: int
) -> dict[str, str]:
    opened = network.open_nodes
    late = [n for n in opened if n.planned_finish < network.now + 1e-9]
    blocked = [n for n in opened if n.row.status is TaskStatus.BLOCKED]
    ages = [n.blocked_age for n in blocked if n.blocked_age is not None]
    live = [r for r in risks if r.is_open and r.severity_score > 0]
    oldest = f", la más antigua desde hace {max(ages):.0f} días laborables" if ages else ""
    ratio = f"{np.exp(median):.2f}".replace(".", ",")
    pace = (
        f"Ritmo de {ratio}× lo previsto, medido en "
        f"{_plural(closed, 'tarea cerrada', 'tareas cerradas')}"
        if closed
        else "Todavía no hay tareas cerradas con las que medir el ritmo"
    )
    return {
        "slippage": f"{_plural(len(late), 'tarea abierta', 'tareas abiertas')} con fecha superada",
        "blocked": f"{_plural(len(blocked), 'tarea bloqueada', 'tareas bloqueadas')}{oldest}",
        "performance": pace,
        "capacity": f"{_plural(len(network.capacity), 'persona', 'personas')} con ausencias "
        "próximas o sobrecarga",
        "risks": f"{_plural(len(live), 'riesgo abierto', 'riesgos abiertos')} con probabilidad "
        "e impacto",
    }


_FACTOR_LABELS = {
    "slippage": "Retrasos ya acumulados",
    "blocked": "Tareas bloqueadas",
    "performance": "Ritmo real del equipo",
    "capacity": "Ausencias y sobrecarga",
    "risks": "Riesgos abiertos",
}


def forecast_delay(
    network: Network,
    risks: Sequence[RiskRow] = (),
    *,
    committed_end: dt.date | None,
    seed_name: str,
    iterations: int | None = None,
    tolerance_workdays: int | None = None,
) -> DelayForecast | None:
    """None si no hay plan que simular: sin fechas no se inventa un pronóstico."""
    if committed_end is None or not network.open_nodes or not network.can_be_projected:
        return None

    model = load_model()
    samples = iterations or int(model["iterations"])
    tolerance = tolerance_workdays or int(model["tolerance_workdays"])
    seed = _seed(seed_name)
    limit = network.grid.finish_time(committed_end) + tolerance

    shared = model["duration"]["shared_variance"]
    common = _stream(seed, "project").standard_normal(samples)
    normals = {
        i: np.clip(
            np.sqrt(shared) * common
            + np.sqrt(1 - shared) * _stream(seed, f"task:{n.key}").standard_normal(samples),
            -3,
            3,
        )
        for i, n in enumerate(network.nodes)
        if not n.is_done and not n.row.milestone
    }

    prior_mean = float(np.log(model["duration"]["prior_median"]))
    prior_sigma = model["duration"]["prior_sigma"]
    mean, sigma, closed = _duration_parameters(network, model)
    before = {i: np.exp(prior_mean + prior_sigma * z) for i, z in normals.items()}
    after = {i: np.exp(mean + sigma * z) for i, z in normals.items()}
    waits = _block_waits(network, model, seed, samples)
    draws = _risk_draws(risks, network, model, seed, samples)
    risk_total = np.sum([d.delay for d in draws], axis=0) if draws else np.zeros(samples)

    def probability(end: FloatArray) -> float:
        return float((end > limit + 1e-9).mean() * 100)

    final = forward(network, samples=samples, multipliers=after, block_wait=waits)
    end = _project_finish(final)
    steps = {
        "slippage": forward(network, samples=samples, multipliers=before, use_capacity=False),
        "blocked": forward(
            network, samples=samples, multipliers=before, block_wait=waits, use_capacity=False
        ),
        "performance": forward(
            network, samples=samples, multipliers=after, block_wait=waits, use_capacity=False
        ),
    }
    curve = {name: probability(_project_finish(step)) for name, step in steps.items()}
    curve["capacity"] = probability(end)
    end = end + risk_total
    curve["risks"] = probability(end)

    base = probability(
        _project_finish(forward(network, samples=samples, multipliers=before, as_planned=True))
    )
    details = _factor_details(network, risks, mean, closed)
    factors = []
    previous = base
    for name, value in curve.items():
        factors.append(
            DelayFactor(name, _FACTOR_LABELS[name], round(value - previous, 1), details[name])
        )
        previous = value

    milestones = []
    for i, node in enumerate(network.nodes):
        if not node.row.milestone or node.is_done or node.row.planned_end is None:
            continue
        extra = np.sum(
            [d.delay for d in draws if d.due is None or d.due <= node.planned_finish], axis=0
        )
        times = final.finish[i] + extra
        late = times > node.planned_finish + tolerance + 1e-9
        milestones.append(
            MilestoneForecast(
                key=node.key,
                title=node.row.task,
                planned=node.row.planned_end,
                p50=network.grid.finish_date(float(np.percentile(times, 50))),
                p80=network.grid.finish_date(float(np.percentile(times, 80))),
                delay_probability=round(float(late.mean() * 100), 1),
            )
        )
    milestones.sort(key=lambda m: (m.planned, m.key))

    p10, p50, p80, p90 = (
        network.grid.finish_date(float(p)) for p in np.percentile(end, [10, 50, 80, 90])
    )
    return DelayForecast(
        model_id=str(model["id"]),
        model_version=str(model["version"]),
        features_hash=features_hash(network, risks, committed_end),
        iterations=samples,
        tolerance_workdays=tolerance,
        as_of=network.as_of,
        committed_end=committed_end,
        delay_probability=round(curve["risks"], 1),
        p10=p10,
        p50=p50,
        p80=p80,
        p90=p90,
        base_probability=round(base, 1),
        factors=tuple(factors),
        milestones=tuple(milestones),
        histogram=_histogram(network, end),
        criticality=_criticality(network, final, _project_finish(final)),
        assumptions=(
            f"Simulación de {samples} escenarios sobre el plan actual.",
            f"Se considera retraso superar la fecha en más de {tolerance} días laborables.",
            "Las duraciones varían según el ritmo real de las tareas ya cerradas."
            if closed
            else "Sin tareas cerradas: se aplica una variabilidad estándar del 25\u00a0%.",
            "Un riesgo que se materializa retrasa el proyecto según su impacto declarado.",
        ),
    )
