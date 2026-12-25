"""Conversaciones ficticias de la demostración, con el mismo guion que los proyectos.

Se publican con el código real, en orden: las menciones, los avisos y su prioridad
salen de las reglas de la aplicación y no están escritos a mano.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.dev.demo.portfolio import (
    BERTA,
    CARMEN,
    DIEGO,
    ELENA,
    HUGO,
    IRENE,
    JULIA,
    LUCIA,
    MARCOS,
    MATEO,
    SARA,
    VICTOR,
)
from app.models import AppUser, CommentTarget, Notification, Project
from app.services.comments import item_place, post_comment

TASK, RISK, REGISTER = CommentTarget.TASK, CommentTarget.RISK, CommentTarget.REGISTER
# Lo de hace más días ya lo habrá leído cualquiera.
_READ_AFTER = 3


@dataclass(frozen=True, slots=True)
class Remark:
    project: str
    target: CommentTarget
    key: str
    author: str
    # Hace cuántos días, y a qué hora.
    ago: int
    time: tuple[int, int]
    text: str


REMARKS = (
    Remark(
        "PORTAL",
        RISK,
        "R-3",
        CARMEN,
        9,
        (9, 40),
        "¿Quién puede cubrir la integración durante las vacaciones de Marcos?",
    ),
    Remark(
        "ERP",
        TASK,
        "B4",
        VICTOR,
        8,
        (11, 5),
        "El banco pide la firma de un apoderado de cada sociedad. He pasado el modelo al cliente.",
    ),
    Remark(
        "PORTAL",
        RISK,
        "R-3",
        SARA,
        8,
        (12, 15),
        "Puedo hacerlo yo si antes de irse me deja escritas las notas de la integración.",
    ),
    Remark("ERP", TASK, "B4", CARMEN, 7, (8, 50), "Lo llevo al comité de esta semana."),
    Remark(
        "PORTAL",
        TASK,
        "D1",
        MARCOS,
        6,
        (9, 20),
        "El proveedor dice que el entorno de pruebas ya existe, pero falta que den de alta "
        "nuestras direcciones. Les he enviado la lista otra vez.",
    ),
    Remark(
        "PORTAL",
        TASK,
        "D1",
        CARMEN,
        6,
        (10, 5),
        "Gracias, @Marcos Iturbe. ¿Podemos avanzar con el simulador mientras tanto?",
    ),
    Remark(
        "PORTAL",
        TASK,
        "D1",
        MARCOS,
        5,
        (15, 40),
        "Con el simulador cubro las consultas. Las modificaciones de póliza necesitan el "
        "entorno real.",
    ),
    Remark(
        "PORTAL",
        REGISTER,
        "D-1",
        HUGO,
        4,
        (10, 15),
        "Técnicamente nos sirven las dos pasarelas. La diferencia está en la comisión y en el "
        "plazo de alta: diez días frente a tres semanas.",
    ),
    Remark(
        "ALMACEN",
        REGISTER,
        "C-3",
        JULIA,
        4,
        (13, 30),
        "La segunda línea añade obra en la zona de expedición. Antes de aceptarla hay que saber "
        "cuánto cuesta y cuántos días mueve la puesta en servicio.",
    ),
    Remark(
        "ERP",
        REGISTER,
        "D-4",
        MATEO,
        3,
        (9, 10),
        "Las cuatro sociedades no pueden arrancar a la vez en pleno cierre. Propongo empezar por "
        "las dos pequeñas.",
    ),
    Remark(
        "NUBE",
        RISK,
        "R-1",
        BERTA,
        3,
        (11, 45),
        "Hemos apagado los entornos de prueba de la oleada 2. Debería notarse en la próxima "
        "factura.",
    ),
    Remark("NUBE", RISK, "R-1", DIEGO, 3, (12, 20), "Bien. Miramos la cifra el lunes."),
    Remark(
        "ERP",
        REGISTER,
        "D-4",
        ELENA,
        2,
        (8, 35),
        "De acuerdo con Mateo. Para las otras dos necesito terminar antes el cierre en paralelo.",
    ),
    Remark(
        "PORTAL",
        REGISTER,
        "D-1",
        LUCIA,
        2,
        (11, 30),
        "El cliente prefiere la de alta rápida si la comisión no pasa del 0,9 %. "
        "@Carmen Luján, falta tu visto bueno.",
    ),
    Remark(
        "PORTAL",
        TASK,
        "C4",
        IRENE,
        1,
        (9, 25),
        "Queda la descarga de recibos y el historial. El resto del área personal está en pruebas.",
    ),
    Remark(
        "ERP",
        REGISTER,
        "D-4",
        VICTOR,
        1,
        (10, 50),
        "@Carmen Luján, sin este calendario no puedo pedir al banco los certificados de cada "
        "sociedad.",
    ),
    Remark(
        "PORTAL",
        TASK,
        "D1",
        MARCOS,
        1,
        (16, 30),
        "Sigue sin respuesta. @Carmen Luján, ¿puedes llevarlo a la dirección del proveedor? Si no "
        "abren esta semana, la versión candidata se mueve.",
    ),
)
AUTHORS = tuple(dict.fromkeys(r.author for r in REMARKS))


async def add_talk(
    db: AsyncSession,
    projects: Mapping[str, Project],
    people: Mapping[str, AppUser],
    today: dt.date,
) -> None:
    """Publica las conversaciones y da por leídos los avisos de hace días."""
    for remark in REMARKS:
        place = await item_place(db, projects[remark.project], remark.target, remark.key)
        if place is not None:
            day = today - dt.timedelta(days=remark.ago)
            at = dt.datetime.combine(day, dt.time(*remark.time), tzinfo=dt.UTC)
            await post_comment(db, people[remark.author], place, remark.text, at)
            await db.flush()
    limit = dt.datetime.combine(today, dt.time(), tzinfo=dt.UTC) - dt.timedelta(days=_READ_AFTER)
    await db.execute(
        update(Notification)
        .where(
            Notification.user_id.in_([p.id for p in people.values()]),
            Notification.created_at < limit,
        )
        .values(read_at=Notification.created_at)
        .execution_options(synchronize_session=False)
    )
