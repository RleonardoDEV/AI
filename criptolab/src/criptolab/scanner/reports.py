"""Informes del escáner: texto para personas, JSON para scripts y SARIF para CI.

SARIF 2.1.0 es el formato estándar de OASIS que entienden GitHub Code
Scanning, Azure DevOps y la mayoría de herramientas de análisis estático.
"""

from __future__ import annotations

import json
from collections.abc import Sequence

from criptolab import __version__
from criptolab.scanner.engine import Finding, ScanResult
from criptolab.scanner.rules import RULES

_SARIF_LEVEL = {"alta": "error", "media": "warning"}


def to_text(result: ScanResult, *, reveal: bool = False) -> str:
    """Informe legible. Los secretos salen censurados salvo que se pida `reveal`."""
    lines = []
    for f in result.findings:
        shown = f.secret if reveal else f.redacted
        lines.append(
            f"{f.path}:{f.line}:{f.column}  [{f.severity.upper()}] {f.rule_id} — "
            f"{f.description}  →  {shown}"
        )
    summary = (
        f"{len(result.findings)} posible(s) secreto(s) en {result.files_scanned} archivo(s) "
        f"analizado(s)"
    )
    if result.suppressed:
        summary += f"; {result.suppressed} ignorado(s) por la línea base"
    if result.files_skipped:
        summary += f"; {len(result.files_skipped)} archivo(s) omitido(s)"
    lines.append(summary)
    return "\n".join(lines) + "\n"


def to_json(result: ScanResult) -> str:
    payload = {
        "hallazgos": [_finding_dict(f) for f in result.findings],
        "archivos_analizados": result.files_scanned,
        "archivos_omitidos": result.files_skipped,
        "ignorados_por_linea_base": result.suppressed,
    }
    return json.dumps(payload, indent=2, ensure_ascii=False) + "\n"


def _finding_dict(f: Finding) -> dict[str, object]:
    return {
        "regla": f.rule_id,
        "descripcion": f.description,
        "severidad": f.severity,
        "ruta": f.path,
        "linea": f.line,
        "columna": f.column,
        "secreto_censurado": f.redacted,
        "entropia": f.entropy,
        "huella": f.fingerprint,
    }


def to_sarif(result: ScanResult, findings: Sequence[Finding] | None = None) -> str:
    items = result.findings if findings is None else findings
    rules = [
        {
            "id": rule.id,
            "name": rule.id,
            "shortDescription": {"text": rule.description},
            "defaultConfiguration": {"level": _SARIF_LEVEL[rule.severity]},
        }
        for rule in RULES
    ]
    results = [
        {
            "ruleId": f.rule_id,
            "level": _SARIF_LEVEL[f.severity],
            "message": {"text": f"{f.description}: {f.redacted}"},
            "locations": [
                {
                    "physicalLocation": {
                        "artifactLocation": {"uri": f.path},
                        "region": {"startLine": f.line, "startColumn": f.column},
                    }
                }
            ],
            "partialFingerprints": {"criptolab/v1": f.fingerprint},
        }
        for f in items
    ]
    sarif = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "criptolab-secretos",
                        "version": __version__,
                        "rules": rules,
                    }
                },
                "results": results,
            }
        ],
    }
    return json.dumps(sarif, indent=2, ensure_ascii=False) + "\n"
