"""Monitor de integridad de archivos (FIM), al estilo de Tripwire o AIDE.

1. `build_manifest` recorre un directorio y guarda el SHA-256, el tamaño, el
   tipo y los permisos de cada archivo en un manifiesto JSON.
2. `compare` vuelve a recorrerlo y lista lo añadido, eliminado, modificado o
   con permisos cambiados: así se detecta, por ejemplo, un binario troyanizado
   o una web desfigurada.

El punto débil de cualquier FIM es el propio manifiesto: un intruso que pueda
modificar los archivos también puede regenerar el manifiesto. Por eso se
firma con Ed25519. La clave PRIVADA se guarda fuera del servidor vigilado;
en el servidor basta la PÚBLICA para verificar, y con ella no se puede firmar.
"""

from __future__ import annotations

import base64
import binascii
import datetime as dt
import fnmatch
import glob
import hashlib
import json
import os
import stat
from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from typing import Any, Literal

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey

from criptolab.crypto.keys import fingerprint
from criptolab.errors import FormatError, SignatureError

FORMAT_NAME = "criptolab-integridad"
VERSION = 1
SIGNATURE_CONTEXT = b"criptolab/v1/manifiesto\x00"
_READ_SIZE = 1024 * 1024

Kind = Literal["archivo", "enlace"]
ChangeKind = Literal["añadido", "eliminado", "modificado", "tipo", "permisos"]


@dataclass(frozen=True, slots=True)
class Entry:
    kind: Kind
    sha256: str
    size: int
    mode: int

    def to_json(self) -> dict[str, Any]:
        return {
            "tipo": self.kind,
            "sha256": self.sha256,
            "tamano": self.size,
            "modo": f"{self.mode:04o}",
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Entry:
        try:
            kind = data["tipo"]
            if kind not in ("archivo", "enlace"):
                raise FormatError(f"tipo de entrada desconocido: {kind!r}")
            digest = str(data["sha256"])
            if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest):
                raise FormatError("SHA-256 mal formado en el manifiesto")
            return cls(
                kind=kind, sha256=digest, size=int(data["tamano"]), mode=int(data["modo"], 8)
            )
        except (KeyError, TypeError, ValueError):
            raise FormatError("entrada de manifiesto incompleta o mal formada") from None


@dataclass(slots=True)
class Manifest:
    created: str
    root: str
    entries: dict[str, Entry]
    # Patrones excluidos al crearlo. Van dentro de la parte firmada: un intruso
    # no puede añadir "*.php" para que su puerta trasera pase desapercibida.
    exclude: tuple[str, ...] = ()
    signature: bytes | None = None
    key_fingerprint: str | None = None

    def _body(self) -> dict[str, Any]:
        return {
            "formato": FORMAT_NAME,
            "version": VERSION,
            "algoritmo": "SHA-256",
            "creado": self.created,
            "raiz": self.root,
            "excluir": sorted(set(self.exclude)),
            "entradas": {path: entry.to_json() for path, entry in sorted(self.entries.items())},
        }

    def signed_payload(self) -> bytes:
        """JSON canónico (claves ordenadas, sin espacios): la misma entrada da los mismos bytes."""
        canonical = json.dumps(
            self._body(), sort_keys=True, separators=(",", ":"), ensure_ascii=False
        )
        return SIGNATURE_CONTEXT + canonical.encode("utf-8")

    def sign(self, key: Ed25519PrivateKey) -> None:
        self.signature = key.sign(self.signed_payload())
        self.key_fingerprint = fingerprint(key.public_key())

    def to_json(self) -> str:
        data = self._body()
        if self.signature is not None:
            data["firma"] = {
                "algoritmo": "Ed25519",
                "clave": self.key_fingerprint,
                "valor": base64.b64encode(self.signature).decode("ascii"),
            }
        return json.dumps(data, indent=2, ensure_ascii=False) + "\n"

    @classmethod
    def from_json(cls, text: str) -> Manifest:
        try:
            data = json.loads(text)
        except json.JSONDecodeError:
            raise FormatError("el manifiesto no es JSON válido") from None
        if not isinstance(data, dict) or data.get("formato") != FORMAT_NAME:
            raise FormatError("no es un manifiesto de integridad de CriptoLab")
        if data.get("version") != VERSION or data.get("algoritmo") != "SHA-256":
            raise FormatError("versión o algoritmo de manifiesto no soportados")
        raw_entries = data.get("entradas")
        if not isinstance(raw_entries, dict):
            raise FormatError("el manifiesto no tiene entradas")
        entries = {}
        for path, raw in raw_entries.items():
            _validate_relative_path(path)
            entries[path] = Entry.from_json(raw)
        exclude = data.get("excluir", [])
        if not isinstance(exclude, list) or not all(isinstance(p, str) for p in exclude):
            raise FormatError("la lista de exclusiones del manifiesto está mal formada")
        manifest = cls(
            created=str(data.get("creado")),
            root=str(data.get("raiz")),
            entries=entries,
            exclude=tuple(exclude),
        )
        signature = data.get("firma")
        if signature is not None:
            try:
                manifest.signature = base64.b64decode(signature["valor"], validate=True)
                manifest.key_fingerprint = str(signature["clave"])
            except (KeyError, TypeError, binascii.Error):
                raise FormatError("bloque de firma del manifiesto mal formado") from None
        return manifest


def _validate_relative_path(path: str) -> None:
    pure = PurePosixPath(path)
    if not path or pure.is_absolute() or ".." in pure.parts or "\\" in path or "\x00" in path:
        raise FormatError(f"ruta no válida en el manifiesto: {path!r}")


def verify_signature(manifest: Manifest, public_key: Ed25519PublicKey) -> None:
    if manifest.signature is None:
        raise SignatureError("el manifiesto no está firmado")
    if manifest.key_fingerprint != fingerprint(public_key):
        raise SignatureError("el manifiesto se firmó con otra clave")
    try:
        public_key.verify(manifest.signature, manifest.signed_payload())
    except InvalidSignature:
        raise SignatureError("FIRMA NO VÁLIDA: el manifiesto ha sido manipulado") from None


# ─── Recorrido del directorio ───────────────────────────────────────────────


def _is_excluded(relative: str, patterns: Sequence[str]) -> bool:
    """Patrones al estilo .gitignore.

    `*.log` excluye ese nombre en cualquier carpeta; `/manifiesto.json`, con la
    barra inicial, solo la ruta exacta desde la raíz del directorio vigilado.
    """
    name = relative.rsplit("/", 1)[-1]
    for pattern in patterns:
        if pattern.startswith("/"):
            if fnmatch.fnmatchcase(relative, pattern[1:]):
                return True
        elif fnmatch.fnmatch(relative, pattern) or fnmatch.fnmatch(name, pattern):
            return True
    return False


def anchored_pattern(relative: str) -> str:
    """Patrón que excluye exactamente esta ruta relativa (escapando `*`, `?` y `[`)."""
    return "/" + glob.escape(relative)


def _hash_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(_READ_SIZE):
            digest.update(block)
    return digest.hexdigest()


@dataclass(slots=True)
class Snapshot:
    entries: dict[str, Entry] = field(default_factory=dict)
    skipped: list[str] = field(default_factory=list)


def snapshot(root: Path, exclude: Sequence[str] = ()) -> Snapshot:
    """Recorre `root` sin seguir enlaces simbólicos (se registran como enlaces)."""
    if not root.is_dir():
        raise FileNotFoundError(f"{root} no es un directorio")
    result = Snapshot()
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        base = Path(dirpath)
        kept = []
        for name in sorted(dirnames):
            relative = (base / name).relative_to(root).as_posix()
            if _is_excluded(relative, exclude):
                continue
            if (base / name).is_symlink():
                filenames.append(name)  # un enlace a directorio se trata como enlace
            else:
                kept.append(name)
        dirnames[:] = kept
        for name in sorted(filenames):
            path = base / name
            relative = path.relative_to(root).as_posix()
            if _is_excluded(relative, exclude):
                continue
            try:
                info = path.lstat()
                if stat.S_ISLNK(info.st_mode):
                    target = str(path.readlink())
                    result.entries[relative] = Entry(
                        "enlace", hashlib.sha256(target.encode()).hexdigest(), len(target), 0
                    )
                elif stat.S_ISREG(info.st_mode):
                    result.entries[relative] = Entry(
                        "archivo", _hash_file(path), info.st_size, stat.S_IMODE(info.st_mode)
                    )
                else:
                    result.skipped.append(f"{relative} (archivo especial)")
            except OSError as exc:
                result.skipped.append(f"{relative} ({exc.strerror})")
    return result


def build_manifest(
    root: Path,
    *,
    exclude: Sequence[str] = (),
    signing_key: Ed25519PrivateKey | None = None,
    now: dt.datetime | None = None,
) -> tuple[Manifest, list[str]]:
    taken = snapshot(root, exclude)
    created = (now or dt.datetime.now(dt.UTC)).strftime("%Y-%m-%dT%H:%M:%SZ")
    manifest = Manifest(
        created=created,
        root=root.resolve().name,
        entries=taken.entries,
        exclude=tuple(sorted(set(exclude))),
    )
    if signing_key is not None:
        manifest.sign(signing_key)
    return manifest, taken.skipped


# ─── Comparación ────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class Change:
    path: str
    kind: ChangeKind
    detail: str = ""


@dataclass(frozen=True, slots=True)
class IntegrityReport:
    changes: tuple[Change, ...]
    checked: int
    skipped: tuple[str, ...]

    @property
    def clean(self) -> bool:
        return not self.changes

    def count(self, kind: ChangeKind) -> int:
        return sum(1 for c in self.changes if c.kind == kind)


def compare(root: Path, manifest: Manifest, *, exclude: Sequence[str] = ()) -> IntegrityReport:
    """Compara con el manifiesto. Se aplican sus exclusiones más las de `exclude`."""
    exclude = (*manifest.exclude, *exclude)
    current = snapshot(root, exclude)
    expected = {p: e for p, e in manifest.entries.items() if not _is_excluded(p, exclude)}
    changes: list[Change] = []
    for path in sorted(expected.keys() | current.entries.keys()):
        before, after = expected.get(path), current.entries.get(path)
        if after is None:
            changes.append(Change(path, "eliminado"))
        elif before is None:
            changes.append(Change(path, "añadido", f"{after.size} bytes"))
        elif before.kind != after.kind:
            changes.append(Change(path, "tipo", f"{before.kind} → {after.kind}"))
        elif before.sha256 != after.sha256:
            changes.append(Change(path, "modificado", f"{before.size} → {after.size} bytes"))
        elif before.mode != after.mode:
            changes.append(Change(path, "permisos", f"{before.mode:04o} → {after.mode:04o}"))
    return IntegrityReport(
        changes=tuple(changes), checked=len(current.entries), skipped=tuple(current.skipped)
    )
