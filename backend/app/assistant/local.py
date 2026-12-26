"""Motor incluido: responde sin proveedor de IA y sin que nada salga del servidor.

No conversa ni redacta. Reconoce de qué se pregunta, ejecuta las mismas herramientas
que usaría un modelo y muestra sus conclusiones, que ya vienen redactadas. Cuando no
entiende la pregunta lo dice y ofrece las que sí sabe responder.
"""

from __future__ import annotations

import calendar
import datetime as dt
import re
from collections.abc import Callable
from typing import Any

from app.assistant import spanish
from app.assistant.about import about_alert, about_chart, about_goal, about_kpi, draw_chart
from app.assistant.orders import propose, report, routine, take_baseline
from app.assistant.reading import Plan, Reading, Step, ask_project, has, kpi_in, kpi_quoted
from app.assistant.tools.plan import MAX_CHANGES
from app.intelligence.rag.search import normalize, terms
from app.schemas.domain import TaskStatus

CAPABILITIES = (
    "Puedo decirte cómo va un proyecto o toda la cartera, qué está bloqueado o vencido, cuándo "
    "acabará y con qué probabilidad, cómo van el presupuesto y la carga del equipo, buscar en "
    "los documentos, simular cambios, dibujar gráficos y preparar tareas, riesgos o informes para "
    "que los confirmes."
)
STARTERS = (
    "¿Cómo van los proyectos?",
    "¿Qué es lo más urgente?",
    "¿Qué tareas están bloqueadas?",
)


# ── Simulaciones ────────────────────────────────────────────────────────────
def _simulate(r: Reading) -> Plan | None:
    trigger = r.has(r"que pasa(?:ria)?|y si|que ocurre|simula\w*|si") and r.has(
        r"si|simula\w*|escenario"
    )
    if not trigger:
        return None
    if r.task is None and r.has(_UNBLOCK_ALL):
        return _unblock(r)
    change = _change(r)
    if change is None:
        return None
    if r.item is None:
        return ask_project(r)
    return _simulation(r, [change])


def _simulation(r: Reading, changes: list[dict[str, Any]]) -> Plan:
    return Plan(
        (Step("simulate_changes", {"project": r.project, "changes": changes}),),
        ("¿Qué tareas están en la ruta crítica?", "¿Quién está más cargado?"),
    )


_UNBLOCK_ALL = r"desbloque(?:an|en|aran|amos|asemos)|(?:resolv\w*|resuelv\w*) los bloqueos"


def _unblock(r: Reading) -> Plan:
    """«¿Qué pasa si se desbloquean?»: todas las que lo están."""
    if r.item is None:
        return ask_project(r)
    tasks = [t for t in r.item.analysis.data.tasks if t.status is TaskStatus.BLOCKED]
    if not tasks:
        return Plan(
            say=f"No hay ninguna tarea bloqueada en {r.item.name}.",
            follow_ups=("¿Qué es lo más urgente?", "¿Cuándo terminará el proyecto?"),
        )
    return _simulation(r, [_unblocked(t.task_id, r) for t in tasks[:MAX_CHANGES]])


def _unblocked(task_id: str, r: Reading) -> dict[str, Any]:
    on = spanish.dates(r.text, r.today)
    when = on[0] if on else r.today + dt.timedelta(days=1)
    return {"kind": "resolve_block", "task": task_id, "on": str(when)}


def _replan(r: Reading) -> Plan | None:
    asks = r.has(
        r"reajust\w*|replanific\w*|reprogram\w*|reorganiz\w*|nivel\w* (?:la carga|el plan)|"
        r"recalcul\w* (?:el plan|las fechas)|(?:plan|fechas) (?:realistas?|que se puedan?)"
    )
    if not asks:
        return None
    if r.item is None:
        return ask_project(r)
    early = r.has(r"adelant\w*|cuanto antes|lo antes posible")
    return Plan(
        (Step("propose_replan", {"project": r.project, "pull_forward": early}),),
        ("¿Quién está más cargado?", "¿Cuándo terminará el proyecto?"),
    )


def _baseline(r: Reading) -> Plan | None:
    if not r.has(
        r"linea base|lineas base|baseline|plan (?:inicial|original|de partida)|"
        r"(?:desde el|respecto al|frente al) (?:principio|inicio|plan)|"
        r"ha (?:crecido|cambiado) el (?:alcance|plan)|crecimiento del (?:alcance|plan)"
    ):
        return None
    if r.item is None:
        return ask_project(r)
    return Plan(
        (Step("compare_with_baseline", {"project": r.project}),),
        ("¿Cuándo terminará el proyecto?", "Reajusta el plan" if r.can_write else "¿Cómo va?"),
    )


def _change(r: Reading) -> dict[str, Any] | None:
    window = spanish.period(r.text, r.today)
    finish = r.item.analysis.schedule.projected_finish if r.item else None
    if r.people and r.has(
        r"va|vaya|vacaciones|baja|falta\w*|ausent\w*|sin|deja\w*|sale|salga|marcha\w*|enferm\w*|"
        r"no (?:este|esta|puede|pueda)"
    ):
        start, end = window or (r.today, finish or r.today + dt.timedelta(days=30))
        away = r.has(r"vacaciones|ausent\w*|baja|enferm\w*|falta\w*")
        return {
            "kind": "remove_resource",
            "resource": r.people[0],
            "start": str(start),
            "end": str(end),
            "mode": "pause" if away else "redistribute",
        }
    if r.has(r"contrata\w*|incorpora\w*|refuerz\w*|otra persona|una persona mas|mas gente") or (
        r.has(r"anad\w*|sum\w*") and r.has(r"persona|alguien|recurso")
    ):
        start = window[0] if window else r.today + dt.timedelta(days=7)
        until = window[1] if window and window[1] != start else finish
        limit = max(until or start, start + dt.timedelta(days=28))
        roles = {
            p.role
            for i in r.scoped
            for p in i.analysis.data.resources
            if p.role and set(terms(p.role)) <= set(terms(r.text))
        }
        return {
            "kind": "add_capacity",
            "role": next(iter(roles), None),
            "start": str(start),
            "end": str(limit),
        }
    if r.task is not None:
        delay = spanish.workdays(r.text)
        if r.has(r"desbloque\w*|resuelv\w*|resolver\w*"):
            return _unblocked(r.task.task_id, r)
        if r.has(r"quit\w*|elimin\w*|descart\w*|sin") and not delay:
            return {"kind": "drop_task", "task": r.task.task_id}
        if r.has(r"retras\w*|tarda\w*|alarg\w*|se va") or delay:
            return {"kind": "delay_task", "task": r.task.task_id, "workdays": delay or 5}
    pct = spanish.percent(r.text)
    if pct is not None and r.has(r"trabajo|esfuerzo|alcance|horas|mas|menos"):
        less = r.has(r"menos|reduc\w*|recort\w*|baj\w*")
        return {"kind": "scale_effort", "pct": max(-90.0, -pct if less else pct)}
    days = spanish.dates(r.text, r.today)
    if days and r.has(r"fecha|plazo|entreg\w*|compromis\w*|mov\w*|aplaz\w*|hasta"):
        return {"kind": "move_deadline", "end": str(days[-1])}
    return None


# ── Preguntas ───────────────────────────────────────────────────────────────
_PAPERS = (
    r"documentos?|actas?|contratos?|segun|dice\w*|pone|clausulas?|penalizacion\w*|garantias?|"
    r"presentacion\w*|acord\w*|acuerdos?|reunion\w*|comite"
)


def _documents(r: Reading) -> Plan | None:
    if not r.has(_PAPERS):
        return None
    follow_ups = ("¿Qué decisiones están pendientes?", "¿Qué ha cambiado esta semana?")
    words = _keywords(r)
    if _ONLY_PAPERS.fullmatch(normalize(words)):
        return Plan((Step("search_documents", r.scope),), follow_ups)
    return Plan((Step("search_documents", {**r.scope, "query": words}, stop=4),), follow_ups)


# «¿Qué documentos hay?»: se pide la lista, no buscar esa palabra.
_ONLY_PAPERS = re.compile(
    r"(?:(?:resum\w*|list\w*|dame|ver|mira\w*|ensena\w*|tenemos|tiene|existen|subidos?|"
    r"documentos?|actas?|contratos?)\s*)+"
)
_FILLER = re.compile(
    r"(?:que|cual|quien|como|cuando|cuanto|donde|dice\w*|pone|hay|hemos|segun|busca\w*|sobre|el|la|los|las|en|de|del|"
    r"un|una|se|es|son)"
)


def _keywords(r: Reading) -> str:
    """Las palabras que importan, tal como se han escrito."""
    words = re.findall(r"[\w%€.-]*\w[\w%€-]*", r.raw)
    kept = [w for w in words if not _FILLER.fullmatch(normalize(w))]
    return " ".join(kept or words)[:300].strip() or r.text[:300]


def _one_task(r: Reading) -> Plan | None:
    """«¿Cómo va D1?», «¿quién lleva la pasarela de pagos?»."""
    if r.task is None or r.has(r"tareas|riesgos?|decision\w*|incidencias?|documentos?|actas?"):
        return None
    if (
        not r.has(r"como|quien|cuando|que|estado|va|esta|lleva|tarea|cuanto")
        and len(r.text.split()) > 5
    ):
        return None
    args = {**r.scope, "filter": "all", "text": r.task.task_id}
    return Plan(
        (Step("list_tasks", args, skip=1),),
        (f"¿Y si se retrasa {r.task.task_id} una semana?", "¿Qué tareas están bloqueadas?"),
    )


def _span(r: Reading, chosen: str | None) -> int | None:
    """Días que abarca «esta semana», «este mes» o «los próximos 10 días»."""
    if chosen not in ("due_soon", "done_recently"):
        return None
    ahead = chosen == "due_soon"
    if r.has("hoy"):
        return 0
    if r.has("manana" if ahead else "ayer"):
        return 1
    if r.has(r"proxima semana|semana que viene"):
        return 13 - r.today.weekday()
    if r.has("semana pasada"):
        return 7 + r.today.weekday()
    if r.has(r"(?:esta )?semana"):
        return 6 - r.today.weekday() if ahead else max(1, r.today.weekday())
    if r.has(r"(?:este )?mes"):
        last = calendar.monthrange(r.today.year, r.today.month)[1]
        return last - r.today.day if ahead else max(1, r.today.day - 1)
    days = spanish.duration(r.text)
    return min(180, days) if days else None


_KINDS = (
    ("decision", r"decision\w*|decidir"),
    ("issue", r"incidencias?"),
    ("change", r"cambios?"),
    ("risk", r"riesgos?"),
    ("task", r"tareas?"),
)


def _mine(r: Reading) -> Plan | None:
    """«¿Qué tengo pendiente?», «mis tareas», «¿por dónde empiezo?»."""
    if r.people:
        return None
    is_mine = r.has(
        r"mi trabajo|mis (?:tareas|pendientes|decisiones|riesgos|incidencias|asuntos|cambios)|"
        r"mi (?:dia|agenda|resumen del dia|lista)|me toca|me tocan|a mi nombre|asignad[oa]s? a mi|"
        r"por donde empiezo|que hago(?: hoy| ahora)?|(?:que )?tengo que hacer|debo hacer"
    )
    if not is_mine and not (
        r.has(r"tengo")
        and r.has(r"pendientes?|vencid[oa]s?|hoy|semana|tareas?|decision\w*|incidencias?|riesgos?")
    ):
        return None
    kind = next((name for name, pattern in _KINDS if r.has(pattern)), "all")
    scope = r.scope if r.is_named else {}
    return Plan(
        (Step("get_my_work", {**scope, "kind": kind}),),
        ("¿Qué es lo más urgente?", "¿Qué ha cambiado esta semana?"),
    )


def _tasks(r: Reading) -> Plan | None:
    filters = (
        ("blocked", r"bloquead[oa]s?|bloqueos?|parad[oa]s?|atascad[oa]s?"),
        ("overdue", r"vencid[oa]s?|atrasad[oa]s?|retrasad[oa]s?|fuera de plazo|tarde"),
        ("unassigned", r"sin (?:responsable|asignar|dueno)|no tienen? (?:responsable|dueno)|nadie"),
        ("critical", r"rutas? criticas?|camino critico|criticas?"),
        ("due_soon", r"vence\w*|proxim[oa]s?|esta semana|proximos dias"),
        (
            "done_recently",
            r"(?:termin|cerr|complet|acab)(?:ad[oa]s?|amos|aron|o)|hech[oa]s?|hicimos",
        ),
        ("in_progress", r"en curso|en marcha"),
        ("open", r"pendientes?|abiert[oa]s?|queda\w*"),
    )
    about = r.has(r"tareas?|trabajos?|actividad\w*|entregas?")
    if not about and r.has(r"decision\w*|incidencias?|riesgos?|hitos?|cambios?"):
        return None
    chosen = next((name for name, pattern in filters if r.has(pattern)), None)
    strong = chosen in ("blocked", "unassigned", "critical", "overdue") or (
        chosen == "due_soon" and r.has(r"vence\w*") and not r.has(_PAPERS)
    )
    person = r.people and r.has(r"tiene|lleva|hace|pendiente|trabaja\w*|ocup\w*|tareas?")
    if not (about or strong or person):
        return None
    args: dict[str, Any] = {**r.scope, "filter": chosen or "open"}
    if r.people:
        args["owner"] = r.people[0]
    if (span := _span(r, chosen)) is not None:
        args["within_days"] = span
    follow = {
        "blocked": "¿Qué pasa si se desbloquean?",
        "overdue": "¿Cuándo terminará el proyecto?",
    }
    return Plan(
        (Step("list_tasks", args),),
        (
            follow.get(chosen or "", "¿Qué tareas están vencidas?"),
            "¿Qué es lo más urgente?",
            "Gráfico de tareas por responsable",
        ),
    )


def _forecast(r: Reading) -> Plan | None:
    if not r.has(
        r"cuando (?:\w+ ){0,2}(?:acab|termin|entreg|fin|lanz|sal[ed]|lleg|complet|estar|cerr)\w*|"
        r"fecha de fin|terminara\w*|acabara\w*|llegare\w*|llegamos|a tiempo|pronostico|"
        r"prediccion|prevision|retrasos?|retrasara\w*|llega\w* tarde|plazos?"
    ):
        return None
    if r.item is None:
        return Plan((Step("get_portfolio"), Step("create_chart", {"library": "delay_trend"}, 0)))
    return Plan(
        (Step("get_delay_prediction", r.scope),),
        (
            "¿Qué tareas están en la ruta crítica?",
            "¿Qué pasa si añadimos una persona?",
            "¿Cómo ha evolucionado la probabilidad de retraso?",
        ),
    )


def _trend(r: Reading) -> Plan | None:
    if not r.has(r"evolucion\w*|tendencias?|historico|ha (?:subido|bajado|mejorado|empeorado)"):
        return None
    kpi = kpi_in(r) or r.kpis["progress"]
    chart = {
        "type": "line",
        "dataset": "history",
        "x": {"field": "date"},
        "measures": [{"kpi": kpi.key}],
    }
    projects = [r.project] if r.project else []
    return Plan(
        (
            Step("get_metric_trend", {**r.scope, "metric": kpi.key}),
            Step("create_chart", {"spec": chart, "projects": projects}, stop=0),
        ),
        ("¿Qué alertas hay abiertas?", "¿Qué ha cambiado esta semana?"),
    )


def _named_trend(r: Reading) -> Plan | None:
    """Con el KPI entre comillas no hay duda, aunque su nombre hable del plan o del alcance."""
    return _trend(r) if kpi_quoted(r) else None


def _kpis(r: Reading) -> Plan | None:
    kpi = kpi_in(r)
    general = r.has(r"kpis?|indicador\w*|metricas?")
    if not general and (kpi is None or not r.has(r"cual\w*|cuanto|valor|como|que|es|esta")):
        return None
    args = {**r.scope, "names": [kpi.key]} if kpi and not general else r.scope
    question = f"¿Cómo ha evolucionado «{kpi.name}»?" if kpi else "¿Cómo ha evolucionado el SPI?"
    return Plan((Step("get_kpis", args),), (question, "¿Qué es lo más urgente?"))


def _finance(r: Reading) -> Plan | None:
    if not r.has(
        r"presupuestos?|gast\w+|costes?|costara\w*|cuesta|dinero|euros|evm|valor ganado|"
        r"sobrecostes?|economic\w*|financier[oa]s?"
    ):
        return None
    # «¿En qué se va?» y «¿cómo va mes a mes?» piden el reparto; las demás, si va a llegar.
    by_month = r.has(r"mes a mes|mensual\w*|(?:por|cada) mes(?:es)?|por periodos?")
    by_category = r.has(
        r"en que se (?:va|ha|han|esta\w*|gasta\w*)|en que gast\w*|a ?donde va\w*|"
        r"por categorias?|por partidas?|desglos\w*"
    )
    if by_month or by_category:
        chart = {"library": "budget_by_month" if by_month else "budget_by_category"}
        if r.item is None:
            return Plan((Step("create_chart", chart, 1),), ("¿Cómo van los proyectos?",))
        return Plan(
            (
                Step("create_chart", {**chart, "projects": [r.project]}, 1),
                Step("get_finance", r.scope, 2),
            ),
            ("¿Cómo vamos de presupuesto?", "¿Cómo ha evolucionado el CPI?"),
        )
    if r.item is None:
        return Plan((Step("create_chart", {"library": "budget_by_project"}),))
    return Plan(
        (
            Step("get_finance", r.scope),
            Step("create_chart", {"library": "budget_by_category", "projects": [r.project]}, 0),
        ),
        ("¿Cómo ha evolucionado el CPI?", "¿Qué cambios de alcance hay?"),
    )


def _team(r: Reading) -> Plan | None:
    if not r.has(
        r"equipos?|cargas?|cargad[oa]s?|sobrecargad[oa]s?|saturad[oa]s?|ausencias?|"
        r"vacaciones|disponib\w*|ocupad[oa]s?|capacidad|"
        r"quien (?:esta|puede|trabaja|tiene|lleva|queda|falta|se va)"
    ):
        return None
    args = {**r.scope, **({"person": r.people[0]} if r.people else {})}
    steps = [Step("get_team_load", args)]
    if r.item is not None and not r.people:
        steps.append(Step("create_chart", {"library": "workload", "projects": [r.project]}, 0))
    return Plan(tuple(steps), ("¿Qué tareas no tienen responsable?", "¿Qué es lo más urgente?"))


# «En riesgo» es cómo está el proyecto y «riesgo de retraso», su pronóstico: ninguno habla del
# registro de riesgos.
_OTHER_RISK = re.compile(r"\ben riesgo\b|\briesgo de (?:retras\w+|(?:no )?llegar\b|pasar\w*)")


def _risks(r: Reading) -> Plan | None:
    if not has(r"riesgos?|amenazas?", _OTHER_RISK.sub(" ", r.text)):
        return None
    args = {
        **r.scope,
        "only_high": r.has(r"alt[oa]s?|grav\w+|critic[oa]s?|importantes?|principales"),
        "without_plan": r.has(r"sin (?:plan|mitiga\w*)|no tienen? (?:plan|mitiga\w*)"),
    }
    return Plan(
        (Step("list_risks", args),),
        ("Matriz de riesgos en un gráfico", "¿Qué riesgos no tienen plan?"),
    )


def _register(r: Reading) -> Plan | None:
    kinds = (
        ("DECISION", r"decision\w*"),
        ("ISSUE", r"incidencias?|problemas?|errores"),
        ("CHANGE", r"cambios? de alcance|peticion\w*|solicitud\w* de cambio|cambios?"),
    )
    kind = next((k for k, pattern in kinds if r.has(pattern)), None)
    if kind is None or r.has(r"que ha cambiado|cambiado"):
        return None
    args = {**r.scope, "kind": kind, "only_open": not r.has(r"tod[oa]s|cerrad[oa]s|historico")}
    if r.has(r"vencid[oa]s?|fuera de plazo|atrasad[oa]s?"):
        args["only_overdue"] = True
    return Plan((Step("list_register", args),), ("¿Qué es lo más urgente?", "¿Qué riesgos hay?"))


def _changes(r: Reading) -> Plan | None:
    if not r.has(
        r"cambiado|novedades?|nuevo|ultim[oa]s? (?:dias?|semanas?|mes)|(?:esta|la) semana|"
        r"semana pasada|ayer|este mes|ha (?:pasado|ocurrido|habido)"
    ):
        return None
    days = 14 if r.has(r"dos semanas|quincena") else 30 if r.has(r"mes") else 7
    return Plan(
        (Step("get_recent_changes", {**r.scope, "days": days}),),
        (
            "¿Qué es lo más urgente?",
            "¿Cómo ha evolucionado el avance?",
            *(("Prepara el informe semanal",) if r.can_write else ()),
        ),
    )


def _goals(r: Reading) -> Plan | None:
    if not r.has(r"okrs?|objetivos?|resultados? clave") or r.has(r"kpis?|indicador\w*|metricas?"):
        return None
    # «El objetivo del SPI» es otra cosa: el valor que ese KPI debería tener.
    if not r.has(r"okrs?|objetivos") and kpi_in(r) is not None:
        return None
    return Plan(
        (Step("get_goals", r.scope),),
        ("¿Qué es lo más urgente?", "¿Cómo ha evolucionado la probabilidad de retraso?"),
    )


def _milestones(r: Reading) -> Plan | None:
    if not r.has(r"hitos?"):
        return None
    pending = not r.has(r"cumplid[oa]s?|tod[oa]s")
    return Plan(
        (Step("list_milestones", {**r.scope, "pending_only": pending}),),
        ("¿Cuándo terminará el proyecto?", "¿Qué tareas están en la ruta crítica?"),
    )


def _alerts(r: Reading) -> Plan | None:
    if not r.has(r"alertas?|avisos?|senales"):
        return None
    return Plan((Step("list_early_warnings", r.scope),), ("¿Qué es lo más urgente?",))


def _similar(r: Reading) -> Plan | None:
    if not r.has(r"parecid[oa]s?|similar\w*|se parece\w*"):
        return None
    return ask_project(r) if r.item is None else Plan((Step("find_similar_projects", r.scope),))


def _attention(r: Reading) -> Plan | None:
    if not r.has(
        r"urgente\w*|priorid\w+|atencion|preocup\w+|hacer|hago|importante|hoy|problemas?|"
        r"recomiend\w+|siguiente paso|foco|empiezo|mal"
    ):
        return None
    return Plan(
        (Step("get_attention", r.scope),),
        ("¿Qué alertas hay abiertas?", "¿Quién está más cargado?"),
    )


def _status(r: Reading) -> Plan | None:
    if not r.has(
        r"en (?:riesgo|rojo|naranja|ambar|amarillo|verde)|a vigilar|critic[oa]s?|"
        r"como (?:va|van|esta|estan|vamos|marcha)|estado|situacion|resumen|resume\w*|salud|"
        r"que tal|proyectos?|cartera|compara\w*|peor\w*|mejor\w*|va|van|informe"
    ) and not (r.is_named and len(r.text.split()) <= 5):
        return None
    if r.item is None:
        return Plan(
            (Step("get_portfolio"), Step("create_chart", {"library": "budget_by_project"}, 0))
            if r.has(r"compara\w*")
            else (Step("get_portfolio"),),
            ("¿Qué es lo más urgente?", "¿Qué alertas hay abiertas?", "¿Quién está más cargado?"),
        )
    return Plan(
        (
            Step("get_project_health", r.scope, stop=5),
            Step("get_delay_prediction", r.scope, stop=2),
        ),
        ("¿Qué es lo más urgente?", "¿Qué ha cambiado esta semana?", "¿Cómo va el presupuesto?"),
    )


def _small_talk(r: Reading) -> Plan | None:
    if r.has(r"ayuda|que (?:puedes|sabes) hacer|que haces|como funcionas|quien eres"):
        return Plan(say=CAPABILITIES, follow_ups=STARTERS)
    if len(r.text.split()) <= 4:
        if r.has(r"hola|buen[oa]s(?: dias| tardes| noches)?"):
            return Plan(say="Hola. ¿Qué quieres saber de tus proyectos?", follow_ups=STARTERS)
        if r.has(r"gracias|perfecto|genial|vale"):
            return Plan(say="De nada. Aquí sigo si necesitas algo más.")
    return None


# De lo más concreto a lo más general: gana la primera que reconoce la pregunta.
_RULES: tuple[Callable[[Reading], Plan | None], ...] = (
    _small_talk,
    about_chart,
    about_alert,
    about_goal,
    about_kpi,
    routine,
    take_baseline,
    propose,
    report,
    _named_trend,
    _simulate,
    _replan,
    _baseline,
    _goals,
    draw_chart,
    _trend,
    _similar,
    _alerts,
    _milestones,
    _mine,
    _risks,
    _tasks,
    _changes,
    _register,
    _documents,
    _one_task,
    _team,
    _finance,
    _forecast,
    _attention,
    _kpis,
    _status,
)


def plan_answer(reading: Reading) -> Plan:
    for rule in _RULES:
        if (plan := rule(reading)) is not None:
            return plan
    # Quizá la respuesta esté escrita en un documento.
    search = Step("search_documents", {**reading.scope, "query": _keywords(reading)}, 3)
    return Plan((search,), is_guess=True)


NOT_UNDERSTOOD = (
    "No he sabido interpretar la pregunta. Este motor reconoce preguntas concretas sobre el "
    "estado, las tareas, las fechas, los riesgos, el presupuesto, el equipo y los documentos."
)
