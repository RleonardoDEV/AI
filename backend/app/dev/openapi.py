"""Escribe el contrato de la API, del que salen los tipos del cliente web.

    python -m app.dev.openapi > ../frontend/openapi.json

No abre la base de datos ni lee el entorno: el contrato depende solo del código.
"""

from __future__ import annotations

import json
import sys

from app.config import Settings
from app.context import AppContext
from app.db import Database
from app.main import create_app


def main() -> None:
    settings = Settings(_env_file=None)
    context = AppContext(settings=settings, db=Database("sqlite+aiosqlite:///:memory:"))
    spec = create_app(context).openapi()
    json.dump(spec, sys.stdout, ensure_ascii=False, indent=1, sort_keys=True)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()
