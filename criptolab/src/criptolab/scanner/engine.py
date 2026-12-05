"""Motor del escáner: recorre archivos, aplica reglas y deduplica hallazgos.

Principio clave: el escáner NUNCA imprime un secreto completo. Sus informes
acaban en logs de CI, que suelen ser mucho más públicos que el repositorio.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from criptolab.errors import FormatError
from criptolab.scanner.rules import (
    RULES,
    Rule,
    Severity,
    entropy_threshold,
    looks_like_code,
    looks_like_placeholder,
    shannon_entropy,
)

IGNORE_MARKER = "criptolab:ignorar"
DEFAULT_EXCLUDED_DIRS = (
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__",
    ".mypy_cache", ".ruff_cache", ".pytest_cache", ".tox", "dist", "build",
)  # fmt: skip
DEFAULT_MAX_BYTES = 2 * 1024 * 1024
_BINARY_SNIFF = 8192


@dataclass(frozen=True, slots=True)
class Finding:
    rule_id: str
    description: str
    severity: Severity
    path: str
    line: int
    column: int
    secret: str = field(repr=False)
    entropy: float

    @property
    def redacted(self) -> str:
        visible = self.secret[:4] if len(self.secret) >= 16 else self.secret[:2]
        return f"{visible}…[{len(self.secret)}]"

    @property
    def fingerprint(self) -> str:
        """Identificador estable para la línea base (no cambia si se mueve de línea)."""
        material = f"{self.rule_id}\x00{self.path}\x00{self.secret}".encode()
        return hashlib.sha256(material).hexdigest()[:16]


@dataclass(slots=True)
class ScanResult:
    findings: list[Finding] = field(default_factory=list)
    files_scanned: int = 0
    files_skipped: list[str] = field(default_factory=list)
    suppressed: int = 0


def _accept(rule: Rule, value: str) -> bool:
    if not rule.generic:
        return True
    if looks_like_placeholder(value) or looks_like_code(value):
        return False
    return shannon_entropy(value) >= entropy_threshold(value)


def scan_text(text: str, path: str = "<texto>", rules: Sequence[Rule] = RULES) -> list[Finding]:
    findings: list[Finding] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if IGNORE_MARKER in line:
            continue
        lowered = line.lower()
        seen: set[str] = set()
        for rule in rules:
            if rule.keywords and not any(k in lowered for k in rule.keywords):
                continue
            for match in rule.pattern.finditer(line):
                value = match.group(rule.group)
                if not value or value in seen or not _accept(rule, value):
                    continue
                # Las reglas específicas van antes: una genérica no repite lo ya encontrado.
                if rule.generic and any(value in s or s in value for s in seen):
                    continue
                seen.add(value)
                findings.append(
                    Finding(
                        rule_id=rule.id,
                        description=rule.description,
                        severity=rule.severity,
                        path=path,
                        line=number,
                        column=match.start(rule.group) + 1,
                        secret=value,
                        entropy=round(shannon_entropy(value), 2),
                    )
                )
    return findings


def _excluded(relative: str, patterns: Sequence[str]) -> bool:
    name = relative.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatch(relative, p) or fnmatch.fnmatch(name, p) for p in patterns)


def iter_files(root: Path, exclude: Sequence[str] = ()) -> Iterable[tuple[Path, str]]:
    if root.is_file():
        yield root, root.name
        return
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        base = Path(dirpath)
        dirnames[:] = sorted(
            d
            for d in dirnames
            if d not in DEFAULT_EXCLUDED_DIRS
            and not _excluded((base / d).relative_to(root).as_posix(), exclude)
        )
        for name in sorted(filenames):
            path = base / name
            relative = path.relative_to(root).as_posix()
            if not path.is_symlink() and not _excluded(relative, exclude):
                yield path, relative


def scan_path(
    root: Path,
    *,
    exclude: Sequence[str] = (),
    rules: Sequence[Rule] = RULES,
    max_bytes: int = DEFAULT_MAX_BYTES,
    baseline: Iterable[str] = (),
) -> ScanResult:
    known = set(baseline)
    result = ScanResult()
    for path, relative in iter_files(root, exclude):
        try:
            size = path.stat().st_size
            if size > max_bytes:
                result.files_skipped.append(f"{relative} (más de {max_bytes} bytes)")
                continue
            data = path.read_bytes()
        except OSError as exc:
            result.files_skipped.append(f"{relative} ({exc.strerror})")
            continue
        if b"\x00" in data[:_BINARY_SNIFF]:
            result.files_skipped.append(f"{relative} (binario)")
            continue
        result.files_scanned += 1
        for finding in scan_text(data.decode("utf-8", errors="replace"), relative, rules):
            if finding.fingerprint in known:
                result.suppressed += 1
            else:
                result.findings.append(finding)
    return result


def load_baseline(path: Path) -> set[str]:
    try:
        data = json.loads(path.read_text("utf-8"))
        return {str(item) for item in data["huellas"]}
    except (OSError, ValueError, KeyError, TypeError):
        raise FormatError(f"{path} no es una línea base válida") from None


def baseline_json(findings: Iterable[Finding]) -> str:
    """Línea base: solo huellas, nunca los secretos."""
    return json.dumps({"huellas": sorted({f.fingerprint for f in findings})}, indent=2) + "\n"
