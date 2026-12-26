"""Entrar con Microsoft: quién pasa, quién no y qué se cree de lo que llega.

El Microsoft de estas pruebas publica su clave y firma los tokens como el de verdad; lo que
no se ha podido probar aquí es contra un directorio real.
"""

from __future__ import annotations

import datetime as dt
import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
import respx
from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import (
    BestAvailableEncryption,
    Encoding,
    NoEncryption,
    PrivateFormat,
    pkcs12,
)
from sqlalchemy import func, select, update

from app.auth.entra import EntraClient
from app.cli import _invite
from app.config import Settings
from app.context import AppContext
from app.db import Database
from app.models import (
    AppUser,
    AuditLog,
    Invitation,
    OneTimeKey,
    Tenant,
    UserSession,
    utcnow,
)
from app.services.maintenance import run_maintenance
from tests.api import PASSWORD, Api
from tests.conftest import _client
from tests.factories import TODAY

TENANT = "11111111-2222-3333-4444-555555555555"
CLIENT = "99999999-8888-7777-6666-555555555555"
BASE = "https://login.microsoftonline.com"
ISSUER = f"{BASE}/{TENANT}/v2.0"
HOME = "https://proyectos.example.com"
ABOUT = {
    "issuer": ISSUER,
    "authorization_endpoint": f"{BASE}/{TENANT}/oauth2/v2.0/authorize",
    "token_endpoint": f"{BASE}/{TENANT}/oauth2/v2.0/token",
    "jwks_uri": f"{BASE}/{TENANT}/discovery/v2.0/keys",
}


class Microsoft:
    """Lo que hace falta del proveedor: descubrimiento, claves y canje del código."""

    def __init__(self, router: respx.MockRouter) -> None:
        self.keys = {"uno": rsa.generate_private_key(public_exponent=65537, key_size=2048)}
        self.kid = "uno"
        self.reply: dict[str, Any] = {}
        self.discovery = router.get(f"{ISSUER}/.well-known/openid-configuration")
        self.discovery.respond(json=ABOUT)
        self.published = router.get(ABOUT["jwks_uri"])
        self.published.mock(side_effect=lambda _: httpx.Response(200, json=self.jwks()))
        self.token = router.post(ABOUT["token_endpoint"])
        self.token.mock(side_effect=lambda _: httpx.Response(200, json=self.reply))

    def jwks(self) -> dict[str, Any]:
        algorithm = jwt.algorithms.RSAAlgorithm
        return {
            "keys": [
                {**algorithm.to_jwk(key.public_key(), as_dict=True), "kid": kid, "use": "sig"}
                for kid, key in self.keys.items()
            ]
        }

    def claims(self, who: str, trip: str, **changes: Any) -> dict[str, Any]:
        now = int(time.time())
        base = {
            "iss": ISSUER,
            "aud": CLIENT,
            "tid": TENANT,
            "oid": who,
            "sub": f"sub-{who}",
            "name": "Ana Ruiz",
            "preferred_username": "Ana.Ruiz@example.com",
            "nonce": trip,
            "iat": now,
            "nbf": now,
            "exp": now + 3600,
        }
        return {k: v for k, v in (base | changes).items() if v is not None}

    def sign(self, claims: dict[str, Any], key: Any = None, algorithm: str = "RS256") -> str:
        secret = self.keys[self.kid] if key is None else key
        return jwt.encode(claims, secret, algorithm=algorithm, headers={"kid": self.kid})


@pytest.fixture
def microsoft() -> Iterator[Microsoft]:
    with respx.mock(assert_all_called=False) as router:
        yield Microsoft(router)


def corporate(**changes: Any) -> Settings:
    settings = Settings(
        _env_file=None,
        app_env="local",
        log_level="ERROR",
        auth_provider="entra",
        azure_tenant_id=TENANT,
        azure_api_client_id=CLIENT,
        public_url=HOME,
        **({"azure_api_client_secret": "secreto-de-la-app"} | changes),
    )
    settings.validate_runtime()
    return settings


def browser(settings: Settings, database: Database) -> Api:
    """Un navegador ante una instalación que usa cuentas de Microsoft."""
    context = AppContext(
        settings=settings, db=database, fixed_today=TODAY, entra=EntraClient(settings)
    )
    api = _client(context)
    api.http.headers["x-atalaya-client"] = "web"
    return api


@pytest.fixture
async def corp(database: Database, microsoft: Microsoft) -> AsyncIterator[Api]:
    api = browser(corporate(), database)
    yield api
    await api.http.aclose()


async def sign_in(
    api: Api,
    microsoft: Microsoft,
    oid: str = "oid-ana",
    *,
    start: dict[str, Any] | None = None,
    query: dict[str, str] | None = None,
    token: str | None = None,
    **changes: Any,
) -> str:
    """El viaje entero. Devuelve la dirección en la que acaba la persona."""
    begun = await api.post("/auth/entra/start", start or {})
    asked = {k: v[0] for k, v in parse_qs(urlsplit(begun["url"]).query).items()}
    claims = microsoft.claims(oid, asked["nonce"], **changes)
    microsoft.reply = {
        "token_type": "Bearer",
        "access_token": "de-microsoft",
        "id_token": token or microsoft.sign(claims),
    }
    answer = query if query is not None else {"code": "codigo", "state": asked["state"]}
    back = await api.get("/auth/entra/callback", expect=303, params=answer)
    return str(back.headers["location"])


async def found(api: Api, microsoft: Microsoft) -> Api:
    """Ana, que ha creado el espacio."""
    assert await sign_in(api, microsoft, start={"workspace": "Acme"}) == f"{HOME}/"
    api.me = await api.get("/auth/me")
    return api


async def test_first_person_creates_the_workspace_and_runs_it(
    corp: Api, microsoft: Microsoft
) -> None:
    config = await corp.get("/config")
    assert (config["auth"], config["needs_setup"]) == ("entra", True)
    await found(corp, microsoft)
    assert corp.me["name"] == "Ana Ruiz"
    assert corp.me["email"] == "ana.ruiz@example.com"
    assert corp.me["is_admin"] is True
    assert corp.me["has_password"] is False
    assert corp.me["workspace"]["name"] == "Acme"
    assert (await corp.get("/config"))["needs_setup"] is False
    assert len(await corp.get("/dashboards")) > 0


async def test_what_is_asked_of_microsoft_is_the_least(corp: Api, microsoft: Microsoft) -> None:
    begun = await corp.post("/auth/entra/start", {})
    asked = {k: v[0] for k, v in parse_qs(urlsplit(begun["url"]).query).items()}
    assert asked["redirect_uri"] == f"{HOME}/api/v1/auth/entra/callback"
    assert asked["response_type"] == "code"
    assert asked["code_challenge_method"] == "S256"
    # Ni permiso para actuar cuando no está, ni acceso a sus datos.
    assert set(asked["scope"].split()) == {"openid", "profile"}
    assert "secreto" not in begun["url"]


async def test_coming_back_uses_the_same_account(corp: Api, microsoft: Microsoft) -> None:
    await found(corp, microsoft)
    again = corp.anonymous()
    again.http.headers["x-atalaya-client"] = "web"
    # Le han cambiado el nombre y el correo: sigue siendo la misma persona.
    where = await sign_in(
        again, microsoft, start={"next": "/work?view=week"}, preferred_username="otra@example.com"
    )
    assert where == f"{HOME}/work?view=week"
    assert (await again.get("/auth/me"))["id"] == corp.me["id"]


async def test_belonging_to_the_organization_is_not_enough(corp: Api, microsoft: Microsoft) -> None:
    await found(corp, microsoft)
    stranger = corp.anonymous()
    assert await sign_in(stranger, microsoft, "oid-beto") == f"{HOME}/?signin=no_access"
    await stranger.get("/auth/me", expect=401)
    async with corp.context.db.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(AppUser)) == 1


async def test_an_invitation_links_whoever_has_it(corp: Api, microsoft: Microsoft) -> None:
    await found(corp, microsoft)
    invited = await corp.post(
        "/users", {"name": "Beto", "email": "beto@example.com", "role": "VIEWER"}, expect=201
    )
    assert invited["user"]["is_pending"] is True
    beto = corp.anonymous()
    start = {"invitation": invited["token"]}
    # Su usuario de Microsoft no se parece al correo al que se le invitó: da igual.
    where = await sign_in(
        beto, microsoft, "oid-beto", start=start, preferred_username="b.lopez@corp.example"
    )
    assert where == f"{HOME}/"
    me = await beto.get("/auth/me")
    assert (me["id"], me["role"]) == (invited["user"]["id"], "VIEWER")
    people = await corp.get("/users")
    assert not any(user["is_pending"] for user in people)
    # El enlace no sirve dos veces.
    other = corp.anonymous()
    await other.post("/auth/entra/start", start, expect=404)


async def test_the_same_email_does_not_prove_who_it_is(corp: Api, microsoft: Microsoft) -> None:
    await found(corp, microsoft)
    await corp.post(
        "/users", {"name": "Beto", "email": "beto@example.com", "role": "ADMIN"}, expect=201
    )
    thief = corp.anonymous()
    mail = {"preferred_username": "beto@example.com", "email": "beto@example.com"}
    assert await sign_in(thief, microsoft, "oid-otro", **mail) == f"{HOME}/?signin=no_access"
    # Tampoco si Entra le ha dado un rol: no se queda con la cuenta de otra persona.
    where = await sign_in(thief, microsoft, "oid-otro", roles=["Member"], **mail)
    assert where == f"{HOME}/?signin=email"


async def test_one_microsoft_account_is_one_person_here(corp: Api, microsoft: Microsoft) -> None:
    await found(corp, microsoft)
    invited = await corp.post(
        "/users", {"name": "Beto", "email": "beto@example.com", "role": "MEMBER"}, expect=201
    )
    ana = corp.anonymous()
    where = await sign_in(ana, microsoft, "oid-ana", start={"invitation": invited["token"]})
    assert where == f"{HOME}/?signin=taken"


async def test_an_invitation_can_expire_on_the_way(corp: Api, microsoft: Microsoft) -> None:
    await found(corp, microsoft)
    invited = await corp.post(
        "/users", {"name": "Beto", "email": "beto@example.com", "role": "MEMBER"}, expect=201
    )
    beto = corp.anonymous()
    begun = await beto.post("/auth/entra/start", {"invitation": invited["token"]})
    async with corp.context.db.sessions() as db:
        await db.execute(update(Invitation).values(expires_at=utcnow() - dt.timedelta(hours=1)))
        await db.commit()
    asked = {k: v[0] for k, v in parse_qs(urlsplit(begun["url"]).query).items()}
    microsoft.reply = {
        "access_token": "x",
        "id_token": microsoft.sign(microsoft.claims("oid-beto", asked["nonce"])),
    }
    back = await beto.get(
        "/auth/entra/callback", expect=303, params={"code": "c", "state": asked["state"]}
    )
    assert back.headers["location"] == f"{HOME}/?signin=invitation"


async def test_roles_given_in_entra_open_the_door_and_rule(corp: Api, microsoft: Microsoft) -> None:
    await found(corp, microsoft)
    carla = corp.anonymous()
    mail = {"preferred_username": "carla@example.com", "name": "Carla"}
    assert await sign_in(carla, microsoft, "oid-c", roles=["Otro", "viewer"], **mail) == f"{HOME}/"
    assert (await carla.get("/auth/me"))["role"] == "VIEWER"
    await sign_in(carla, microsoft, "oid-c", roles=["Viewer", "Member"], **mail)
    assert (await carla.get("/auth/me"))["role"] == "MEMBER"
    # Quitarle el rol en Entra no la echa: para eso está desactivar la cuenta.
    await sign_in(carla, microsoft, "oid-c", **mail)
    assert (await carla.get("/auth/me"))["role"] == "MEMBER"
    async with corp.context.db.sessions() as db:
        actions = set(await db.scalars(select(AuditLog.action)))
    assert "user.joined" in actions


async def test_entra_cannot_leave_the_workspace_without_an_admin(
    corp: Api, microsoft: Microsoft
) -> None:
    await found(corp, microsoft)
    await sign_in(corp, microsoft, roles=["Viewer"])
    assert (await corp.get("/auth/me"))["role"] == "ADMIN"


async def test_a_deactivated_account_does_not_come_back(corp: Api, microsoft: Microsoft) -> None:
    await found(corp, microsoft)
    carla = corp.anonymous()
    await sign_in(carla, microsoft, "oid-c", roles=["Member"], preferred_username="c@example.com")
    user = (await carla.get("/auth/me"))["id"]
    await corp.patch(f"/users/{user}", {"is_active": False})
    await carla.get("/auth/me", expect=401)
    where = await sign_in(carla, microsoft, "oid-c", roles=["Admin"])
    assert where == f"{HOME}/?signin=no_access"


@pytest.mark.parametrize(
    "changes",
    [
        {"aud": "otra-aplicacion"},
        {"iss": f"{BASE}/otra-organizacion/v2.0"},
        {"tid": "99999999-0000-0000-0000-000000000000"},
        {"nonce": "de-otro-viaje"},
        {"nonce": None},
        {"oid": None},
        {"exp": int(time.time()) - 3600},
        {"nbf": int(time.time()) + 3600},
    ],
    ids=["aud", "iss", "tid", "nonce", "sin nonce", "sin oid", "caducado", "aún no vale"],
)
async def test_tokens_that_are_not_for_this_sign_in_are_refused(
    corp: Api, microsoft: Microsoft, changes: dict[str, Any]
) -> None:
    where = await sign_in(corp, microsoft, start={"workspace": "Acme"}, **changes)
    assert where == f"{HOME}/?signin=failed"
    assert (await corp.get("/config"))["needs_setup"] is True


@pytest.mark.parametrize("forgery", ["otra clave", "sin firma", "clave simétrica"])
async def test_forged_tokens_are_refused(corp: Api, microsoft: Microsoft, forgery: str) -> None:
    begun = await corp.post("/auth/entra/start", {"workspace": "Acme"})
    asked = {k: v[0] for k, v in parse_qs(urlsplit(begun["url"]).query).items()}
    claims = microsoft.claims("oid-ana", asked["nonce"])
    if forgery == "otra clave":
        fake = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        token = microsoft.sign(claims, key=fake)
    elif forgery == "sin firma":
        token = microsoft.sign(claims, key="", algorithm="none")
    else:
        token = microsoft.sign(claims, key="x" * 64, algorithm="HS256")
    microsoft.reply = {"access_token": "x", "id_token": token}
    back = await corp.get(
        "/auth/entra/callback", expect=303, params={"code": "c", "state": asked["state"]}
    )
    assert back.headers["location"] == f"{HOME}/?signin=failed"


async def test_new_signing_keys_are_picked_up(corp: Api, microsoft: Microsoft) -> None:
    await found(corp, microsoft)
    microsoft.keys = {"dos": rsa.generate_private_key(public_exponent=65537, key_size=2048)}
    microsoft.kid = "dos"
    assert await sign_in(corp, microsoft) == f"{HOME}/"
    assert microsoft.published.call_count == 2


async def test_the_answer_must_belong_to_this_browser(corp: Api, microsoft: Microsoft) -> None:
    # Alguien empieza el viaje y le pasa la respuesta a otra persona.
    begun = await corp.post("/auth/entra/start", {})
    asked = {k: v[0] for k, v in parse_qs(urlsplit(begun["url"]).query).items()}
    answer = {"code": "codigo", "state": asked["state"]}
    victim = corp.anonymous()
    back = await victim.get("/auth/entra/callback", expect=303, params=answer)
    assert back.headers["location"] == f"{HOME}/?signin=expired"
    assert microsoft.token.call_count == 0
    where = await sign_in(corp, microsoft, query={"code": "codigo", "state": "inventado"})
    assert where == f"{HOME}/?signin=expired"


async def test_a_trip_is_used_once_and_expires(corp: Api, microsoft: Microsoft) -> None:
    begun = await corp.post("/auth/entra/start", {"workspace": "Acme"})
    asked = {k: v[0] for k, v in parse_qs(urlsplit(begun["url"]).query).items()}
    async with corp.context.db.sessions() as db:
        await db.execute(update(OneTimeKey).values(expires_at=utcnow() - dt.timedelta(minutes=1)))
        await db.commit()
    answer = {"code": "codigo", "state": asked["state"]}
    back = await corp.get("/auth/entra/callback", expect=303, params=answer)
    assert back.headers["location"] == f"{HOME}/?signin=expired"
    await found(corp, microsoft)
    async with corp.context.db.sessions() as db:
        used = select(func.count()).where(OneTimeKey.expires_at > utcnow())
        assert await db.scalar(used) == 0


async def test_saying_no_in_microsoft_is_not_an_error(corp: Api, microsoft: Microsoft) -> None:
    begun = await corp.post("/auth/entra/start", {})
    state = parse_qs(urlsplit(begun["url"]).query)["state"][0]
    refusal = {"error": "access_denied", "error_description": "canceló", "state": state}
    back = await corp.get("/auth/entra/callback", expect=303, params=refusal)
    assert back.headers["location"] == f"{HOME}/?signin=cancelled"


async def test_microsoft_down_is_said_as_such(corp: Api, microsoft: Microsoft) -> None:
    microsoft.discovery.mock(side_effect=httpx.ConnectError("sin red"))
    refused = await corp.post("/auth/entra/start", {}, expect=503)
    assert "Microsoft" in refused["detail"]
    microsoft.discovery.mock(side_effect=None, return_value=httpx.Response(200, json=ABOUT))
    begun = await corp.post("/auth/entra/start", {})
    state = parse_qs(urlsplit(begun["url"]).query)["state"][0]
    microsoft.token.mock(side_effect=httpx.ReadTimeout("tarda"))
    back = await corp.get("/auth/entra/callback", expect=303, params={"code": "c", "state": state})
    assert back.headers["location"] == f"{HOME}/?signin=unavailable"


@pytest.mark.parametrize(
    "target", ["//evil.example", "/\\evil.example", "https://evil.example", "javascript:alert(1)"]
)
async def test_it_never_sends_anyone_to_another_site(
    corp: Api, microsoft: Microsoft, target: str
) -> None:
    where = await sign_in(corp, microsoft, start={"workspace": "Acme", "next": target})
    assert where == f"{HOME}/"


async def test_there_are_no_passwords_with_entra(corp: Api, microsoft: Microsoft) -> None:
    person = {"name": "Eve", "email": "eve@example.com", "password": PASSWORD}
    for path, body in (
        ("/auth/setup", {"workspace": "Otra", **person}),
        ("/auth/login", {"email": "eve@example.com", "password": PASSWORD}),
        ("/auth/invitations/accept", {"token": "x", "password": PASSWORD}),
    ):
        assert (await corp.post(path, body, expect=403))["code"] == "entra"
    await found(corp, microsoft)
    changed = await corp.post(
        "/auth/password", {"current": PASSWORD, "new": PASSWORD + "2"}, expect=403
    )
    assert changed["code"] == "entra"


async def test_sessions_end_even_if_they_are_used_every_day(
    corp: Api, microsoft: Microsoft
) -> None:
    await found(corp, microsoft)
    async with corp.context.db.sessions() as db:
        session = await db.scalar(select(UserSession))
        assert session is not None
        ends = session.expires_at
        assert ends - utcnow() < dt.timedelta(days=7)
        session.last_seen_at = utcnow() - dt.timedelta(days=1)
        await db.commit()
    await corp.get("/auth/me")
    async with corp.context.db.sessions() as db:
        assert await db.scalar(select(UserSession.expires_at)) == ends


async def test_nothing_from_microsoft_is_kept(corp: Api, microsoft: Microsoft) -> None:
    await found(corp, microsoft)
    entra = corp.context.entra
    assert entra is not None
    cached = entra._app.token_cache
    assert not list(cached.search(cached.CredentialType.ACCESS_TOKEN))
    assert not list(cached.search(cached.CredentialType.ID_TOKEN))
    async with corp.context.db.sessions() as db:
        assert await db.scalar(select(func.count()).select_from(OneTimeKey)) == 0


def _certificate(key: rsa.RSAPrivateKey, days: int = 365) -> x509.Certificate:
    name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "atalaya")])
    today = dt.datetime.combine(TODAY, dt.time(12), dt.UTC)
    return (
        x509.CertificateBuilder(name, name, key.public_key(), x509.random_serial_number())
        .not_valid_before(today - dt.timedelta(days=400))
        .not_valid_after(today + dt.timedelta(days=days))
        .sign(key, hashes.SHA256())
    )


def _pem(key: rsa.RSAPrivateKey, password: str = "") -> bytes:
    lock = BestAvailableEncryption(password.encode()) if password else NoEncryption()
    return key.private_bytes(Encoding.PEM, PrivateFormat.PKCS8, lock)


@pytest.mark.parametrize("kind", ["pem", "certificado primero", "con contraseña", "pfx"])
async def test_with_a_certificate_no_secret_travels(
    kind: str, microsoft: Microsoft, database: Database, tmp_path: Path
) -> None:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    certificate = _certificate(key)
    public = certificate.public_bytes(Encoding.PEM)
    password = "abretesesamo" if kind in ("con contraseña", "pfx") else ""
    path = tmp_path / ("entra.pfx" if kind == "pfx" else "entra.pem")
    path.write_bytes(
        {
            "pem": lambda: _pem(key) + public,
            "certificado primero": lambda: public + _pem(key),
            "con contraseña": lambda: _pem(key, password) + public,
            "pfx": lambda: pkcs12.serialize_key_and_certificates(
                b"atalaya", key, certificate, None, BestAvailableEncryption(password.encode())
            ),
        }[kind]()
    )
    corp = browser(
        corporate(
            azure_api_client_secret="",
            azure_api_certificate=str(path),
            azure_api_certificate_password=password,
        ),
        database,
    )
    await found(corp, microsoft)
    sent = parse_qs(microsoft.token.calls.last.request.content.decode())
    assert "client_secret" not in sent
    claims = jwt.decode(
        sent["client_assertion"][0],
        key.public_key(),
        algorithms=["PS256"],
        audience=ABOUT["token_endpoint"],
        issuer=CLIENT,
    )
    assert claims["exp"] - time.time() < 15 * 60
    await corp.http.aclose()


def test_a_certificate_that_is_no_use_is_said_when_starting(tmp_path: Path) -> None:
    mine, other = (rsa.generate_private_key(public_exponent=65537, key_size=2048) for _ in "ab")
    public = _certificate(mine).public_bytes(Encoding.PEM)
    path = tmp_path / "entra.pem"
    for content, message in (
        (None, "No se puede leer"),
        (public, "clave privada y el certificado"),
        (_pem(mine), "clave privada y el certificado"),
        (_pem(mine, "otra") + public, "AZURE_API_CERTIFICATE_PASSWORD"),
        (_pem(other) + public, "no es la de su certificado"),
    ):
        if content is not None:
            path.write_bytes(content)
        with pytest.raises(ValueError, match=message):
            EntraClient(corporate(azure_api_certificate=str(path)))


async def test_admins_are_told_before_the_certificate_expires(
    corp: Api, microsoft: Microsoft, tmp_path: Path
) -> None:
    await found(corp, microsoft)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    path = tmp_path / "entra.pem"
    seen: dict[int, list[str]] = {}
    for left in (31, 30, 12, 7, 1, 0, -3):
        path.write_bytes(_pem(key) + _certificate(key, left).public_bytes(Encoding.PEM))
        corp.context.entra = EntraClient(corporate(azure_api_certificate=str(path)))
        for _ in range(2):
            await run_maintenance(corp.context)
        notices = (await corp.get("/inbox", params={"tab": "priority"}))["items"]
        seen[left] = [
            n["title"].removeprefix("El certificado para entrar con Microsoft ") for n in notices
        ]
        await corp.post("/inbox", {"action": "archive"})
    assert seen == {
        31: [],
        30: ["caduca en 30 días"],
        12: ["caduca en 12 días"],
        7: ["caduca en 7 días"],
        1: ["caduca en 1 día"],
        0: ["caduca hoy"],
        -3: ["ha caducado"],
    }
    state = await corp.get("/workspace/sign-in")
    assert state == {"provider": "entra", "certificate_expires": "2026-12-21"}


async def test_the_same_certificate_is_not_announced_every_day(
    corp: Api, microsoft: Microsoft, tmp_path: Path
) -> None:
    await found(corp, microsoft)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    path = tmp_path / "entra.pem"
    path.write_bytes(_pem(key) + _certificate(key, 20).public_bytes(Encoding.PEM))
    corp.context.entra = EntraClient(corporate(azure_api_certificate=str(path)))
    said = []
    for day in range(25):
        corp.context.fixed_today = TODAY + dt.timedelta(days=day)
        await run_maintenance(corp.context)
        notices = (await corp.get("/inbox", params={"tab": "priority"}))["items"]
        if notices:
            said.append(day)
        # Leído y archivado: aun así no se repite.
        await corp.post("/inbox", {"action": "archive"})
    assert said == [0, 13, 20, 21]


async def test_without_entra_there_is_nothing_to_start(anon: Api) -> None:
    assert (await anon.get("/config"))["auth"] == "local"
    refused = await anon.post("/auth/entra/start", {}, expect=403)
    assert refused["code"] == "local"


async def test_moving_from_passwords_to_microsoft(corp: Api, microsoft: Microsoft) -> None:
    """Las cuentas que ya había se unen con un enlace que saca quien tiene el servidor."""
    async with corp.context.db.sessions() as db:
        tenant = Tenant(name="Acme")
        db.add(tenant)
        await db.flush()
        user = AppUser(
            tenant_id=tenant.id,
            email="ada@example.com",
            name="Ada",
            role="ADMIN",
            password_hash="de antes",
        )
        db.add(user)
        await db.commit()
    assert (await corp.get("/config"))["needs_setup"] is False
    assert await sign_in(corp, microsoft, "oid-ada") == f"{HOME}/?signin=no_access"
    token = await _invite(corp.context.db, "ada@example.com")
    assert await sign_in(corp, microsoft, "oid-ada", start={"invitation": token}) == f"{HOME}/"
    me = await corp.get("/auth/me")
    assert (me["id"], me["has_password"]) == (str(user.id), False)
