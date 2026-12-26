"""Inicio de sesión con Microsoft Entra ID.

El navegador va a Microsoft y vuelve con un código; el canje lo hace el servidor. Al
navegador no le llega ningún token de Microsoft, y aquí tampoco se guarda: sirve para saber
quién es la persona y se olvida. Desde ese momento manda la sesión propia, que se puede
cortar en el acto.

Microsoft desaconseja montar estas peticiones a mano, así que las hace su biblioteca. MSAL
no valida el `id_token` desde la versión 1.38: eso se hace aquí, entero.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import hmac
import threading
import warnings
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

import httpx
import jwt
import msal
import structlog
from cryptography.hazmat.primitives.serialization import load_pem_private_key
from cryptography.hazmat.primitives.serialization.pkcs12 import load_key_and_certificates
from cryptography.x509 import load_pem_x509_certificate

from app.config import Settings
from app.models import UserRole

log = structlog.get_logger(__name__)
# Recomienda que Microsoft conteste con un formulario (POST). Ese POST viene de otra web y
# llega sin la cookie que ata el viaje a este navegador, salvo abriéndola a cualquier sitio.
# Con la respuesta en la dirección no se pierde nada: el código solo vale una vez, junto a la
# credencial de este servidor y al secreto del viaje (PKCE), y la dirección ni se registra ni
# se queda en el historial.
warnings.filterwarnings("ignore", message="response_mode='form_post'", category=UserWarning)

Reason = Literal["cancelled", "expired", "failed", "unavailable"]
# Microsoft y este servidor no tienen el reloj igual al segundo.
_LEEWAY_SECONDS = 120
_REQUIRED = ["aud", "exp", "iat", "iss", "nonce", "oid", "tid"]


class EntraError(Exception):
    """No se ha podido saber quién es. `reason` es lo que se le cuenta a la persona."""

    def __init__(self, reason: Reason) -> None:
        super().__init__(reason)
        self.reason: Reason = reason


@dataclass(frozen=True, slots=True)
class EntraIdentity:
    # Lo único que identifica: el correo y el nombre pueden cambiar o reutilizarse.
    oid: str
    name: str
    email: str
    # Rol de aplicación que Entra ID ha dado a la persona, si le ha dado alguno.
    role: UserRole | None


class _Forgetful(msal.TokenCache):  # type: ignore[misc]
    """MSAL guardaría en memoria los tokens de todo el mundo. No se usan: no se guardan."""

    def add(self, *_: Any, **__: Any) -> None:
        return None


class _Http(httpx.Client):
    """MSAL entrega la petición firmada en bytes. `requests` los manda tal cual; httpx
    escribiría «b'…'» y Microsoft no reconocería la firma."""

    def post(self, url: Any, *, data: Any = None, **rest: Any) -> httpx.Response:
        plain = {k: v.decode() if isinstance(v, bytes) else v for k, v in (data or {}).items()}
        return super().post(url, data=plain, **rest)


def _role(names: object) -> UserRole | None:
    """El rol más alto de los que trae el token. Los demás roles no son nuestros."""
    given = {str(name).upper() for name in names} if isinstance(names, list) else set()
    return next((r for r in (UserRole.ADMIN, UserRole.MEMBER, UserRole.VIEWER) if r in given), None)


def _credential(settings: Settings) -> tuple[Any, dt.date | None]:
    """Con qué demuestra este servidor quién es ante Microsoft, y el último día que vale.

    Con certificado, la clave no viaja nunca: firma una petición que caduca en minutos. Se
    lee al arrancar: si no vale, se sabe entonces y no cuando alguien quiere entrar.
    """
    path, password = settings.azure_api_certificate, settings.azure_api_certificate_password
    if not path:
        # Cuándo caduca un secreto solo lo sabe Microsoft.
        return settings.azure_api_client_secret, None
    secret = password.encode() or None
    try:
        raw = Path(path).read_bytes()
        if b"-----BEGIN" not in raw:
            key, certificate, _ = load_key_and_certificates(raw, secret)
            given = {"private_key_pfx_path": path}
        else:
            key, certificate = load_pem_private_key(raw, secret), load_pem_x509_certificate(raw)
            given = {"private_key": raw.decode(), "public_certificate": raw.decode()}
    except OSError as error:
        raise ValueError(
            f"No se puede leer el certificado de AZURE_API_CERTIFICATE ({path}): {error.strerror}."
        ) from error
    except (ValueError, TypeError) as error:
        raise ValueError(
            "AZURE_API_CERTIFICATE tiene que ser un .pem con la clave privada y el certificado, "
            "o un .pfx. Si la clave lleva contraseña, va en AZURE_API_CERTIFICATE_PASSWORD."
        ) from error
    if not key or not certificate or key.public_key() != certificate.public_key():
        raise ValueError("La clave privada de AZURE_API_CERTIFICATE no es la de su certificado.")
    until = certificate.not_valid_after_utc.astimezone(ZoneInfo(settings.timezone)).date()
    return given | {"passphrase": password}, until


class EntraClient:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._credential, self.certificate_expires = _credential(settings)
        self._http = _Http(timeout=10)
        self._lock = threading.Lock()
        self._app: Any = None
        self._issuer = ""
        self._jwks_uri = ""
        self._keys: dict[str, jwt.PyJWK] = {}

    async def begin(self, redirect_uri: str) -> dict[str, Any]:
        """Lo que hay que recordar hasta que vuelva. `auth_uri` es adonde se le manda."""
        flow: dict[str, Any] = await self._run(self._begin, redirect_uri)
        return flow

    async def finish(self, flow: dict[str, Any], answer: dict[str, str]) -> EntraIdentity:
        identity: EntraIdentity = await self._run(self._finish, flow, answer)
        return identity

    async def close(self) -> None:
        await asyncio.to_thread(self._http.close)

    async def _run(self, call: Any, *args: Any) -> Any:
        try:
            return await asyncio.to_thread(call, *args)
        except httpx.HTTPError as error:
            log.warning("entra.unavailable", error=type(error).__name__)
            raise EntraError("unavailable") from error

    def _client(self) -> Any:
        """Se crea al hacer falta: arrancar no puede depender de que Microsoft conteste."""
        with self._lock:
            if self._app is None:
                authority = self._settings.entra_authority
                found = self._http.get(f"{authority}/v2.0/.well-known/openid-configuration")
                if found.status_code != httpx.codes.OK:
                    log.error("entra.wrong_tenant", status=found.status_code)
                    raise EntraError("unavailable")
                about = found.json()
                self._issuer, self._jwks_uri = about["issuer"], about["jwks_uri"]
                self._app = msal.ConfidentialClientApplication(
                    self._settings.azure_api_client_id,
                    client_credential=self._credential,
                    authority=authority,
                    token_cache=_Forgetful(),
                    http_client=self._http,
                    # No se va a actuar en su nombre cuando no esté: no se pide poder hacerlo.
                    exclude_scopes=["offline_access"],
                    instance_discovery=False,
                )
            return self._app

    def _begin(self, redirect_uri: str) -> dict[str, Any]:
        flow: dict[str, Any] = self._client().initiate_auth_code_flow(
            [], redirect_uri=redirect_uri, prompt="select_account"
        )
        return flow

    def _finish(self, flow: dict[str, Any], answer: dict[str, str]) -> EntraIdentity:
        try:
            result = self._client().acquire_token_by_auth_code_flow(flow, answer)
        except ValueError as error:
            # La respuesta no es la de este viaje: el `state` no coincide.
            raise EntraError("expired") from error
        except RuntimeError as error:
            # Es como MSAL dice que el `nonce` no es el que se envió.
            log.error("entra.invalid_token", error="nonce")
            raise EntraError("failed") from error
        if "id_token" not in result:
            code = str(result.get("error", ""))
            # La descripción puede llevar el correo de la persona: no va al registro.
            log.warning(
                "entra.refused",
                error=code,
                codes=result.get("error_codes"),
                correlation_id=result.get("correlation_id"),
            )
            raise EntraError("cancelled" if code == "access_denied" else "failed")
        nonce = parse_qs(urlsplit(flow["auth_uri"]).query)["nonce"][0]
        claims = self._claims(result["id_token"], nonce)
        email = str(claims.get("email") or claims.get("preferred_username") or "")
        return EntraIdentity(
            oid=claims["oid"],
            name=str(claims.get("name") or email or "Sin nombre")[:120],
            email=email[:254].lower(),
            role=_role(claims.get("roles")),
        )

    def _claims(self, token: str, nonce: str) -> dict[str, Any]:
        try:
            key = self._key(str(jwt.get_unverified_header(token).get("kid")))
            claims: dict[str, Any] = jwt.decode(
                token,
                key,
                algorithms=["RS256"],
                audience=self._settings.azure_api_client_id,
                issuer=self._issuer,
                leeway=_LEEWAY_SECONDS,
                options={"require": _REQUIRED},
            )
        except jwt.PyJWTError as error:
            log.error("entra.invalid_token", error=type(error).__name__)
            raise EntraError("failed") from error
        is_ours = f"/{claims['tid']}/" in self._issuer
        if not is_ours or not hmac.compare_digest(str(claims["nonce"]).encode(), nonce.encode()):
            log.error("entra.invalid_token", error="nonce" if is_ours else "tid")
            raise EntraError("failed")
        return claims

    def _key(self, kid: str) -> jwt.PyJWK:
        if kid not in self._keys:
            # Microsoft cambia de clave cada cierto tiempo: una desconocida se busca.
            published = self._http.get(self._jwks_uri).raise_for_status().json()
            self._keys = {k.key_id: k for k in jwt.PyJWKSet.from_dict(published).keys if k.key_id}
        if kid not in self._keys:
            raise jwt.InvalidKeyError("clave desconocida")
        return self._keys[kid]
