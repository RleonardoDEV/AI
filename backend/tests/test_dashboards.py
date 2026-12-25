"""API de gráficos y paneles: permisos, plantillas y ediciones simultáneas."""

from __future__ import annotations

from typing import Any

from app.charts.library import chart_library, dashboard_templates
from tests.api import Api
from tests.test_api_projects import sample

BY_STATUS = {"type": "share", "dataset": "tasks", "x": {"field": "status"}}


def widget(key: str = "w-001", **extra: Any) -> dict[str, Any]:
    return {"id": key, "kind": "chart", "width": 2, "title": "Estado", "spec": BY_STATUS, **extra}


def edited(dashboard: dict[str, Any], **changes: Any) -> dict[str, Any]:
    keys = ("name", "description", "is_shared", "widgets", "version")
    return {**{k: dashboard[k] for k in keys}, **changes}


# ── Gráficos ────────────────────────────────────────────────────────────────
async def test_catalog_describes_what_can_be_drawn(admin: Api) -> None:
    catalog = await admin.get("/charts/catalog")
    tasks = next(d for d in catalog["datasets"] if d["key"] == "tasks")
    status = next(f for f in tasks["fields"] if f["key"] == "status")
    assert {"key": "BLOCKED", "label": "Bloqueada", "tone": "critical"} in status["options"]
    assert "spi" in {k["key"] for k in catalog["kpis"]}
    library = await admin.get("/charts/library")
    assert {c["key"] for c in library} == chart_library().keys()


async def test_batch_keeps_working_when_one_chart_is_wrong(admin: Api) -> None:
    await sample(admin)
    result = await admin.post(
        "/charts/batch",
        {
            "items": [
                {"id": "bien", "spec": BY_STATUS},
                {"id": "mal", "spec": {**BY_STATUS, "x": {"field": "nada"}}},
            ]
        },
    )
    good, bad = result
    assert good["id"] == "bien" and good["error"] is None
    assert sum(good["chart"]["series"][0]["values"]) == 3
    assert good["chart"]["is_empty"] is False
    assert bad["chart"] is None and "no tiene el campo «nada»" in bad["error"]


async def test_charts_only_use_projects_the_person_can_see(admin: Api) -> None:
    visible, hidden = await sample(admin), await sample(admin)
    ana = await admin.invite("Ana")
    await admin.put(f"/projects/{visible}/members/{ana.me['id']}", {"role": "VIEWER"})
    chart = await ana.post("/charts/query", {"spec": BY_STATUS})
    assert chart["row_count"] == 3
    assert (await admin.post("/charts/query", {"spec": BY_STATUS}))["row_count"] == 6
    denied = await ana.post(
        "/charts/query", {"spec": BY_STATUS, "project_ids": [hidden]}, expect=403
    )
    assert denied["code"] == "project_denied"


async def test_an_archived_project_no_longer_counts_but_can_still_be_read(admin: Api) -> None:
    await sample(admin)
    old = await sample(admin)
    await admin.post(f"/projects/{old}/archive")
    assert (await admin.post("/charts/query", {"spec": BY_STATUS}))["row_count"] == 3
    alone = await admin.post("/charts/query", {"spec": BY_STATUS, "project_ids": [old]})
    assert alone["row_count"] == 3


async def test_a_wrong_chart_is_explained_in_spanish(admin: Api) -> None:
    error = await admin.post(
        "/charts/query", {"spec": {**BY_STATUS, "dataset": "tareas"}}, expect=422
    )
    assert error["code"] == "chart"
    assert error["detail"].startswith("No existe el conjunto de datos «tareas».")


# ── Paneles ─────────────────────────────────────────────────────────────────
async def test_a_new_workspace_starts_with_shared_dashboards(admin: Api) -> None:
    listed = await admin.get("/dashboards")
    assert [d["name"] for d in listed] == [t.name for t in dashboard_templates().values()]
    first = await admin.get(f"/dashboards/{listed[0]['id']}")
    items = [{"id": w["id"], "spec": w["spec"]} for w in first["widgets"]]
    results = await admin.post("/charts/batch", {"items": items})
    assert [r["error"] for r in results] == [None] * len(items)


async def test_create_edit_and_delete(admin: Api) -> None:
    created = await admin.post("/dashboards", {"name": "Mío", "widgets": [widget()]}, expect=201)
    assert (created["version"], created["is_shared"], created["can_edit"]) == (1, False, True)
    note = {"id": "nota", "kind": "text", "width": 4, "text": "Revisar los lunes"}
    saved = await admin.put(
        f"/dashboards/{created['id']}",
        edited(created, name="Semanal", widgets=[note, *created["widgets"]]),
    )
    assert (saved["name"], saved["version"], len(saved["widgets"])) == ("Semanal", 2, 2)
    assert await admin.get(f"/dashboards/{created['id']}") == saved
    await admin.delete(f"/dashboards/{created['id']}")
    await admin.get(f"/dashboards/{created['id']}", expect=404)


async def test_two_people_editing_do_not_overwrite_each_other(admin: Api) -> None:
    created = await admin.post("/dashboards", {"name": "Mío"}, expect=201)
    await admin.put(f"/dashboards/{created['id']}", edited(created, name="Primera"))
    error = await admin.put(
        f"/dashboards/{created['id']}", edited(created, name="Segunda"), expect=409
    )
    assert error["code"] == "version"
    assert (await admin.get(f"/dashboards/{created['id']}"))["name"] == "Primera"


async def test_sharing_and_who_can_edit(admin: Api) -> None:
    ana, eva = await admin.invite("Ana"), await admin.invite("Eva")
    mine = await ana.post("/dashboards", {"name": "De Ana"}, expect=201)
    path = f"/dashboards/{mine['id']}"
    await eva.get(path, expect=404)
    shared = await ana.put(path, edited(mine, is_shared=True))
    seen = await eva.get(path)
    assert (seen["owner"], seen["is_mine"], seen["can_edit"]) == ("Ana", False, False)
    await eva.put(path, edited(shared), expect=403)
    await eva.delete(path, expect=403)
    copy = await eva.post(f"{path}/duplicate", expect=201)
    assert (copy["name"], copy["is_mine"], copy["is_shared"]) == ("De Ana (copia)", True, False)
    assert (await admin.get(path))["can_edit"] is True


async def test_viewers_look_but_do_not_touch(admin: Api) -> None:
    viewer = await admin.invite("Vera", role="VIEWER")
    listed = await viewer.get("/dashboards")
    assert listed and not any(d["can_edit"] for d in listed)
    await viewer.post("/dashboards", {"name": "No"}, expect=403)


async def test_invalid_dashboards_are_rejected(admin: Api) -> None:
    wrong = widget(spec={**BY_STATUS, "x": {"field": "nada"}})
    error = await admin.post("/dashboards", {"name": "X", "widgets": [wrong]}, expect=422)
    assert error["detail"].startswith("«Estado»: «Tareas» no tiene el campo «nada»")
    repeated = [widget("w-001"), widget("w-001")]
    await admin.post("/dashboards", {"name": "X", "widgets": repeated}, expect=422)
    await admin.post("/dashboards", {"name": "X", "template": "nada"}, expect=422)
    empty = {"id": "w-001", "kind": "chart"}
    await admin.post("/dashboards", {"name": "X", "widgets": [empty]}, expect=422)


async def test_a_template_becomes_an_editable_dashboard(admin: Api) -> None:
    templates = await admin.get("/dashboards/templates")
    created = await admin.post(
        "/dashboards", {"name": "Finanzas 2", "template": templates[2]["key"]}, expect=201
    )
    assert len(created["widgets"]) == templates[2]["widget_count"]
    assert await admin.put(f"/dashboards/{created['id']}", edited(created, name="Otro"))


async def test_dashboards_never_cross_workspaces(anon: Api) -> None:
    first, second = [
        anon.anonymous().use(await anon.post("/auth/demo", {"client": "native"}, expect=201))
        for _ in range(2)
    ]
    theirs = (await first.get("/dashboards"))[0]["id"]
    await second.get(f"/dashboards/{theirs}", expect=404)
    await second.post(f"/dashboards/{theirs}/duplicate", expect=404)


# ── Monedas ─────────────────────────────────────────────────────────────────
async def test_mixed_currencies_leave_portfolio_amounts_unknown(admin: Api) -> None:
    for name, currency in (("Uno", "EUR"), ("Dos", "USD")):
        project = await admin.project(name, currency=currency)
        await admin.post(
            f"/projects/{project}/budget",
            {"item": "Equipo", "planned_amount": 1000, "actual_amount": 400},
            expect=201,
        )
    portfolio = await admin.get("/portfolio")
    assert portfolio["has_single_currency"] is False
    values = {k["key"]: k["value"] for k in await admin.get("/kpis/values")}
    assert values["burn"] is None and values["eac"] is None
