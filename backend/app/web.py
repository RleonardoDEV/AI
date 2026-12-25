"""Sirve el cliente web compilado desde la propia API.

Un solo proceso y un solo origen: sin CORS y con la cookie de sesión como
propia. Si la carpeta no existe, la API funciona igual sin interfaz.
"""

from __future__ import annotations

import base64
import hashlib
import re
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from app.config import Settings

# En Windows y en imágenes mínimas de Linux el sistema no conoce estos tipos, y un script con
# el tipo equivocado no se ejecuta.
_TYPES = {
    ".js": "text/javascript",
    ".css": "text/css",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
    ".webmanifest": "application/manifest+json",
}
_INLINE_SCRIPT = re.compile(r"<script>(.*?)</script>", re.DOTALL)


def _security(index: Path) -> dict[str, str]:
    """Cabeceras de seguridad. El único guion en línea permitido es el de `index.html`.

    Ese guion pone el tema antes de pintar nada. Se admite por su huella, que se calcula
    al arrancar: así no hay que acordarse de copiarla cuando cambia.
    """
    scripts = _INLINE_SCRIPT.findall(index.read_text(encoding="utf-8"))
    hashes = [base64.b64encode(hashlib.sha256(s.encode()).digest()).decode() for s in scripts]
    allowed = " ".join(["'self'", *(f"'sha256-{value}'" for value in hashes)])
    return {
        "X-Content-Type-Options": "nosniff",
        "Referrer-Policy": "same-origin",
        "X-Frame-Options": "DENY",
        "Permissions-Policy": "camera=(), geolocation=(), microphone=(), payment=()",
        "Content-Security-Policy": (
            f"default-src 'self'; script-src {allowed}; "
            # Los estilos en línea los usan los gráficos y las posiciones calculadas.
            "style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
            # La letra incrustada viaja dentro del gráfico que se copia como imagen.
            "font-src 'self' data:; connect-src 'self'; worker-src 'self'; "
            "manifest-src 'self'; object-src 'none'; base-uri 'none'; "
            "form-action 'self'; frame-ancestors 'none'"
        ),
    }


def public_origin(request: Request, settings: Settings) -> str:
    """Dirección que se escribe en un enlace que sale de la aplicación."""
    return settings.public_url or str(request.base_url).rstrip("/")


def _headers(path: Path, root: Path) -> dict[str, str]:
    # Los ficheros de assets llevan un hash en el nombre: no cambian nunca.
    is_hashed = path.parent != root and path.relative_to(root).parts[0] == "assets"
    return {"Cache-Control": "public, max-age=31536000, immutable" if is_hashed else "no-cache"}


def mount_web(app: FastAPI, web_dist: str) -> bool:
    root = Path(web_dist).resolve()
    index = root / "index.html"
    if not web_dist or not index.is_file():
        return False
    security = _security(index)

    @app.get("/{path:path}", include_in_schema=False)
    async def serve(path: str, request: Request) -> Response:
        if path.startswith("api/"):
            return JSONResponse({"detail": "Ruta no encontrada.", "code": "not_found"}, 404)
        target = (root / path).resolve()
        # `resolve` deshace los "..": nada fuera de la carpeta es accesible.
        if path and target.is_relative_to(root) and target.is_file():
            media_type = _TYPES.get(target.suffix)
            headers = security | _headers(target, root)
            return FileResponse(target, media_type=media_type, headers=headers)
        if "." in path.rsplit("/", 1)[-1] and "text/html" not in request.headers.get("accept", ""):
            return JSONResponse({"detail": "Fichero no encontrado.", "code": "not_found"}, 404)
        # Cualquier otra ruta es una pantalla de la aplicación.
        return FileResponse(index, headers=security | _headers(index, root))

    return True
