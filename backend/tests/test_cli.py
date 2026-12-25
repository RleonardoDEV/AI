"""Las órdenes para quien tiene acceso al servidor."""

from __future__ import annotations

from sqlalchemy import select

from app.cli import _invite, main
from app.models import AuditLog
from tests.api import PASSWORD, Api


def test_demo_runs_the_whole_chain(capsys) -> None:  # type: ignore[no-untyped-def]
    assert main(["demo"]) == 0
    assert "PROJECT HEALTH" in capsys.readouterr().out


async def test_the_only_admin_can_get_back_in(admin: Api) -> None:
    token = await _invite(admin.context.db, " Ada@Example.com ")
    assert token is not None
    new = PASSWORD + " y nueva"
    other = admin.anonymous()
    accepted = await other.post(
        "/auth/invitations/accept", {"token": token, "password": new, "client": "native"}
    )
    assert accepted["me"]["id"] == admin.me["id"]
    # La contraseña perdida y las sesiones de antes dejan de valer.
    await admin.get("/auth/me", expect=401)
    async with admin.context.db.sessions() as db:
        done = await db.scalar(select(AuditLog).where(AuditLog.action == "user.invited"))
    assert done is not None
    assert done.user_id is None


async def test_there_is_no_link_for_who_has_no_account(admin: Api, demo: Api) -> None:
    assert await _invite(admin.context.db, "nadie@example.com") is None
    # Las cuentas de la demostración son de paso.
    assert await _invite(demo.context.db, demo.me["email"]) is None
    leo = await admin.invite("Leo")
    await admin.patch(f"/users/{leo.me['id']}", {"is_active": False})
    assert await _invite(admin.context.db, "leo@example.com") is None
