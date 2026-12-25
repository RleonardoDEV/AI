"""Página pública de un informe compartido. No hace falta cuenta ni descargar nada.

Es el mismo HTML que se exporta, sin scripts. Un enlace caducado, borrado o inventado
responde igual: desde fuera no se sabe si alguna vez existió.
"""

from __future__ import annotations

from html import escape
from typing import Annotated

import anyio.to_thread
from fastapi import APIRouter, Form
from fastapi.responses import Response
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.passwords import verify_password
from app.context import Ctx, Db
from app.errors import RateLimitError
from app.models import ReportShare, utcnow
from app.reports.render import render_report
from app.reports.render.html import page
from app.services.reports import report_document
from app.services.shares import Shared, find_shared

router = APIRouter(include_in_schema=False)

_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; font-src data:; img-src data:; "
        "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"
    ),
    # La dirección es la llave: no puede salir en la cabecera de otra petición.
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex, nofollow, noarchive",
    "X-Content-Type-Options": "nosniff",
    "Cache-Control": "no-store",
}


def _answer(content: bytes, status: int = 200) -> Response:
    return Response(content, status, headers=_HEADERS, media_type="text/html; charset=utf-8")


def _gone() -> Response:
    title = "Este enlace ya no está disponible"
    text = "Puede que haya caducado o que lo hayan retirado. Pide otro a quien te lo envió."
    return _answer(page(title, f'<main class="gate"><h1>{title}</h1><p>{text}</p></main>'), 404)


def _ask_code(problem: str = "", status: int = 200) -> Response:
    """No dice de quién ni de qué es el informe hasta tener el código."""
    title = "Este informe pide un código"
    described = ' aria-invalid="true" aria-describedby="problem"' if problem else ""
    error = f'<p class="problem" id="problem" role="alert">{escape(problem)}</p>' if problem else ""
    body = (
        f'<main class="gate"><h1>{title}</h1>'
        "<p>Te lo habrá dado, aparte, quien te envió el enlace.</p>"
        '<form method="post"><label for="code">Código</label>'
        '<input id="code" name="code" type="text" required maxlength="64" autocomplete="off" '
        f'autocorrect="off" autocapitalize="none" spellcheck="false" enterkeyhint="go"{described}>'
        f'{error}<button type="submit">Ver el informe</button></form></main>'
    )
    return _answer(page(title, body), status)


async def _show(db: AsyncSession, found: Shared) -> Response:
    document = await report_document(db, found.tenant, found.report)
    await db.execute(
        update(ReportShare)
        .where(ReportShare.id == found.share.id)
        .values(views=ReportShare.views + 1, last_viewed_at=utcnow())
    )
    await db.commit()
    return _answer(await anyio.to_thread.run_sync(render_report, document, "html"))


@router.get("/s/{token}")
async def read_shared(token: str, db: Db) -> Response:
    found = await find_shared(db, token)
    if found is None:
        return _gone()
    return _ask_code() if found.share.code_hash else await _show(db, found)


@router.post("/s/{token}")
async def unlock_shared(
    token: str, context: Ctx, db: Db, code: Annotated[str, Form(max_length=200)] = ""
) -> Response:
    found = await find_shared(db, token)
    if found is None:
        return _gone()
    if found.share.code_hash:
        key = f"share:{found.share.id}"
        try:
            context.share_limiter.check(key)
        except RateLimitError as error:
            return _ask_code(error.message, 429)
        stored = found.share.code_hash
        if not await anyio.to_thread.run_sync(verify_password, code.strip(), stored):
            return _ask_code("Ese código no es correcto.", 403)
        context.share_limiter.clear(key)
    return await _show(db, found)
