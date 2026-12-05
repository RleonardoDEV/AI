"""Reglas de detección de secretos.

Cada regla combina una expresión regular con, opcionalmente, un umbral de
entropía (los secretos reales son aleatorios; "changeme" no) y una lista de
palabras clave que se buscan antes de evaluar la regex, por rendimiento.

Las reglas con prefijos fijos (ghp_, AKIA, xoxb-...) casi no dan falsos
positivos. Las genéricas ("password = '...'") sí, por eso exigen entropía y
descartan valores de ejemplo.
"""

from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Literal

Severity = Literal["alta", "media"]


@dataclass(frozen=True, slots=True)
class Rule:
    id: str
    description: str
    pattern: re.Pattern[str]
    group: int = 0
    keywords: tuple[str, ...] = ()
    severity: Severity = "alta"
    generic: bool = False  # exige entropía mínima y descarta valores de ejemplo


def shannon_entropy(value: str) -> float:
    """Entropía de Shannon en bits por carácter: H = -Σ p·log2(p)."""
    if not value:
        return 0.0
    counts = Counter(value)
    total = len(value)
    return -sum(n / total * math.log2(n / total) for n in counts.values())


_PLACEHOLDER_MARKERS = (
    "example", "ejemplo", "changeme", "cambiame", "cambiar", "your", "tu_", "tu-",
    "xxx", "***", "...", "…", "<", ">", "${", "{{", "%(", "placeholder", "dummy",
    "fake", "falso", "redacted", "sample", "muestra", "todo", "none", "null",
)  # fmt: skip


# Valores "de relleno" habituales en documentación y ejemplos (coincidencia exacta).
_DUMMY_VALUES = frozenset(
    {
        "password", "passwd", "pass", "contraseña", "contrasena", "secret", "secreto",
        "admin", "root", "user", "usuario", "test", "prueba", "demo", "guest", "invitado",
        "postgres", "mysql", "redis", "default",
    }
)  # fmt: skip


def looks_like_placeholder(value: str) -> bool:
    lowered = value.lower()
    if lowered in _DUMMY_VALUES or len(set(lowered)) <= 2:
        return True
    # Referencias a variables o plantillas: $VAR, %VAR%, {var}, ${var}, {{var}}...
    if lowered.startswith(("$", "%")) or "{" in lowered or "}" in lowered:
        return True
    return any(marker in lowered for marker in _PLACEHOLDER_MARKERS)


def looks_like_code(value: str) -> bool:
    """El "valor" es en realidad código entre dos literales: `x.split("secret=")[1].split("&")`.

    La expresión regular ve `secret=` + comilla + `)[1].split(` + comilla. Un
    secreto literal no empieza por un cierre de paréntesis ni por un punto.
    """
    return value[:1] in {")", "]", "}", ",", ".", ";"}


def entropy_threshold(value: str) -> float:
    """Umbral adaptado a la longitud: una cadena de n caracteres no puede superar log2(n)."""
    return min(3.0, 0.8 * math.log2(max(len(value), 2)))


def _rule(
    rule_id: str,
    description: str,
    regex: str,
    *,
    group: int = 1,
    keywords: tuple[str, ...] = (),
    severity: Severity = "alta",
    generic: bool = False,
    flags: int = 0,
) -> Rule:
    return Rule(rule_id, description, re.compile(regex, flags), group, keywords, severity, generic)


RULES: tuple[Rule, ...] = (
    _rule(
        "clave-privada",
        "Clave privada en formato PEM/OpenSSH/PGP",
        r"(-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED |PGP )?PRIVATE KEY(?: BLOCK)?-----)",
        keywords=("private key",),
    ),
    _rule(
        "aws-access-key-id",
        "Identificador de clave de acceso de AWS",
        r"\b((?:A3T[A-Z0-9]|AKIA|ASIA|ABIA|ACCA)[A-Z2-7]{16})\b",
        keywords=("akia", "asia", "abia", "acca", "a3t"),
    ),
    _rule(
        "aws-secret-access-key",
        "Clave secreta de acceso de AWS",
        r"(?i)\baws_?secret_?(?:access_?)?key\b['\"]?\s*[:=]\s*['\"]?([A-Za-z0-9/+=]{40})(?![A-Za-z0-9/+=])",
        keywords=("aws",),
    ),
    _rule(
        "github-token",
        "Token de GitHub (personal, OAuth, app o refresco)",
        r"\b(gh[pousr]_[A-Za-z0-9]{36,255})\b",
        keywords=("ghp_", "gho_", "ghu_", "ghs_", "ghr_"),
    ),
    _rule(
        "github-token-granular",
        "Token de acceso granular de GitHub",
        r"\b(github_pat_[A-Za-z0-9_]{50,255})\b",
        keywords=("github_pat_",),
    ),
    _rule(
        "gitlab-token",
        "Token de acceso personal de GitLab",
        r"\b(glpat-[A-Za-z0-9_\-]{20,})",
        keywords=("glpat-",),
    ),
    _rule(
        "slack-token",
        "Token de Slack",
        r"\b(xox[abprs]-[A-Za-z0-9-]{10,72})",
        keywords=("xox",),
    ),
    _rule(
        "slack-webhook",
        "URL de webhook de Slack",
        r"(https://hooks\.slack\.com/services/T[A-Za-z0-9_]+/B[A-Za-z0-9_]+/[A-Za-z0-9_]+)",
        keywords=("hooks.slack.com",),
    ),
    _rule(
        "stripe-key",
        "Clave secreta o restringida de Stripe",
        r"\b((?:sk|rk)_(?:live|test)_[A-Za-z0-9]{20,99})\b",
        keywords=("sk_live", "sk_test", "rk_live", "rk_test"),
    ),
    _rule(
        "google-api-key",
        "Clave de API de Google",
        r"\b(AIza[0-9A-Za-z_\-]{35})(?![0-9A-Za-z_\-])",
        keywords=("aiza",),
    ),
    _rule(
        "anthropic-api-key",
        "Clave de API de Anthropic",
        r"\b(sk-ant-(?:api|admin)\d{2}-[A-Za-z0-9_\-]{20,})",
        keywords=("sk-ant-",),
    ),
    _rule(
        "openai-api-key",
        "Clave de API de OpenAI",
        r"\b(sk-(?:proj|svcacct|admin)-[A-Za-z0-9_\-]{20,}|sk-[A-Za-z0-9]{20}T3BlbkFJ[A-Za-z0-9]{20})",
        keywords=("sk-",),
    ),
    _rule(
        "sendgrid-api-key",
        "Clave de API de SendGrid",
        r"\b(SG\.[A-Za-z0-9_\-]{22}\.[A-Za-z0-9_\-]{43})(?![A-Za-z0-9_\-])",
        keywords=("sg.",),
    ),
    _rule(
        "npm-token",
        "Token de acceso de npm",
        r"\b(npm_[A-Za-z0-9]{36})\b",
        keywords=("npm_",),
    ),
    _rule(
        "pypi-token",
        "Token de subida de PyPI",
        r"\b(pypi-AgEIcHlwaS5vcmc[A-Za-z0-9_\-]{50,})",
        keywords=("pypi-",),
    ),
    _rule(
        "telegram-bot-token",
        "Token de bot de Telegram",
        r"\b(\d{8,10}:AA[A-Za-z0-9_\-]{33})(?![A-Za-z0-9_\-])",
        keywords=(":aa",),
    ),
    _rule(
        "azure-storage-key",
        "Clave de cuenta de almacenamiento de Azure",
        r"AccountKey=([A-Za-z0-9+/]{86}==)",
        keywords=("accountkey=",),
    ),
    _rule(
        "jwt",
        "JSON Web Token (puede contener credenciales de sesión)",
        r"\b(eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{16,})",
        keywords=("eyj",),
        severity="media",
    ),
    _rule(
        "url-con-credenciales",
        "Contraseña dentro de una URL de conexión",
        r"\b(?:postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss|amqps?|mssql|sqlserver|ftp|sftp|https?)"
        r"://[^\s:/@'\"]+:([^\s@/'\"]{3,})@[^\s/'\"]+",
        keywords=("://",),
        generic=True,
    ),
    _rule(
        "variable-de-entorno",
        "Secreto en una asignación estilo .env",
        r"^\s*(?:export\s+)?[A-Z0-9_]*(?:PASSWORD|PASSWD|SECRET|TOKEN|API_?KEY|ACCESS_?KEY|PRIVATE_?KEY)"
        r"[A-Z0-9_]*\s*=\s*([^\s#'\"]{8,})\s*(?:#.*)?$",
        keywords=("password", "passwd", "secret", "token", "key"),
        severity="media",
        generic=True,
    ),
    _rule(
        "asignacion-generica",
        "Posible secreto asignado en el código",
        r"(?i)\b(?:password|passwd|pwd|secret|token|api[_-]?key|apikey|access[_-]?key|client[_-]?secret"
        r"|auth[_-]?token|contraseña|contrasena|clave)\b['\"]?\s*(?::=|=>|[:=])\s*['\"]([^'\"\s]{8,})['\"]",
        keywords=("password", "passwd", "pwd", "secret", "token", "key", "contrase", "clave"),
        severity="media",
        generic=True,
    ),
)
