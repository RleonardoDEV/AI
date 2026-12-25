"""De una frase a la definición de un gráfico, sin modelo de lenguaje.

Reconoce de qué se habla, cómo se quiere repartir y qué se mide. No pretende
entender cualquier cosa: si no identifica los datos, devuelve None y se dice.
"""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any

from app.charts.fields import DatasetDef, datasets
from app.charts.library import chart_library
from app.charts.spec import ChartSpec
from app.intelligence.kpi.catalog import Kpi
from app.intelligence.rag.search import normalize, terms

# Palabras que delatan el conjunto de datos, de más a menos específicas.
_DATASETS: tuple[tuple[str, str], ...] = (
    ("milestones", r"hitos?"),
    ("risks", r"riesgos?"),
    ("issues", r"incidencias?|problemas?|errores|defectos?|bugs?"),
    ("changes", r"cambios?|peticion\w*"),
    ("decisions", r"decision\w*"),
    ("workload", r"cargas?|ocupacion|capacidad"),
    ("budget", r"presupuestos?|gastos?|costes?|costos?|partidas?|dinero|importes?"),
    ("tasks", r"tareas?|trabajos?|actividad\w*|horas"),
    ("people", r"personas?|equipos?|recursos?"),
    ("projects", r"proyectos?|cartera"),
)
_TYPES: tuple[tuple[str, str], ...] = (
    ("heatmap", r"mapa de calor|matriz"),
    ("scatter", r"dispersion|burbujas?|frente a"),
    ("share", r"tarta|pastel|donut|rosco|circular|reparto|proporcion|porcentaje de cada"),
    ("area", r"area"),
    ("line", r"lineas?|curva"),
    ("list", r"lista(?:do)?|detalle"),
    ("table", r"tabla"),
    ("hbar", r"barras horizontales|ranking"),
    ("bar", r"barras?|columnas?|histograma"),
)
# Cómo se pide cada campo además de por su nombre.
_SYNONYMS = {
    "owner": r"responsables?|personas?|quien|miembros?",
    "phase": r"fases?|etapas?",
    "status": r"estados?|situacion",
    "priority": r"prioridad\w*",
    "project": r"proyectos?",
    "client": r"clientes?",
    "program": r"tipos? de proyecto",
    "manager": r"direccion|jef\w+ de proyecto",
    "category": r"categorias?|tipos?",
    "severity": r"gravedad|severidad",
    "probability": r"probabilidad",
    "impact": r"impacto",
    "role": r"roles?|funcion\w*|perfil\w*",
    "health": r"salud|semaforo",
}
_TIME = {"week": r"semanas?|semanal", "month": r"mes(?:es)?|mensual", "quarter": r"trimestres?"}
_TREND = r"evolucion|tendencia|historico|a lo largo|cada semana|semana a semana|progresion"
_FLAGS = {
    "open": r"abiert[oa]s?|pendientes?|sin (?:cerrar|terminar)",
    "overdue": r"vencid[oa]s?|atrasad[oa]s?|fuera de plazo|retrasad[oa]s?",
    "on_critical_path": r"ruta critica",
}
_KPI_WORDS = {
    "progress": r"avance|progreso|completado",
    "delay_probability": r"probabilidad de retraso|riesgo de retraso",
    "spi": r"\bspi\b",
    "cpi": r"\bcpi\b",
}
_NUMBERS = {
    "tasks": (
        ("remaining_hours", r"horas (?:pendientes|que quedan|restantes)|trabajo pendiente"),
        ("actual_hours", r"horas (?:reales|dedicadas|consumidas)"),
        ("estimated_hours", r"horas"),
        ("delay_days", r"dias de retraso"),
        ("blocked_days", r"dias bloquead\w+"),
    ),
    "risks": (("exposure", r"exposicion"),),
    "changes": (("impact_cost", r"coste|importe"), ("impact_days", r"dias|plazo")),
}


def _has(pattern: str, text: str) -> bool:
    return re.search(rf"\b(?:{pattern})\b", text) is not None


def _splits_like(spec: ChartSpec, asked: list[dict[str, Any]]) -> bool:
    """Si el gráfico reparte ya por todo lo que se pide. Una semana es una semana, sea la
    de fin prevista o la de fin real."""
    known = datasets()[spec.dataset].fields
    split = {d.field for d in (spec.x, spec.series) if d} | set(spec.columns)
    has_time = any(known[field].kind == "date" for field in split if field in known)
    return all(has_time if "grain" in d else d["field"] in split for d in asked)


def _from_library(text: str) -> ChartSpec | None:
    """Pedir un gráfico de la galería por su nombre es la petición más clara.

    Si además se dice cómo repartirlo, tiene que ser así: «tareas por responsable y
    estado» no es «Estado de las tareas».
    """
    if _has(r"riesgos?", text) and _has("probabilidad", text) and _has("impacto", text):
        return chart_library()["risk_matrix"].spec
    wanted = set(terms(text))
    best: tuple[int, ChartSpec] | None = None
    for item in chart_library().values():
        name = set(terms(item.name))
        if not name or not name <= wanted or (best is not None and len(name) <= best[0]):
            continue
        if _splits_like(item.spec, _dimensions(datasets()[item.spec.dataset], text)):
            best = (len(name), item.spec)
    return best[1] if best and best[0] >= 2 else None


def _dimensions(dataset: DatasetDef, text: str) -> list[dict[str, Any]]:
    """Campos tras «por», en el orden en que se piden."""
    found: list[tuple[int, dict[str, Any]]] = []
    # Mirando sin consumir: en «por responsable y estado» el segundo empieza dentro del primero.
    for match in re.finditer(r"\b(?:por|segun|y|cada|entre)\s+(?=((?:\w+\s*){1,4}))", text):
        tail = match[1]
        for key, pattern in _SYNONYMS.items():
            if key in dataset.fields and re.match(rf"(?:{pattern})\b", tail):
                found.append((match.start(), {"field": key}))
        if dataset.default_date:
            for grain, pattern in _TIME.items():
                if re.match(rf"(?:{pattern})\b", tail):
                    found.append((match.start(), {"field": dataset.default_date, "grain": grain}))
    unique: dict[str, dict[str, Any]] = {}
    for _, dimension in sorted(found, key=lambda pair: pair[0]):
        unique.setdefault(dimension["field"], dimension)
    return list(unique.values())[:2]


def _filters(dataset: DatasetDef, text: str, people: Iterable[str]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = [
        {"field": key, "values": [True]}
        for key, pattern in _FLAGS.items()
        if key in dataset.fields and _has(pattern, text)
    ]
    if dataset.key == "tasks" and _has(r"bloquead\w+", text) and "dias bloquead" not in text:
        result.append({"field": "status", "values": ["BLOCKED"]})
    if _has(r"sin responsable|sin asignar", text) and "owner" in dataset.fields:
        result.append({"field": "owner", "op": "empty"})
    name_field = "owner" if "owner" in dataset.fields else "title"
    if dataset.key in ("tasks", "risks", "issues", "changes", "decisions", "people", "workload"):
        names = [p for p in people if _mentions(text, p)]
        if names:
            result.append({"field": name_field, "values": names})
    window = re.search(r"\b(ultim|proxim)\w+\s+(\d+\s+)?(dia|semana|mes)\w*", text)
    if window and dataset.default_date:
        days = int(window[2] or 1) * {"dia": 1, "semana": 7, "mes": 30}[window[3]]
        op = "last_days" if window[1] == "ultim" else "next_days"
        result.append({"field": dataset.default_date, "op": op, "values": [days]})
    return result


def _mentions(text: str, person: str) -> bool:
    """Por el nombre completo o por el de pila."""
    name = normalize(person)
    return _has(re.escape(name), text) or _has(re.escape(name.split()[0]), text)


def _kpis_in(text: str, kpis: Mapping[str, Kpi]) -> list[str]:
    found = [k for k, pattern in _KPI_WORDS.items() if k in kpis and _has(pattern, text)]
    wanted = set(terms(text))
    for key, kpi in kpis.items():
        name = set(terms(kpi.name))
        if key not in found and name and name <= wanted:
            found.append(key)
    return found


def _type(text: str) -> str | None:
    return next((kind for kind, pattern in _TYPES if _has(pattern, text)), None)


def _kpi_chart(text: str, keys: list[str], chosen: str | None) -> dict[str, Any]:
    """KPIs: evolución si se habla de tiempo; si no, comparación entre proyectos."""
    if chosen == "scatter" and len(keys) >= 2:
        measures = [{"kpi": k} for k in keys[:2]]
        return {
            "type": "scatter",
            "dataset": "projects",
            "x": {"field": "project"},
            "measures": measures,
        }
    by_project = _has(r"por proyectos?|cada proyecto|proyectos|compar\w+", text)
    if _has(_TREND, text) or chosen in ("line", "area") or not by_project:
        spec: dict[str, Any] = {
            "type": chosen if chosen in ("line", "area", "bar") else "line",
            "dataset": "history",
            "x": {"field": "date"},
            "measures": [{"kpi": k} for k in keys[: 1 if by_project else 3]],
        }
        if by_project:
            spec["series"] = {"field": "project"}
        return spec
    return {
        "type": chosen if chosen in ("bar", "table") else "hbar",
        "dataset": "projects",
        "x": {"field": "project"},
        "measures": [{"kpi": keys[0]}],
    }


def _record_chart(
    dataset: DatasetDef, text: str, chosen: str | None, people: Iterable[str]
) -> dict[str, Any]:
    dimensions = _dimensions(dataset, text)
    spec: dict[str, Any] = {"dataset": dataset.key, "filters": _filters(dataset, text, people)}
    if chosen == "list" or (chosen == "table" and not dimensions):
        names = ("title", "project", "status", "owner", "planned_end", "severity", "due_date")
        columns = [n for n in names if n in dataset.fields][:6]
        return spec | {"type": "list", "columns": columns, "limit": 20}

    if dataset.key == "budget":
        spec["measures"] = [
            {"field": "planned_amount", "agg": "sum"},
            {"field": "actual_amount", "agg": "sum"},
        ]
    elif dataset.key == "workload":
        spec["measures"] = [{"field": "hours", "agg": "sum"}]
        dimensions = dimensions or [{"field": "title"}, {"field": "week", "grain": "week"}]
        chosen = chosen or ("heatmap" if len(dimensions) == 2 else None)
    else:
        numbers = _NUMBERS.get(dataset.key, ())
        field = next((f for f, pattern in numbers if _has(pattern, text)), None)
        agg = "mean" if _has(r"medi[ao]s?|promedio", text) else "sum"
        spec["measures"] = [{"field": field, "agg": agg}] if field else [{"agg": "count"}]
        if dataset.key == "risks" and chosen == "heatmap" and len(dimensions) < 2:
            dimensions = [{"field": "probability"}, {"field": "impact"}]

    if not dimensions:
        if _has(_TREND, text) and dataset.default_date:
            dimensions = [{"field": dataset.default_date}]
        else:
            default = {"budget": "category", "people": "role", "milestones": "status"}
            dimensions = [{"field": default.get(dataset.key, "status")}]
    spec["x"] = dimensions[0]
    if len(dimensions) > 1 and dataset.key != "budget":
        spec["series"] = dimensions[1]

    is_time = dataset.fields[dimensions[0]["field"]].kind == "date"
    if is_time and _has(r"acumulad\w+", text):
        spec["cumulative"] = True
    if chosen is None or chosen in ("scatter", "table"):
        many = dimensions[0]["field"] in ("owner", "project", "phase", "title", "category")
        chosen = "line" if is_time and spec.get("cumulative") else "hbar" if many else "bar"
    if chosen == "share" and (len(dimensions) > 1 or dataset.key == "budget"):
        chosen = "hbar"
        spec["measures"] = spec["measures"][:1]
    if chosen in ("line", "area") and not is_time:
        chosen = "bar"
    if chosen == "heatmap" and "series" not in spec:
        chosen = "bar"
    return spec | {"type": chosen}


def suggest_chart(
    question: str, kpis: Mapping[str, Kpi], people: Iterable[str] = ()
) -> ChartSpec | None:
    """La mejor definición para lo que se pide, o None si no se reconoce."""
    text = normalize(question)
    if spec := _from_library(text):
        return spec
    chosen, keys = _type(text), _kpis_in(text, kpis)
    names = [key for key, pattern in _DATASETS if _has(pattern, text)]
    # «Avance por proyecto» habla de un KPI; «tareas por proyecto», de tareas.
    if keys and not set(names) - {"projects", "people"}:
        return ChartSpec.model_validate(_kpi_chart(text, keys, chosen))
    if not names:
        return None
    dataset = datasets()[names[0]]
    if dataset.key == "projects":
        spec_raw = {
            "type": chosen if chosen in ("share", "bar") else "bar",
            "dataset": "projects",
            "x": {"field": "health"},
        }
        return ChartSpec.model_validate(spec_raw)
    return ChartSpec.model_validate(_record_chart(dataset, text, chosen, people))
