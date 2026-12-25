"""Comentarios, bandeja, trabajo propio, búsqueda y claves personales."""

from __future__ import annotations

import datetime as dt
import uuid
from typing import Any

import pytest
from sqlalchemy import select, update

from app.intelligence.analysis import analyze
from app.intelligence.mywork import WorkGroup, focus, work_items
from app.models import AppUser, Notification, PersonalToken, utcnow
from app.schemas.domain import (
    Level,
    RegisterKind,
    RegisterRow,
    RegisterStatus,
    RiskRow,
    RiskStatus,
    TaskStatus,
)
from app.services.ics import CalendarEvent, render_calendar
from app.services.inbox import cut, find_mentions
from app.services.maintenance import run_maintenance
from tests.api import Api
from tests.factories import TODAY, day, done, project, task
from tests.test_api_projects import sample
from tests.test_assistant import ask, texts
from tests.test_demo import visit


async def share(api: Api, project_id: str, person: Api, role: str = "EDITOR") -> None:
    await api.put(f"/projects/{project_id}/members/{person.me['id']}", {"role": role})


async def notices(api: Api, **params: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = (await api.get("/inbox", params=params))["items"]
    return found


async def clear(*people: Api) -> None:
    for person in people:
        await person.post("/inbox", {"action": "archive"})


# ── Menciones ───────────────────────────────────────────────────────────────
def _people(*names: str) -> list[AppUser]:
    return [AppUser(name=n, id=uuid.uuid4()) for n in names]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("@Ana Ruiz, ¿lo ves?", ["Ana Ruiz"]),
        ("@ana ruiz y @JOSÉ MARTÍN", ["Ana Ruiz", "José Martín"]),
        ("@jose martin sin acentos", ["José Martín"]),
        ("Lo lleva @Ana", ["Ana"]),
        ("correo@Ana Ruiz no es una mención", []),
        ("@Anabel no está en la lista", []),
        ("Ana Ruiz sin arroba", []),
        ("@Ana  Ruiz con dos espacios", ["Ana Ruiz"]),
    ],
)
def test_mentions_are_resolved_by_name(text: str, expected: list[str]) -> None:
    people = _people("Ana", "Ana Ruiz", "José Martín")
    names = {p.id: p.name for p in people}
    assert sorted(names[i] for i in find_mentions(text, people)) == sorted(expected)


def test_long_text_is_cut_at_a_word() -> None:
    assert cut("una frase corta", 40) == "una frase corta"
    assert cut("una frase bastante más larga", 18) == "una frase…"
    assert cut("línea\n\notra   línea", 40) == "línea otra línea"


# ── Comentarios ─────────────────────────────────────────────────────────────
async def test_comment_on_a_task_and_mention(admin: Api) -> None:
    leo = await admin.invite("Leo")
    pid = await sample(admin)
    await share(admin, pid, leo)
    await clear(leo)
    comment = await admin.post(
        "/comments",
        {"project_id": pid, "target": "task", "key": "C", "text": "¿Lo miras hoy, @Leo?"},
        expect=201,
    )
    assert comment["author"] == "Ada" and comment["mentions"] == [leo.me["id"]]
    [notice] = await notices(leo)
    assert notice["kind"] == "mention" and notice["is_priority"] is True
    assert notice["title"] == "Ada te menciona en «Integración»"
    assert notice["link"] == f"/projects/{pid}/plan?item=C"
    # Quien escribe no recibe aviso de lo suyo.
    assert await notices(admin) == []
    thread = await leo.get("/comments", params={"project_id": pid})
    assert [c["text"] for c in thread["comments"]] == ["¿Lo miras hoy, @Leo?"]
    assert {p["name"] for p in thread["people"]} == {"Ada", "Leo"}


async def test_owner_of_a_task_is_told_and_others_only_informed(admin: Api) -> None:
    leo, marta = await admin.invite("Leo"), await admin.invite("Marta")
    pid = await sample(admin)
    for person in (leo, marta):
        await share(admin, pid, person)
    body = {"project_id": pid, "target": "task", "key": "B"}
    await leo.post("/comments", {**body, "text": "Empiezo yo"}, expect=201)
    await clear(leo, marta, admin)
    await admin.post("/comments", {**body, "text": "Falta un detalle"}, expect=201)
    # Marta lleva la tarea; Leo solo participa en la conversación.
    assert [n["is_priority"] for n in await notices(marta)] == [True]
    assert [n["is_priority"] for n in await notices(leo)] == [False]
    assert (await leo.get("/inbox/unread")) == {"priority": 0, "other": 1}


async def test_consecutive_comments_become_one_notice(admin: Api) -> None:
    marta = await admin.invite("Marta")
    pid = await sample(admin)
    await share(admin, pid, marta)
    await clear(marta)
    body = {"project_id": pid, "target": "task", "key": "B"}
    for text in ("Uno", "Dos", "Tres"):
        await admin.post("/comments", {**body, "text": text}, expect=201)
    [notice] = await notices(marta)
    assert notice["count"] == 3 and notice["body"] == "Tres"
    await marta.post("/inbox", {"action": "read", "ids": [notice["id"]]})
    await admin.post("/comments", {**body, "text": "Cuatro"}, expect=201)
    assert [n["count"] for n in await notices(marta)] == [1, 3]


async def test_a_viewer_can_comment_but_not_see_other_projects(admin: Api) -> None:
    eva = await admin.invite("Eva", "VIEWER")
    pid = await sample(admin)
    body = {"project_id": pid, "text": "¿Cuándo termina?"}
    await eva.post("/comments", body, expect=403)
    await share(admin, pid, eva, "VIEWER")
    await eva.post("/comments", body, expect=201)
    [notice] = [n for n in await notices(admin) if n["kind"] == "comment"]
    assert notice["title"] == "Eva comenta «Portal de clientes»"
    hidden = await admin.project("Otro")
    await eva.get("/comments", params={"project_id": hidden}, expect=403)


async def test_edit_and_delete_only_your_own(admin: Api) -> None:
    leo, marta = await admin.invite("Leo"), await admin.invite("Marta")
    pid = await sample(admin)
    for person in (leo, marta):
        await share(admin, pid, person)
    comment = await leo.post("/comments", {"project_id": pid, "text": "Hola @Marta"}, expect=201)
    path = f"/comments/{comment['id']}"
    await marta.patch(path, {"text": "Otra cosa"}, expect=403)
    await marta.delete(path, expect=403)
    await clear(marta, admin)
    edited = await leo.patch(path, {"text": "Hola, @Marta y @Ada"})
    assert edited["edited_at"] and len(edited["mentions"]) == 2
    # A Marta ya se le avisó: corregir el texto no vuelve a hacerlo.
    assert await notices(marta) == [] and len(await notices(admin)) == 1
    await admin.delete(path)
    assert (await leo.get("/comments", params={"project_id": pid}))["comments"] == []


async def test_a_conversation_survives_reimport_but_not_deletion(admin: Api) -> None:
    pid = await sample(admin)
    body = {"project_id": pid, "target": "task", "key": "C", "text": "Nota"}
    await admin.post("/comments", body, expect=201)
    [c] = [t for t in await admin.get(f"/projects/{pid}/tasks") if t["key"] == "C"]
    await admin.delete(f"/projects/{pid}/tasks/{c['id']}")
    assert (await admin.get("/comments", params={"project_id": pid}))["comments"] == []
    await admin.post("/comments", body, expect=404)


@pytest.mark.parametrize(
    "body",
    [
        {"text": "Sin sitio"},
        {"project_id": "P", "report_id": "R", "text": "Dos sitios"},
        {"project_id": "P", "target": "task", "text": "Sin código"},
        {"project_id": "P", "key": "A", "text": "Código sin tipo"},
        {"project_id": "P", "text": "   "},
        {"project_id": "P", "text": "x" * 4001},
    ],
)
async def test_invalid_comments_are_rejected(admin: Api, body: dict[str, Any]) -> None:
    pid = await sample(admin)
    fixed = {k: pid if v in ("P", "R") else v for k, v in body.items()}
    await admin.post("/comments", fixed, expect=422)


async def test_comments_on_a_report(admin: Api) -> None:
    leo = await admin.invite("Leo")
    pid = await sample(admin)
    await share(admin, pid, leo)
    report = await leo.post("/reports", {"template": "weekly", "project_ids": [pid]}, expect=201)
    await clear(leo)
    await admin.post("/comments", {"report_id": report["id"], "text": "Buen resumen"}, expect=201)
    [notice] = await notices(leo)
    assert notice["link"] == f"/reports/{report['id']}"
    thread = await leo.get("/comments", params={"report_id": report["id"]})
    assert [c["target"] for c in thread["comments"]] == ["report"]
    # Los del informe no se mezclan con los del proyecto.
    assert (await leo.get("/comments", params={"project_id": pid}))["comments"] == []


async def test_text_never_reaches_the_activity_log(admin: Api) -> None:
    pid = await sample(admin)
    await admin.post("/comments", {"project_id": pid, "text": "Secreto muy concreto"}, expect=201)
    assert "Secreto" not in str(await admin.get("/activity"))


# ── Avisos por cambios en el plan ───────────────────────────────────────────
async def test_assigning_work_notifies_its_new_owner(admin: Api) -> None:
    leo = await admin.invite("Leo")
    pid = await sample(admin)
    await share(admin, pid, leo)
    await clear(leo)
    tasks = {t["key"]: t for t in await admin.get(f"/projects/{pid}/tasks")}
    path = f"/projects/{pid}/tasks/{tasks['C']['id']}"
    await admin.patch(path, {"owner": "leo"})
    [notice] = await notices(leo)
    assert notice["kind"] == "assigned" and notice["is_priority"]
    assert notice["title"] == "Ada te ha asignado la tarea «Integración»"
    # Cambiar otra cosa no repite el aviso.
    await admin.patch(path, {"progress_pct": 20})
    assert len(await notices(leo)) == 1
    # Asignarse algo a uno mismo no avisa a nadie.
    await leo.patch(f"/projects/{pid}/tasks/{tasks['B']['id']}", {"owner": "Leo"})
    assert len(await notices(leo)) == 1


async def test_bulk_assignment_sends_a_single_notice(admin: Api) -> None:
    leo = await admin.invite("Leo")
    pid = await sample(admin)
    await share(admin, pid, leo)
    await clear(leo)
    ids = [t["id"] for t in await admin.get(f"/projects/{pid}/tasks")]
    await admin.patch(f"/projects/{pid}/tasks", {"ids": ids, "owner": "Leo"})
    [notice] = await notices(leo)
    assert notice["title"] == f"Ada te ha asignado {len(ids)} tareas en Portal de clientes"
    assert notice["link"] == "/work"


async def test_finishing_the_last_dependency_says_you_can_start(admin: Api) -> None:
    leo = await admin.invite("Leo")
    pid = await admin.project("Obra")
    await share(admin, pid, leo)
    first = await admin.task(pid, "Cimientos", key="A")
    second = await admin.task(pid, "Licencia", key="B")
    await admin.task(pid, "Muros", key="C", owner="Leo", depends_on=["A", "B"])
    await clear(leo)
    await admin.patch(f"/projects/{pid}/tasks/{first['id']}", {"status": "DONE"})
    assert await notices(leo) == []
    await admin.patch(f"/projects/{pid}/tasks/{second['id']}", {"status": "DONE"})
    [notice] = await notices(leo)
    assert notice["kind"] == "ready" and notice["title"] == "Ya puedes empezar «Muros»"
    assert notice["body"] == "«Licencia» ha terminado en Obra."


async def test_sharing_a_project_tells_the_new_member_once(admin: Api) -> None:
    leo = await admin.invite("Leo")
    pid = await admin.project("Obra")
    await share(admin, pid, leo, "VIEWER")
    await share(admin, pid, leo, "EDITOR")
    [notice] = await notices(leo)
    assert notice["title"] == "Ada te ha dado acceso a «Obra»"


async def test_losing_access_hides_old_notices(admin: Api) -> None:
    leo = await admin.invite("Leo")
    pid = await sample(admin)
    await share(admin, pid, leo)
    await admin.post("/comments", {"project_id": pid, "text": "@Leo mira"}, expect=201)
    assert len(await notices(leo)) == 2
    await admin.delete(f"/projects/{pid}/members/{leo.me['id']}")
    assert await notices(leo) == []
    assert await leo.get("/inbox/unread") == {"priority": 0, "other": 0}


# ── Bandeja ─────────────────────────────────────────────────────────────────
async def test_inbox_actions(admin: Api) -> None:
    leo = await admin.invite("Leo")
    pid = await sample(admin)
    await share(admin, pid, leo)
    await admin.post("/comments", {"project_id": pid, "text": "@Leo mira"}, expect=201)
    mention, access = await notices(leo)
    assert (mention["kind"], access["kind"]) == ("mention", "access")

    counts = await leo.post("/inbox", {"action": "read", "ids": [mention["id"]]})
    assert counts == {"priority": 0, "other": 1}
    assert await leo.post("/inbox", {"action": "unread", "ids": [mention["id"]]}) == {
        "priority": 1,
        "other": 1,
    }
    # Archivar solo una pestaña deja la otra como está.
    await leo.post("/inbox", {"action": "archive", "priority": False})
    assert [n["id"] for n in await notices(leo)] == [mention["id"]]
    assert [n["id"] for n in await notices(leo, state="archived")] == [access["id"]]
    await leo.post("/inbox", {"action": "restore", "ids": [access["id"]]})
    assert len(await notices(leo)) == 2

    later = (utcnow() + dt.timedelta(hours=3)).isoformat()
    await leo.post("/inbox", {"action": "snooze", "ids": [mention["id"]], "until": later})
    assert [n["id"] for n in await notices(leo)] == [access["id"]]
    assert [n["id"] for n in await notices(leo, state="snoozed")] == [mention["id"]]
    async with leo.context.db.sessions() as db:
        await db.execute(
            update(Notification).values(snoozed_until=utcnow() - dt.timedelta(minutes=1))
        )
        await db.commit()
    assert len(await notices(leo)) == 2


async def test_inbox_is_private(admin: Api) -> None:
    leo = await admin.invite("Leo")
    pid = await admin.project("Obra")
    await share(admin, pid, leo)
    [notice] = await notices(leo)
    await admin.post("/inbox", {"action": "archive", "ids": [notice["id"]]})
    assert [n["read_at"] for n in await notices(leo)] == [None]


@pytest.mark.parametrize(
    "body",
    [
        {"action": "snooze"},
        {"action": "read", "until": "2027-01-01T00:00:00Z"},
        {"action": "snooze", "until": "2027-01-01T00:00:00"},
        {"action": "read", "ids": []},
        {"action": "burn"},
    ],
)
async def test_invalid_inbox_actions(admin: Api, body: dict[str, Any]) -> None:
    await admin.post("/inbox", body, expect=422)


async def test_old_notices_are_purged(admin: Api) -> None:
    leo = await admin.invite("Leo")
    pid = await admin.project("Obra")
    await share(admin, pid, leo)
    async with admin.context.db.sessions() as db:
        await db.execute(update(Notification).values(created_at=utcnow() - dt.timedelta(days=91)))
        await db.commit()
    await run_maintenance(admin.context)
    async with admin.context.db.sessions() as db:
        assert (await db.scalars(select(Notification))).all() == []


# ── Mi trabajo ──────────────────────────────────────────────────────────────
def _analysis() -> Any:
    late = task("A", day(12, 1), day(12, 20), owner="Ana Ruiz", status=TaskStatus.IN_PROGRESS)
    return analyze(
        project(
            (
                late,
                task("B", day(12, 28), day(12, 30), owner="ana ruiz", deps=("A",)),
                task("C", day(1, 4, 2027), day(1, 8, 2027), owner="Otra", deps=("A",)),
                task("D", day(12, 21), day(12, 24), owner="Ana Ruiz", status=TaskStatus.BLOCKED),
                task("E", day(12, 21), day(1, 15, 2027), owner="Ana Ruiz"),
                task("F", None, None, owner="Ana Ruiz"),
                done("G", day(12, 1), day(12, 23), day(12, 23), owner="Ana Ruiz"),
            ),
            risks=(
                RiskRow(
                    risk_id="R-1",
                    description="Riesgo",
                    owner="Ana Ruiz",
                    status=RiskStatus.OPEN,
                    due_date=TODAY,
                ),
            ),
            register=(
                RegisterRow(
                    item_id="D-1",
                    kind=RegisterKind.DECISION,
                    title="Decidir",
                    status=RegisterStatus.OPEN,
                    owner="Ana Ruiz",
                    due_date=day(12, 10),
                    severity=Level.HIGH,
                ),
            ),
        ),
        seed_name="prueba",
        iterations=50,
    )


def test_work_is_grouped_by_what_can_be_done_about_it() -> None:
    items = {i.key: i for i in work_items(_analysis(), "Ana Ruiz")}
    groups = {key: item.group for key, item in items.items()}
    assert groups == {
        "A": WorkGroup.OVERDUE,
        # Esperan a otra tarea o a que alguien las desbloquee.
        "B": WorkGroup.WAITING,
        "D": WorkGroup.WAITING,
        # Vence en enero, pero ya debería estar en marcha.
        "E": WorkGroup.TODAY,
        "F": WorkGroup.UNDATED,
        "R-1": WorkGroup.TODAY,
        "D-1": WorkGroup.OVERDUE,
    }
    assert items["B"].waiting_for == ("Tarea A",)
    assert items["A"].holding == 2


def test_focus_explains_every_suggestion() -> None:
    chosen = focus(work_items(_analysis(), "Ana Ruiz"))
    assert [(i.key, i.why) for i in chosen] == [
        ("D-1", "Venció hace 14 días"),
        ("A", "Venció hace 4 días y 2 tareas esperan por ella"),
        ("R-1", "Vence hoy"),
    ]


async def test_my_work_covers_every_project(admin: Api) -> None:
    leo = await admin.invite("Leo")
    first, second = await sample(admin), await admin.project("Obra")
    for pid in (first, second):
        await share(admin, pid, leo)
    late = (TODAY - dt.timedelta(days=2)).isoformat()
    await admin.task(second, "Pintar", key="P", owner="Leo", planned_start=late, planned_end=late)
    await admin.task(first, "Revisar", key="R", owner="Leo", planned_end=TODAY.isoformat())
    hidden = await admin.project("Reservado")
    await admin.task(hidden, "Secreta", owner="Leo", planned_end=late)
    work = await leo.get("/me/work")
    assert [(i["key"], i["group"]) for i in work["items"]] == [("P", "overdue"), ("R", "today")]
    assert work["focus"][0]["why"].startswith("Venció hace 2 días")
    assert "Pintar (O" in work["standup"] and "Secreta" not in str(work)


async def test_nothing_assigned_is_said_plainly(admin: Api) -> None:
    await sample(admin)
    work = await admin.get("/me/work")
    assert work["items"] == [] and work["focus"] == []
    assert "Sin tareas en marcha" in work["standup"]


async def test_checklist_travels_with_the_task(admin: Api) -> None:
    pid = await admin.project("Obra")
    steps = [{"text": "Pedir precios", "done": True}, {"text": "Comparar", "done": False}]
    created = await admin.task(pid, "Comprar", checklist=steps)
    assert created["checklist"] == steps
    steps[1]["done"] = True
    path = f"/projects/{pid}/tasks/{created['id']}"
    assert (await admin.patch(path, {"checklist": steps}))["checklist"] == steps
    await admin.patch(path, {"checklist": [{"text": ""}]}, expect=422)


# ── Búsqueda ────────────────────────────────────────────────────────────────
async def test_search_finds_anything_you_can_see(admin: Api) -> None:
    demo = await visit(admin)
    first = {
        query: (await demo.get("/search", params={"q": query}))[0]
        for query in ("migracion nube", "ERP", "pasarela", "marcos iturbe", "acta oleada")
    }
    assert first["migracion nube"]["kind"] == "project"
    assert (first["ERP"]["kind"], first["ERP"]["key"]) == ("project", "ERP")
    assert first["pasarela"]["title"] == "Pasarela de pagos"
    assert first["marcos iturbe"]["kind"] == "person"
    assert first["acta oleada"]["kind"] == "document"
    assert await demo.get("/search", params={"q": "zzzz"}) == []


async def test_search_respects_access(admin: Api) -> None:
    leo = await admin.invite("Leo")
    await sample(admin)
    assert await leo.get("/search", params={"q": "integración"}) == []
    assert len(await admin.get("/search", params={"q": "integracion"})) == 1


# ── Claves y calendario ─────────────────────────────────────────────────────
async def test_calendar_subscription(admin: Api) -> None:
    pid = await sample(admin)
    due = (TODAY + dt.timedelta(days=3)).isoformat()
    await admin.task(pid, "Firmar; revisar, enviar", key="X", owner="Ada", planned_end=due)
    created = await admin.post("/me/tokens", {"kind": "calendar", "name": "Móvil"}, expect=201)
    path = created["url"].removeprefix("http://test")
    # Quien se suscribe no tiene sesión: solo la dirección.
    response = await admin.anonymous().http.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"] == "text/calendar; charset=utf-8"
    text = response.text.replace("\r\n ", "")
    assert "SUMMARY:Vence: Firmar\\; revisar\\, enviar (PDC)" in text
    assert "SUMMARY:Hito: " in text and f"DTSTART;VALUE=DATE:{due.replace('-', '')}" in text
    # Lo de otras personas no es suyo.
    assert "Desarrollo" not in text
    [listed] = await admin.get("/me/tokens")
    assert listed["hint"] == created["secret"][-4:] and listed["last_used_at"]
    assert created["secret"] not in str(listed)
    await admin.delete(f"/me/tokens/{listed['id']}")
    assert (await admin.anonymous().http.get(path)).status_code == 404


async def test_a_token_dies_with_its_account_or_its_date(admin: Api) -> None:
    leo = await admin.invite("Leo")
    created = await leo.post("/me/tokens", {"kind": "calendar", "name": "Móvil"}, expect=201)
    path = created["url"].removeprefix("http://test")
    assert (await leo.http.get(path)).status_code == 200
    async with admin.context.db.sessions() as db:
        await db.execute(update(PersonalToken).values(expires_at=utcnow()))
        await db.commit()
    assert (await leo.http.get(path)).status_code == 404
    async with admin.context.db.sessions() as db:
        await db.execute(update(PersonalToken).values(expires_at=None))
        await db.commit()
    await admin.patch(f"/users/{leo.me['id']}", {"is_active": False})
    assert (await admin.http.get(path)).status_code == 404


async def test_a_calendar_key_is_not_a_session(admin: Api) -> None:
    created = await admin.post("/me/tokens", {"kind": "calendar", "name": "Móvil"}, expect=201)
    other = admin.anonymous()
    other.http.headers["authorization"] = f"Bearer {created['secret']}"
    await other.get("/projects", expect=401)


def test_calendar_lines_are_folded_without_breaking_characters() -> None:
    title = "Revisión de señalización y añadidos en la planta baja del edificio número cuatro"
    text = render_calendar([CalendarEvent("u", TODAY, title, "", "/x")], "https://a.example")
    lines = text.split("\r\n")
    assert all(len(line.encode()) <= 75 for line in lines)
    assert f"SUMMARY:{title}" in text.replace("\r\n ", "")


# ── Copiloto ────────────────────────────────────────────────────────────────
@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("¿Qué tengo pendiente?", "asuntos abiertos a tu nombre"),
        ("Mis tareas", "tareas abiertas a tu nombre"),
        ("¿Qué decisiones tengo sin tomar esta semana?", "decisiones pendientes a tu nombre"),
        ("¿Por dónde empiezo?", "asuntos abiertos a tu nombre"),
    ],
)
async def test_copilot_knows_whose_work_it_is(admin: Api, question: str, expected: str) -> None:
    demo = await visit(admin)
    said = texts(await ask(demo, question))
    assert expected in said[0] and said[1].startswith("Empieza por «")


async def test_copilot_does_not_confuse_other_people_with_you(admin: Api) -> None:
    demo = await visit(admin)
    assert "Irene Cobos" in texts(await ask(demo, "¿Qué tiene pendiente Irene?"))[0]


async def test_demo_visitor_has_work_and_mentions(admin: Api) -> None:
    demo = await visit(admin)
    work = await demo.get("/me/work")
    assert {i["kind"] for i in work["items"]} >= {"task", "decision", "risk"}
    assert len(work["focus"]) == 3 and all(i["why"] for i in work["focus"])
    inbox = await demo.get("/inbox")
    assert inbox["unread"]["priority"] >= 3 and inbox["unread"]["other"] >= 1
    assert {"mention", "alert"} <= {n["kind"] for n in inbox["items"]}
    assert all(n["created_at"] <= utcnow().isoformat() for n in inbox["items"])
