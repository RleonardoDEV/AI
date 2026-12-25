"""Sirve el cliente web compilado desde la propia API.

Un solo proceso y un solo origen: sin CORS y con la cookie de sesión como
propia. Si la carpeta no existe, la API funciona igual sin interfaz.
"""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from app.config import Settings

_SECURITY = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
    "X-Frame-Options": "DENY",
    "Permissions-Policy": "camera=(), geolocation=(), payment=()",
    # Los estilos en línea los usan los gráficos SVG. Los scripts, nunca.
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' data: blob:; font-src 'self'; connect-src 'self'; "
        "worker-src 'self'; manifest-src 'self'; object-src 'none'; base-uri 'none'; "
        "form-action 'self'; frame-ancestors 'none'"
    ),
}


def public_origin(request: Request, settings: Settings) -> str:
    """Dirección que se escribe en un enlace que sale de la aplicación."""
    return settings.public_url or str(request.base_url).rstrip("/")


def _headers(path: Path, root: Path) -> dict[str, str]:
    # Los ficheros de assets llevan un hash en el nombre: no cambian nunca.
    is_hashed = path.parent != root and path.relative_to(root).parts[0] == "assets"
    cache = "public, max-age=31536000, immutable" if is_hashed else "no-cache"
    return {**_SECURITY, "Cache-Control": cache}


def mount_web(app: FastAPI, web_dist: str) -> bool:
    root = Path(web_dist).resolve()
    index = root / "index.html"
    if not web_dist or not index.is_file():
        return False

    @app.get("/{path:path}", include_in_schema=False)
    async def serve(path: str, request: Request) -> Response:
        if path.startswith("api/"):
            return JSONResponse({"detail": "Ruta no encontrada.", "code": "not_found"}, 404)
        target = (root / path).resolve()
        # `resolve` deshace los "..": nada fuera de la carpeta es accesible.
        if path and target.is_relative_to(root) and target.is_file():
            return FileResponse(target, headers=_headers(target, root))
        if "." in path.rsplit("/", 1)[-1] and "text/html" not in request.headers.get("accept", ""):
            return JSONResponse({"detail": "Fichero no encontrado.", "code": "not_found"}, 404)
        # Cualquier otra ruta es una pantalla de la aplicación.
        return FileResponse(index, headers=_headers(index, root))

    return True
