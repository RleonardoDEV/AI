from __future__ import annotations

import datetime as dt
import os

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from criptolab import integrity
from criptolab.errors import FormatError, SignatureError

NOW = dt.datetime(2026, 12, 1, 12, 0, tzinfo=dt.UTC)


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "web"
    (root / "css").mkdir(parents=True)
    (root / "index.html").write_text("<h1>Hola</h1>\n")
    (root / "css" / "estilo.css").write_text("body { color: black; }\n")
    (root / "app.py").write_text("print('ok')\n")
    return root


def test_clean_tree_has_no_changes(tree):
    manifest, skipped = integrity.build_manifest(tree, now=NOW)
    assert skipped == []
    assert set(manifest.entries) == {"index.html", "css/estilo.css", "app.py"}
    report = integrity.compare(tree, manifest)
    assert report.clean and report.checked == 3


def test_detects_every_kind_of_change(tree):
    manifest, _ = integrity.build_manifest(tree, now=NOW)
    (tree / "index.html").write_text("<h1>HACKEADO</h1>\n")
    (tree / "css" / "estilo.css").unlink()
    (tree / "puerta_trasera.php").write_text("<?php system($_GET['c']); ?>\n")
    if os.name == "posix":
        (tree / "app.py").chmod(0o777)
    report = integrity.compare(tree, manifest)
    kinds = {c.path: c.kind for c in report.changes}
    assert kinds["index.html"] == "modificado"
    assert kinds["css/estilo.css"] == "eliminado"
    assert kinds["puerta_trasera.php"] == "añadido"
    if os.name == "posix":
        assert kinds["app.py"] == "permisos"
    assert not report.clean


@pytest.mark.skipif(os.name != "posix", reason="enlaces simbólicos POSIX")
def test_symlinks_are_recorded_not_followed(tree, tmp_path):
    outside = tmp_path / "fuera.txt"
    outside.write_text("secreto externo")
    (tree / "enlace").symlink_to(outside)
    (tree / "dir_enlace").symlink_to(tmp_path)
    manifest, _ = integrity.build_manifest(tree, now=NOW)
    assert manifest.entries["enlace"].kind == "enlace"
    assert manifest.entries["dir_enlace"].kind == "enlace"
    assert not any(p.startswith("dir_enlace/") for p in manifest.entries)
    (tree / "enlace").unlink()
    (tree / "enlace").symlink_to(tree / "app.py")  # redirigido
    changes = {c.path: c.kind for c in integrity.compare(tree, manifest).changes}
    assert changes == {"enlace": "modificado"}


def test_exclusions(tree):
    (tree / "cache").mkdir()
    (tree / "cache" / "x.tmp").write_text("x")
    (tree / "debug.log").write_text("x")
    manifest, _ = integrity.build_manifest(tree, exclude=["cache", "*.log"], now=NOW)
    assert "debug.log" not in manifest.entries and "cache/x.tmp" not in manifest.entries
    (tree / "debug.log").write_text("cambia siempre")
    assert integrity.compare(tree, manifest, exclude=["cache", "*.log"]).clean


def test_signed_manifest_roundtrip_and_tampering(tree):
    key = Ed25519PrivateKey.generate()
    manifest, _ = integrity.build_manifest(tree, signing_key=key, now=NOW)
    loaded = integrity.Manifest.from_json(manifest.to_json())
    integrity.verify_signature(loaded, key.public_key())

    # El intruso modifica un archivo Y actualiza su hash en el manifiesto...
    (tree / "index.html").write_text("<h1>HACKEADO</h1>\n")
    forged, _ = integrity.build_manifest(tree, now=NOW)
    loaded.entries["index.html"] = forged.entries["index.html"]
    tampered = integrity.Manifest.from_json(loaded.to_json())
    # ...pero sin la clave privada no puede rehacer la firma.
    with pytest.raises(SignatureError, match="NO VÁLIDA"):
        integrity.verify_signature(tampered, key.public_key())
    with pytest.raises(SignatureError, match="otra clave"):
        integrity.verify_signature(tampered, Ed25519PrivateKey.generate().public_key())


def test_unsigned_manifest_signature_check(tree):
    manifest, _ = integrity.build_manifest(tree, now=NOW)
    with pytest.raises(SignatureError, match="no está firmado"):
        integrity.verify_signature(manifest, Ed25519PrivateKey.generate().public_key())


def test_manifest_is_deterministic(tree):
    a, _ = integrity.build_manifest(tree, now=NOW)
    b, _ = integrity.build_manifest(tree, now=NOW)
    assert a.to_json() == b.to_json()
    assert a.signed_payload() == b.signed_payload()


@pytest.mark.parametrize(
    "text",
    [
        "no es json",
        '{"formato": "otro"}',
        '{"formato": "criptolab-integridad", "version": 1, "algoritmo": "SHA-256", "entradas": '
        '{"../../etc/passwd": {"tipo": "archivo", "sha256": "'
        + "0" * 64
        + '", "tamano": 1, "modo": "0644"}}}',
        '{"formato": "criptolab-integridad", "version": 1, "algoritmo": "SHA-256", "entradas": '
        '{"a": {"tipo": "archivo", "sha256": "zz", "tamano": 1, "modo": "0644"}}}',
    ],
)
def test_malformed_manifests(text):
    with pytest.raises(FormatError):
        integrity.Manifest.from_json(text)


def test_manifest_records_signed_exclusions(tree):
    (tree / "debug.log").write_text("ruido\n")
    key = Ed25519PrivateKey.generate()
    manifest, _ = integrity.build_manifest(tree, exclude=["*.log"], signing_key=key, now=NOW)
    loaded = integrity.Manifest.from_json(manifest.to_json())
    assert loaded.exclude == ("*.log",)
    (tree / "otro.log").write_text("más ruido\n")
    assert integrity.compare(tree, loaded).clean  # usa las exclusiones del manifiesto
    integrity.verify_signature(loaded, key.public_key())
    # Añadir una exclusión para esconder un archivo rompe la firma.
    tampered = integrity.Manifest.from_json(
        manifest.to_json().replace('"*.log"', '"*.log",\n    "*.py"')
    )
    assert tampered.exclude == ("*.log", "*.py")
    with pytest.raises(SignatureError):
        integrity.verify_signature(tampered, key.public_key())


def test_anchored_pattern_excludes_only_that_path(tree):
    (tree / "css" / "manifiesto[1].json").write_text("{}\n")
    (tree / "manifiesto[1].json").write_text("{}\n")
    pattern = integrity.anchored_pattern("manifiesto[1].json")
    manifest, _ = integrity.build_manifest(tree, exclude=[pattern], now=NOW)
    assert "manifiesto[1].json" not in manifest.entries
    assert "css/manifiesto[1].json" in manifest.entries
