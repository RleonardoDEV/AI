from __future__ import annotations

import io
import os

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey

from criptolab.crypto import container, keys, signatures
from criptolab.crypto.keys import KeyPurpose
from criptolab.crypto.signatures import DetachedSignature
from criptolab.errors import FormatError, KeyFileError, SignatureError

# ─── Claves ─────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("purpose", list(KeyPurpose))
def test_keypair_roundtrip_with_passphrase(tmp_path, purpose):
    key = keys.generate(purpose)
    private_path, public_path = keys.save_keypair(key, tmp_path / "alicia", "frase de paso")
    assert private_path.name == "alicia.key" and public_path.name == "alicia.pub"
    assert private_path.read_bytes().startswith(b"-----BEGIN CRIPTOLAB ENCRYPTED PRIVATE KEY")
    assert keys.is_encrypted(private_path)
    if os.name == "posix":
        assert private_path.stat().st_mode & 0o777 == 0o600
    loaded = keys.load_private_key(private_path, "frase de paso")
    assert keys.fingerprint(loaded.public_key()) == keys.fingerprint(key.public_key())
    assert keys.fingerprint(keys.load_public_key(public_path)) == keys.fingerprint(key.public_key())


def test_wrong_or_missing_passphrase(tmp_path):
    private_path, _ = keys.save_keypair(keys.generate(KeyPurpose.SIGNING), tmp_path / "k", "buena")
    with pytest.raises(KeyFileError, match="incorrecta"):
        keys.load_private_key(private_path, "mala")
    with pytest.raises(KeyFileError, match="protegida"):
        keys.load_private_key(private_path, None)


def test_unprotected_key(tmp_path):
    private_path, _ = keys.save_keypair(keys.generate(KeyPurpose.ENCRYPTION), tmp_path / "k", None)
    assert b"BEGIN PRIVATE KEY" in private_path.read_bytes()
    keys.load_private_key(private_path, None)
    with pytest.raises(KeyFileError, match="no está cifrada"):
        keys.load_private_key(private_path, "sobra")


def test_never_overwrites_keys(tmp_path):
    keys.save_keypair(keys.generate(KeyPurpose.SIGNING), tmp_path / "k", None)
    with pytest.raises(KeyFileError, match="ya existe"):
        keys.save_keypair(keys.generate(KeyPurpose.SIGNING), tmp_path / "k", None)


def test_purpose_checks(tmp_path):
    enc_priv, enc_pub = keys.save_keypair(
        keys.generate(KeyPurpose.ENCRYPTION), tmp_path / "c", None
    )
    sig_priv, sig_pub = keys.save_keypair(keys.generate(KeyPurpose.SIGNING), tmp_path / "f", None)
    keys.load_encryption_private_key(enc_priv, None)
    keys.load_signing_public_key(sig_pub)
    with pytest.raises(KeyFileError):
        keys.load_signing_private_key(enc_priv, None)
    with pytest.raises(KeyFileError):
        keys.load_encryption_public_key(sig_pub)
    with pytest.raises(KeyFileError):
        keys.load_public_key(enc_priv)  # una privada no es una pública


def test_fingerprint_format_and_uniqueness():
    a = keys.fingerprint(X25519PrivateKey.generate().public_key())
    b = keys.fingerprint(X25519PrivateKey.generate().public_key())
    assert a.startswith("SHA256:") and len(a) == len("SHA256:") + 43
    assert a != b


# ─── Firmas ─────────────────────────────────────────────────────────────────


def test_sign_and_verify_large_stream():
    key = Ed25519PrivateKey.generate()
    data = os.urandom(3 * 1024 * 1024 + 7)
    sig = signatures.sign_stream(key, io.BytesIO(data))
    signatures.verify_stream(key.public_key(), io.BytesIO(data), sig)


def test_modified_data_fails():
    key = Ed25519PrivateKey.generate()
    sig = signatures.sign_stream(key, io.BytesIO(b"pagar 100 euros a Bob"))
    with pytest.raises(SignatureError, match="NO VÁLIDA"):
        signatures.verify_stream(key.public_key(), io.BytesIO(b"pagar 900 euros a Bob"), sig)


def test_other_key_fails_with_clear_message():
    alice, mallory = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    sig = signatures.sign_stream(alice, io.BytesIO(b"datos"))
    with pytest.raises(SignatureError, match="otra clave"):
        signatures.verify_stream(mallory.public_key(), io.BytesIO(b"datos"), sig)
    # Aunque se falsifique la huella, la verificación criptográfica sigue fallando.
    forged = DetachedSignature(sig.signature, keys.fingerprint(mallory.public_key()))
    with pytest.raises(SignatureError):
        signatures.verify_stream(mallory.public_key(), io.BytesIO(b"datos"), forged)


def test_signature_text_roundtrip_and_tampering():
    key = Ed25519PrivateKey.generate()
    sig = signatures.sign_stream(key, io.BytesIO(b"datos"))
    text = sig.to_text()
    assert text.startswith("criptolab-firma v1\n")
    assert DetachedSignature.from_text(text) == sig
    raw = bytearray(sig.signature)
    raw[0] ^= 1
    with pytest.raises(SignatureError):
        signatures.verify_stream(
            key.public_key(),
            io.BytesIO(b"datos"),
            DetachedSignature(bytes(raw), sig.key_fingerprint),
        )


@pytest.mark.parametrize(
    "text",
    [
        "",
        "otra cosa\n",
        "criptolab-firma v1\nalgoritmo: RSA\nclave: x\nfirma: AAAA\n",
        "criptolab-firma v1\nalgoritmo: Ed25519+SHA-512\nclave: x\nfirma: no-es-base64!\n",
        "criptolab-firma v1\nalgoritmo: Ed25519+SHA-512\nclave: x\nfirma: AAAA\n",
    ],
)
def test_malformed_signature_files(text):
    with pytest.raises(FormatError):
        DetachedSignature.from_text(text)


def test_context_prevents_raw_signature_reuse():
    """Una firma Ed25519 'cruda' del mismo resumen no vale: falta la etiqueta de contexto."""
    key = Ed25519PrivateKey.generate()
    digest = signatures.file_digest(io.BytesIO(b"datos"))
    raw = DetachedSignature(key.sign(digest), keys.fingerprint(key.public_key()))
    with pytest.raises(SignatureError):
        signatures.verify_digest(key.public_key(), digest, raw)


def test_private_key_is_protected_with_a_memory_hard_kdf(tmp_path):
    """PKCS#8 cifrado con `cryptography` usa PBKDF2 de 2.048 iteraciones: no lo queremos."""
    private_path, _ = keys.save_keypair(keys.generate(KeyPurpose.SIGNING), tmp_path / "k", "frase")
    sealed = keys._dearmor(keys.ENCRYPTED_LABEL, private_path.read_bytes())
    assert sealed is not None
    header = container.inspect(io.BytesIO(sealed))
    assert header.mode is container.Mode.PASSWORD
    assert "Argon2id" in "\n".join(header.describe()) or "scrypt" in "\n".join(header.describe())


def test_tampered_encrypted_key_is_rejected(tmp_path):
    private_path, _ = keys.save_keypair(keys.generate(KeyPurpose.SIGNING), tmp_path / "k", "frase")
    lines = private_path.read_text().splitlines()
    middle = list(lines[3])
    middle[10] = "A" if middle[10] != "A" else "B"
    lines[3] = "".join(middle)
    private_path.write_text("\n".join(lines) + "\n")
    with pytest.raises(KeyFileError):
        keys.load_private_key(private_path, "frase")


def test_standard_encrypted_pkcs8_from_other_tools_still_loads(tmp_path):
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.BestAvailableEncryption(b"frase"),
    )
    path = tmp_path / "openssl.key"
    path.write_bytes(pem)
    assert keys.is_encrypted(path)
    loaded = keys.load_private_key(path, "frase")
    assert keys.fingerprint(loaded.public_key()) == keys.fingerprint(key.public_key())
