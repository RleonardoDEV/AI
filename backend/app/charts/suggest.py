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
    ("changes", r"cambios?(?: de alcance)?|peticion\w*"),
    ("decisions", r"decision\w*"),
    ("workload", r"(?:cargas?(?: de trabajo)?|ocupacion|capacidad)(?: del equipo)?"),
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
    "role": r"rol(?:es)?|funcion\w*|perfil\w*",
    "health": r"salud|semaforo",
}
_TIME = {"week": r"semanas?|semanal", "month": r"mes(?:es)?|mensual", "quarter": r"trimestr\w+"}
_EVERY = {"week": r"semanal(?:es)?", "month": r"mensual(?:es)?", "quarter": r"trimestral(?:es)?"}
# Lo que se dice de una cosa y por lo que se reparte: «gravedad de las incidencias».
_TRAITS = ("status", "priority", "severity", "category", "health")
_TREND = r"evolucion|tendencia|historico|a lo largo|cada semana|semana a semana|progresion"
_FLAGS = {
    "open": r"abiert[oa]s?|pendientes?|sin (?:cerrar|terminar)|proxim[oa]s? (?=hitos?|tareas?)",
    "overdue": r"vencid[oa]s?|atrasad[oa]s?|fuera de plazo|retrasad[oa]s?",
    "on_critical_path": r"(?:en la )?ruta critica",
    "critical": r"(?<!ruta )critic[oa]s?",
}
_DONE = r"(?:cerrad|terminad|completad|acabad|finalizad|resuelt|cumplid)[oa]s?"
_DOING = r"en (?:curso|marcha)"
_BLOCKED = r"bloquead\w+"
_NOBODY = r"sin (?:responsable|asignar)"
_SEVERE = r"alt[oa]s?|graves?|critic[oa]s?"
_NO_PLAN = r"sin (?:plan(?: de mitigacion)?|mitigar|mitigacion)"
_WITH_PLAN = r"mitigad[oa]s?|con plan(?: de mitigacion)?"
_MEAN = r"medi[ao]s?|promedio"
_ADDED_UP = r"acumulad\w+"
_WINDOW = r"\b(ultim|proxim)\w+\s+(\d+\s+)?(dia|semana|mes)\w*"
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


def _asked(text: str) -> list[tuple[bool, list[str]]]:
    """Por qué se pide repartir, en orden: los campos o el periodo que puede ser cada «por…».

    Con «con su…» no se pide un reparto, sino ver ese dato al lado: ahí va un True.
    """
    # Mirando sin consumir: en «por responsable y estado» el segundo empieza dentro del primero.
    joint = r"\b(por|segun|y|e|cada|entre|con sus?)\s+(?=((?:\w+\s*){1,4}))"
    result = []
    for match in re.finditer(joint, text):
        named = {**_SYNONYMS, **_TIME}.items()
        if keys := [key for key, pattern in named if re.match(rf"(?:{pattern})\b", match[2])]:
            result.append((match[1].startswith("con"), keys))
    # Sin «por»: «gasto mensual», «estado de las tareas por fase».
    result += [(False, [key]) for key, pattern in _EVERY.items() if _has(pattern, text)]
    result += [(False, [key]) for key in _TRAITS if _has(rf"(?:{_SYNONYMS[key]}) de l[ao]s?", text)]
    return result


def _splits_like(spec: ChartSpec, text: str) -> bool:
    """Si el gráfico reparte ya por todo lo que se pide. Una semana es una semana, sea la
    de fin prevista o la de fin real."""
    known = datasets()[spec.dataset].fields
    split = {d.field for d in (spec.x, spec.series) if d}
    if any(known[field].kind == "date" for field in split if field in known):
        split |= set(_TIME)
    return all(
        not (split | set(spec.columns) if beside else split).isdisjoint(keys)
        for beside, keys in _asked(text)
    )


def _draws_like(spec: ChartSpec, text: str) -> bool:
    """Si es del tipo que se pide. Tumbar las barras o poner la lista en tabla da igual."""
    if (_has(_ADDED_UP, text) and not spec.cumulative) or _has(_MEAN, text):
        return False
    alike = {"hbar": "bar", "list": "table"}
    chosen = _type(text)
    # «Frente a» pide comparar, no una nube de puntos.
    if chosen is None or (chosen == "scatter" and _has("frente a", text)):
        return True
    return alike.get(chosen, chosen) == alike.get(spec.type, spec.type)


def _from_library(text: str, people: Iterable[str]) -> ChartSpec | None:
    """Pedir un gráfico de la galería por su nombre es la petición más clara.

    Lo que se diga de más se tiene en cuenta: «tareas vencidas de Marta» es la lista de la
    galería con un filtro, y «tareas por responsable y estado» no es «Estado de las tareas».
    """
    wanted = set(terms(text))
    if set(terms("riesgos, probabilidad e impacto")) <= wanted:
        wanted |= set(terms(chart_library()["risk_matrix"].name))
    about = next(iter(_named(text)), None)
    best: tuple[int, dict[str, Any]] | None = None
    for item in chart_library().values():
        name, spec = set(terms(item.name)), item.spec
        if len(name) < 2 or not name <= wanted or (best is not None and len(name) <= best[0]):
            continue
        if not _splits_like(spec, text) or not _draws_like(spec, text):
            continue
        more: list[dict[str, Any]] = []
        if about:
            dataset = datasets()[about]
            implied = _filters(dataset, normalize(item.name), ())
            more = [f for f in _filters(dataset, text, people) if f not in implied]
        if more and spec.dataset != about:
            continue
        raw = spec.model_dump(exclude_unset=True)
        if more:
            asked = {f["field"] for f in more}
            raw["filters"] = [f for f in raw.get("filters", []) if f["field"] not in asked] + more
        grain = next((g for _, keys in _asked(text) for g in keys if g in _TIME), None)
        if grain and spec.dataset == "history":
            raw["x"] = {**raw["x"], "grain": grain}
        best = (len(name), raw)
    return ChartSpec.model_validate(best[1]) if best else None


def _date_of(dataset: DatasetDef, text: str) -> str | None:
    """«Cerradas por mes» se cuenta por cuándo se cerraron, no por cuándo se abrieron."""
    ends = [f for f in ("actual_end", "closed_on") if f in dataset.fields]
    return ends[0] if ends and _has(_DONE, text) else dataset.default_date


def _dimensions(
    dataset: DatasetDef, text: str, *, with_beside: bool = False
) -> list[dict[str, Any]]:
    """Campos tras «por», en el orden en que se piden."""
    date = _date_of(dataset, text)
    unique: dict[str, dict[str, Any]] = {}
    for key in (key for beside, keys in _asked(text) if with_beside or not beside for key in keys):
        if key in _TIME:
            if date:
                unique.setdefault(date, {"field": date, "grain": key})
        elif key in dataset.fields:
            unique.setdefault(key, {"field": key})
    return list(unique.values())[:2]


def _filters(dataset: DatasetDef, text: str, people: Iterable[str]) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = [
        {"field": key, "values": [True]}
        for key, pattern in _FLAGS.items()
        if key in dataset.fields and _has(pattern, text)
    ]
    if dataset.key in ("tasks", "milestones"):
        states = [
            status
            for status, pattern in (("BLOCKED", _BLOCKED), ("DONE", _DONE), ("IN_PROGRESS", _DOING))
            if _has(pattern, text) and not (status == "BLOCKED" and "dias bloquead" in text)
        ]
        if states:
            result.append({"field": "status", "values": states})
    elif dataset.key == "risks" and _has(rf"{_FLAGS['open']}|{_DONE}", text):
        states = ["CLOSED"] if _has(_DONE, text) else ["OPEN", "MITIGATING"]
        result.append({"field": "status", "values": states})
    elif "open" in dataset.fields and _has(_DONE, text):
        result.append({"field": "open", "values": [False]})
    if "severity" in dataset.fields and _has(_SEVERE, text):
        result.append({"field": "severity", "values": ["HIGH"]})
    if dataset.key == "risks" and _has(_SEVERE, text):
        # Lo mismo que cuenta la métrica «Riesgos altos»: probabilidad por impacto, de 1 a 9.
        result.append({"field": "exposure", "op": "gte", "values": [6]})
    if "mitigated" in dataset.fields and _has(rf"{_NO_PLAN}|{_WITH_PLAN}", text):
        result.append({"field": "mitigated", "values": [not _has(_NO_PLAN, text)]})
    if _has(_NOBODY, text) and "owner" in dataset.fields:
        result.append({"field": "owner", "op": "empty"})
    name_field = "owner" if "owner" in dataset.fields else "title"
    if dataset.key in ("tasks", "risks", "issues", "changes", "decisions", "people", "workload"):
        names = [p for p in people if _mentions(text, p)]
        if names:
            result.append({"field": name_field, "values": names})
    window, date = re.search(_WINDOW, text), _date_of(dataset, text)
    if window and date:
        days = int(window[2] or 1) * {"dia": 1, "semana": 7, "mes": 30}[window[3]]
        op = "last_days" if window[1] == "ultim" else "next_days"
        result.append({"field": date, "op": op, "values": [days]})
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


def _named(text: str) -> list[str]:
    """Los conjuntos de datos que se nombran, del más concreto al más general."""
    return [key for key, pattern in _DATASETS if _has(pattern, text)]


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
    # «Vencidas con su responsable, en barras» solo se puede dibujar repartiendo por responsable.
    is_drawn = chosen not in (None, "list", "table")
    dimensions = _dimensions(dataset, text, with_beside=is_drawn)
    spec: dict[str, Any] = {"dataset": dataset.key, "filters": _filters(dataset, text, people)}
    # «Tareas bloqueadas con su responsable» es una lista: cada tarea y, al lado, de quién es.
    beside = [key for is_beside, keys in _asked(text) if is_beside for key in keys]
    if chosen is None and beside:
        chosen = "table"
    if chosen == "list" or (chosen == "table" and not dimensions):
        usual = ("status", "owner", "planned_end", "severity", "due_date")
        names = dict.fromkeys(("title", "project", *beside, *usual))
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
        agg = "mean" if _has(_MEAN, text) else "sum"
        spec["measures"] = [{"field": field, "agg": agg}] if field else [{"agg": "count"}]
        if dataset.key == "risks" and chosen == "heatmap" and len(dimensions) < 2:
            dimensions = [{"field": "probability"}, {"field": "impact"}]

    # El tiempo, siempre a lo largo: «por persona y semana» son semanas repartidas por persona.
    dimensions.sort(key=lambda d: dataset.fields[d["field"]].kind != "date")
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
    if is_time and _has(_ADDED_UP, text):
        spec["cumulative"] = True
    if chosen is None or chosen == "scatter":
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
    people = list(people)
    if spec := _from_library(text, people):
        return spec
    chosen, keys, names = _type(text), _kpis_in(text, kpis), _named(text)
    # «Avance por proyecto» habla de un KPI; «tareas por proyecto», de tareas.
    if keys and not set(names) - {"projects", "people"}:
        return ChartSpec.model_validate(_kpi_chart(text, keys, chosen))
    if not names:
        return None
    dataset = datasets()[names[0]]
    if dataset.key == "projects":
        dimensions = [d for d in _dimensions(dataset, text) if d["field"] != "project"]
        spec_raw = {
            "type": chosen if chosen in ("share", "bar") else "bar",
            "dataset": "projects",
            "x": dimensions[0] if dimensions else {"field": "health"},
        }
        return ChartSpec.model_validate(spec_raw)
    return ChartSpec.model_validate(_record_chart(dataset, text, chosen, people))


# ── Lo que no se ha entendido ───────────────────────────────────────────────
# Palabras que piden un gráfico, pero no dicen nada de los datos.
_FILLER = (
    r"grafic[oa]s?|diagramas?|(?:dibuj|visualiz|represent|muestr|compar|repart|distrib)\w+|"
    r"quiero|necesito|ver|dame|haz\w*|crea\w*|pon\w*|numero|cantidad|cuant[oa]s?|total(?:es)?|"
    r"suma|medi[oa]s?|promedio|acumulad\w+|cada|segun|entre|con|mis?|nuestr[oa]s?|proyectos?|"
    r"cartera|plan|actual\w*|ahora|hoy|registrad[oa]s?"
)
_STATES = {
    "DONE": _DONE,
    "CLOSED": _DONE,
    "OPEN": _FLAGS["open"],
    "BLOCKED": _BLOCKED,
    "IN_PROGRESS": _DOING,
    "HIGH": _SEVERE,
}


def unread(
    question: str, spec: ChartSpec, kpis: Mapping[str, Kpi], *, known: Iterable[str] = ()
) -> list[str]:
    """Las palabras de la petición que no han llegado al gráfico, para decirlo.

    Se mira lo que el gráfico hace, no lo que se ha intentado: así vale igual para uno de la
    galería que para uno hecho a medida. `known` son nombres que ya se han tenido en cuenta.
    """
    dataset = datasets()[spec.dataset]
    split = [d for d in (spec.x, spec.series) if d]
    measured = [m.field for m in spec.measures if m.field]
    fields = {d.field for d in split} | {f.field for f in spec.filters} | {*spec.columns, *measured}
    patterns = [_FILLER, *(pattern for _, pattern in _TYPES)]
    patterns += [pattern for key, pattern in _DATASETS if key == spec.dataset]
    patterns += [_SYNONYMS[f] for f in fields if f in _SYNONYMS]
    patterns += [pattern for f, pattern in _NUMBERS.get(spec.dataset, ()) if f in measured]
    names = [dataset.fields[f].label for f in fields if f in dataset.fields] + list(known)
    for dimension in split:
        if dataset.fields[dimension.field].kind == "date":
            grain = dimension.grain or ("week" if spec.dataset == "history" else "")
            patterns += [_TREND, _TIME.get(grain, _TREND)]
    for part in spec.filters:
        patterns += [_FLAGS.get(part.field, _FILLER), _NOBODY, _WINDOW]
        patterns += [_STATES[v] for v in map(str, part.values) if v in _STATES]
        patterns += [_DONE] if part.field == "open" and part.values == [False] else []
        patterns += [_NO_PLAN, _WITH_PLAN] if part.field == "mitigated" else []
        patterns += [_SEVERE] if part.field == "exposure" else []
    if fields & {"actual_end", "closed_on"}:
        patterns.append(_DONE)
        names += [v for v in part.values if isinstance(v, str)]
    for measure in spec.measures:
        if measure.kpi and measure.kpi in kpis:
            patterns.append(_KPI_WORDS.get(measure.kpi, _FILLER))
            names.append(f"{kpis[measure.kpi].name} {measure.kpi}")
    names += [item.name for item in chart_library().values() if item.spec == spec]

    words = re.findall(r"\w+", question)
    text = " ".join(normalize(word) for word in words)
    clear: set[int] = set()
    for pattern in patterns:
        for match in re.finditer(rf"\b(?:{pattern})\b", text):
            first = text.count(" ", 0, match.start())
            clear.update(range(first, first + match[0].strip().count(" ") + 1))
    stems = {stem for name in names for stem in terms(name)}
    return [
        word
        for index, word in enumerate(words)
        if index not in clear and not word.isdigit() and set(terms(word)) - stems
    ]
