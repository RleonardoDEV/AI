"""Interfaz de línea de órdenes de CriptoLab.

Reglas de diseño (ver docs/DISENO.md):

* Las contraseñas, frases de paso y secretos TOTP NUNCA se pasan como
  argumentos: quedarían en el historial del shell y en la lista de procesos
  (`ps`), visible para otros usuarios. Se piden por terminal sin eco
  (getpass) o, en scripts, se leen de una variable de entorno indicada con
  `--contrasena-env VARIABLE` / `--secreto-env VARIABLE`.
* Códigos de salida, pensados para scripts y CI:
    0   todo correcto;
    1   la comprobación ha fallado: firma no válida, descifrado imposible,
        cambios de integridad, secretos encontrados, contraseña débil o filtrada;
    2   error de uso, de formato o de lectura/escritura;
    130 interrumpido por el usuario (Ctrl+C).
* Los resultados van a la salida estándar y los avisos a la de errores, para
  que `criptolab contrasena generar > archivo` guarde solo la contraseña.
"""

from __future__ import annotations

import argparse
import errno
import getpass
import os
import secrets
import sys
import time
import urllib.error
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, NoReturn

from criptolab import __version__, integrity, otp
from criptolab.attacks import registry
from criptolab.classical import analysis, ciphers
from criptolab.classical.languages import LANGUAGES, letters_only, normalize
from criptolab.classical.samples import QUIJOTE
from criptolab.crypto import container, keys, signatures
from criptolab.crypto.kdf import (
    Argon2idParams,
    KdfParams,
    ScryptParams,
    argon2_available,
    default_params,
)
from criptolab.errors import CriptoLabError, DecryptionError, FormatError, SignatureError
from criptolab.passwords import breaches, generator, hashing, strength
from criptolab.scanner import engine, reports

EXIT_OK = 0
EXIT_CHECK_FAILED = 1
EXIT_ERROR = 2
EXIT_INTERRUPTED = 130

# Punto único de lectura de secretos por terminal: los tests lo sustituyen.
_prompt: Callable[[str], str] = getpass.getpass

ETHICS_NOTE = (
    "Laboratorio educativo: cada ataque se ejecuta contra un sistema vulnerable SIMULADO "
    "dentro de este mismo proceso, sin red. Usar estas técnicas contra sistemas ajenos "
    "sin autorización es delito."
)


class UsageError(CriptoLabError):
    """El usuario ha combinado mal las opciones (código de salida 2)."""


# ─── Salida y lectura de secretos ───────────────────────────────────────────


def _out(text: str = "") -> None:
    print(text)


def _info(text: str) -> None:
    print(text, file=sys.stderr)


def _warn(text: str) -> None:
    print(f"aviso: {text}", file=sys.stderr)


def _ask_secret(env_var: str | None, prompt: str, *, confirm: bool = False) -> str:
    if env_var:
        value = os.environ.get(env_var)
        if not value:
            raise UsageError(f"la variable de entorno {env_var} no existe o está vacía")
        return value
    value = _prompt(prompt)
    if not value:
        raise UsageError("no se ha introducido nada")
    if confirm and _prompt("Repítela para confirmar: ") != value:
        raise UsageError("las dos entradas no coinciden")
    return value


def _key_passphrase(path: Path, env_var: str | None) -> str | None:
    """Pide la frase de paso solo si la clave privada está cifrada."""
    if keys.is_encrypted(path):
        return _ask_secret(env_var, f"Frase de paso de {path}: ")
    return None


def _read_text(path: Path) -> str:
    try:
        return path.read_text("utf-8")
    except UnicodeDecodeError:
        raise FormatError(f"{path} no es un archivo de texto UTF-8") from None


def _write_output(path: Path, text: str, *, overwrite: bool) -> None:
    with container.atomic_output(path, overwrite=overwrite) as handle:
        handle.write(text.encode("utf-8"))


def _kdf_params(name: str | None) -> KdfParams:
    if name == "scrypt":
        return ScryptParams()
    if name == "argon2id":
        if not argon2_available():
            raise UsageError("esta versión de OpenSSL no incluye Argon2id; usa --kdf scrypt")
        return Argon2idParams()
    return default_params()


def _warn_if_weak(password: str) -> None:
    report = strength.estimate(password)
    if report.score < 3:
        _warn(
            f"contraseña {report.label}: se adivinaría en unos 10^{report.log10_guesses:.0f} "
            "intentos. Genera una mejor con `criptolab contrasena frase`."
        )


def _relative_inside(path: Path, root: Path) -> str | None:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


# ─── claves ─────────────────────────────────────────────────────────────────


def cmd_keys_generate(args: argparse.Namespace) -> int:
    purpose = keys.KeyPurpose(args.tipo)
    if args.sin_contrasena:
        passphrase = None
        _warn("la clave privada se guardará SIN cifrar; protégela con permisos y copias cifradas")
    else:
        passphrase = _ask_secret(
            args.contrasena_env, "Frase de paso para proteger la clave privada: ", confirm=True
        )
    key = keys.generate(purpose)
    private_path, public_path = keys.save_keypair(key, args.base, passphrase)
    _out(f"Clave privada ({keys.algorithm_name(key)}): {private_path}  (permisos 0600)")
    _out(f"Clave pública: {public_path}")
    _out(f"Huella:        {keys.fingerprint(key.public_key())}")
    _info("Comparte solo la pública y confirma su huella por un canal independiente.")
    return EXIT_OK


def cmd_keys_fingerprint(args: argparse.Namespace) -> int:
    key = keys.load_public_key(args.clave)
    purpose = keys.purpose_of(key).value
    _out(f"{keys.fingerprint(key)}  ({keys.algorithm_name(key)}, clave de {purpose})")
    return EXIT_OK


# ─── cifrar / descifrar / inspeccionar ──────────────────────────────────────


def cmd_encrypt(args: argparse.Namespace) -> int:
    source: Path = args.archivo
    target: Path = args.salida or container.default_encrypted_name(source)
    if not source.is_file():  # antes de pedir la contraseña dos veces
        raise FormatError(f"{source} no existe o no es un archivo")
    if args.para:
        if args.contrasena_env or args.kdf:
            raise UsageError("con --para no se usa contraseña (ni --contrasena-env ni --kdf)")
        recipients = [keys.load_encryption_public_key(p) for p in args.para]
        container.encrypt_file(source, target, recipients=recipients, overwrite=args.forzar)
        protection = f"{len(recipients)} destinatario(s) X25519"
    else:
        password = _ask_secret(args.contrasena_env, "Contraseña: ", confirm=True)
        _warn_if_weak(password)
        params = _kdf_params(args.kdf)
        container.encrypt_file(
            source, target, password=password, kdf_params=params, overwrite=args.forzar
        )
        protection = f"contraseña + {params.describe()}"
    _out(f"Cifrado: {source} → {target}")
    _out(f"ChaCha20-Poly1305 (STREAM), clave protegida con {protection}")
    return EXIT_OK


def cmd_decrypt(args: argparse.Namespace) -> int:
    source: Path = args.archivo
    target: Path = args.salida or container.default_decrypted_name(source)
    with source.open("rb") as handle:
        header = container.inspect(handle)
    if header.mode is container.Mode.PASSWORD:
        if args.identidad:
            raise UsageError("este archivo se cifró con contraseña, no para una clave pública")
        password = _ask_secret(args.contrasena_env, "Contraseña: ")
        container.decrypt_file(source, target, password=password, overwrite=args.forzar)
    else:
        if not args.identidad:
            raise UsageError("este archivo se cifró para claves públicas: indica --identidad")
        identities = [
            keys.load_encryption_private_key(p, _key_passphrase(p, args.contrasena_env))
            for p in args.identidad
        ]
        container.decrypt_file(source, target, identities=identities, overwrite=args.forzar)
    _out(f"Descifrado y autenticado: {source} → {target}")
    return EXIT_OK


def cmd_inspect(args: argparse.Namespace) -> int:
    with args.archivo.open("rb") as handle:
        header = container.inspect(handle)
    for line in header.describe():
        _out(line)
    return EXIT_OK


# ─── firmar / verificar ─────────────────────────────────────────────────────


def cmd_sign(args: argparse.Namespace) -> int:
    source: Path = args.archivo
    target: Path = args.salida or source.with_name(source.name + signatures.SUFFIX)
    key = keys.load_signing_private_key(
        args.clave, _key_passphrase(args.clave, args.contrasena_env)
    )
    with source.open("rb") as handle:
        signature = signatures.sign_stream(key, handle)
    _write_output(target, signature.to_text(), overwrite=args.forzar)
    _out(f"Firma: {target}")
    _out(f"Huella de la clave: {signature.key_fingerprint}")
    return EXIT_OK


def cmd_verify(args: argparse.Namespace) -> int:
    source: Path = args.archivo
    signature_path: Path = args.firma or source.with_name(source.name + signatures.SUFFIX)
    public_key = keys.load_signing_public_key(args.clave)
    signature = signatures.DetachedSignature.from_text(_read_text(signature_path))
    with source.open("rb") as handle:
        signatures.verify_stream(public_key, handle, signature)  # SignatureError → código 1
    _out(f"FIRMA VÁLIDA: {source} lo firmó la clave {signature.key_fingerprint}")
    _info("Asegúrate de que esa huella es de quien dice ser (en persona, por teléfono...).")
    return EXIT_OK


# ─── contrasena ─────────────────────────────────────────────────────────────


def cmd_password_generate(args: argparse.Namespace) -> int:
    secret = None
    for _ in range(args.cantidad):
        secret = generator.generate_password(
            args.longitud, symbols=not args.sin_simbolos, exclude_ambiguous=args.sin_ambiguos
        )
        _out(secret.value)
    assert secret is not None
    _info(f"{secret.description}: ~{secret.entropy_bits:.0f} bits de entropía cada una")
    return EXIT_OK


def cmd_password_passphrase(args: argparse.Namespace) -> int:
    secret = None
    for _ in range(args.cantidad):
        secret = generator.generate_passphrase(
            args.palabras, separator=args.separador, capitalize=args.mayusculas
        )
        _out(secret.value)
    assert secret is not None
    _info(f"{secret.description}: ~{secret.entropy_bits:.0f} bits de entropía cada una")
    return EXIT_OK


def cmd_password_evaluate(args: argparse.Namespace) -> int:
    password = _ask_secret(args.contrasena_env, "Contraseña a evaluar (no se mostrará): ")
    report = strength.estimate(password, args.dato_personal)
    policy = strength.check_policy(password, multi_factor=args.mfa, user_inputs=args.dato_personal)
    _out(f"Fortaleza: {report.label} ({report.score}/4)")
    _out(f"Intentos estimados: 10^{report.log10_guesses:.1f} (≈{report.bits:.0f} bits)")
    _out("Cómo la atacaría un adversario:")
    for match in report.sequence:
        where = (
            f"carácter {match.i + 1}"
            if match.i == match.j
            else (f"caracteres {match.i + 1}–{match.j + 1}")
        )
        _out(f"  · {where}: {match.explanation}")
    if report.truncated:
        _out(f"  (solo se analizan los primeros {strength.MAX_ANALYZED_LENGTH} caracteres)")
    _out("Tiempo para adivinarla:")
    for crack_time in report.crack_times:
        _out(f"  · {crack_time.scenario}: {crack_time.display}")
    if report.warning:
        _out(f"Aviso: {report.warning}")
    for suggestion in report.suggestions:
        _out(f"Sugerencia: {suggestion}")
    factor = "con" if args.mfa else "sin"
    verdict = "cumple" if policy.ok else "NO cumple"
    _out(f"Política NIST SP 800-63B-4 ({factor} segundo factor): {verdict}")
    for problem in policy.problems:
        _out(f"  · {problem}")
    return EXIT_OK if policy.ok and report.score >= 3 else EXIT_CHECK_FAILED


def cmd_password_breached(args: argparse.Namespace) -> int:
    password = _ask_secret(args.contrasena_env, "Contraseña a comprobar (no se mostrará): ")
    prefix, _ = breaches.hash_prefix_suffix(password)
    _info(
        f"Solo se envía el prefijo {prefix} de su SHA-1 a api.pwnedpasswords.com "
        "(k-anonimato): el servicio no puede saber qué contraseña consultas."
    )
    try:
        count = breaches.pwned_count(password)
    except (urllib.error.URLError, TimeoutError) as exc:
        raise FormatError(f"no se pudo consultar el servicio: {exc}") from None
    if count:
        _out(f"FILTRADA: aparece {count:,} veces en filtraciones conocidas. No la uses.")
        return EXIT_CHECK_FAILED
    _out("No aparece en filtraciones conocidas (eso no la hace fuerte: evalúala también).")
    return EXIT_OK


def cmd_password_hash(args: argparse.Namespace) -> int:
    password = _ask_secret(args.contrasena_env, "Contraseña: ", confirm=True)
    _out(hashing.hash_password(password, _kdf_params(args.kdf)))
    return EXIT_OK


def cmd_password_verify_hash(args: argparse.Namespace) -> int:
    password = _ask_secret(args.contrasena_env, "Contraseña: ")
    if not hashing.verify_password(password, args.hash):
        _out("NO coincide")
        return EXIT_CHECK_FAILED
    _out("Coincide")
    if hashing.needs_rehash(args.hash):
        _out("Aviso: el hash usa parámetros anticuados; recalcúlalo ahora que tienes la contraseña")
    return EXIT_OK


# ─── otp ────────────────────────────────────────────────────────────────────


def _otp_options(args: argparse.Namespace) -> dict[str, Any]:
    return {"period": args.periodo, "digits": args.digitos, "algorithm": args.algoritmo}


def _otp_secret(args: argparse.Namespace) -> bytes:
    return otp.decode_secret(_ask_secret(args.secreto_env, "Secreto TOTP (Base32): "))


def cmd_otp_new(args: argparse.Namespace) -> int:
    secret = otp.generate_secret()
    uri = otp.provisioning_uri(secret, args.cuenta, args.emisor, **_otp_options(args))
    grouped = " ".join(secret[i : i + 4] for i in range(0, len(secret), 4))
    _out(f"Secreto (Base32): {grouped}")
    _out(f"URI para el QR:   {uri}")
    _warn("el secreto es una clave compartida: guárdalo cifrado y nunca lo escribas en logs")
    return EXIT_OK


def cmd_otp_code(args: argparse.Namespace) -> int:
    secret = _otp_secret(args)
    now = time.time()
    _out(otp.totp(secret, now, **_otp_options(args)))
    _info(f"válido durante {args.periodo - int(now) % args.periodo} s más")
    return EXIT_OK


def cmd_otp_verify(args: argparse.Namespace) -> int:
    secret = _otp_secret(args)
    step = otp.verify_totp(secret, args.codigo, window=args.ventana, **_otp_options(args))
    if step is None:
        _out("Código NO válido")
        return EXIT_CHECK_FAILED
    _out(f"Código válido (paso temporal {step})")
    _info(f"Para impedir que se reutilice, guarda {step} y rechaza códigos de pasos ≤ {step}.")
    return EXIT_OK


# ─── integridad ─────────────────────────────────────────────────────────────


def _manifest_path(args: argparse.Namespace) -> Path:
    if args.manifiesto:
        return Path(args.manifiesto)
    root = Path(args.directorio).resolve()
    return root.parent / f"{root.name or 'raiz'}.integridad.json"


def _integrity_exclusions(args: argparse.Namespace, manifest_path: Path) -> list[str]:
    exclude = list(args.excluir)
    inside = _relative_inside(manifest_path, args.directorio)
    if inside is not None:  # el manifiesto no puede vigilarse a sí mismo
        exclude.append(integrity.anchored_pattern(inside))
    return exclude


def cmd_integrity_create(args: argparse.Namespace) -> int:
    manifest_path = _manifest_path(args)
    exclude = _integrity_exclusions(args, manifest_path)
    signing_key = None
    if args.firmar:
        if _relative_inside(args.firmar, args.directorio) is not None:
            _warn("la clave privada está DENTRO del directorio vigilado; guárdala fuera")
        signing_key = keys.load_signing_private_key(
            args.firmar, _key_passphrase(args.firmar, args.contrasena_env)
        )
    manifest, skipped = integrity.build_manifest(
        args.directorio, exclude=exclude, signing_key=signing_key
    )
    _write_output(manifest_path, manifest.to_json(), overwrite=args.forzar)
    state = f"firmado por {manifest.key_fingerprint}" if signing_key else "SIN firmar"
    _out(f"Manifiesto: {manifest_path} ({len(manifest.entries)} archivos, {state})")
    for item in skipped:
        _warn(f"omitido: {item}")
    if signing_key is None:
        _warn("sin firma, un intruso que modifique archivos puede regenerar el manifiesto")
    return EXIT_OK


def cmd_integrity_verify(args: argparse.Namespace) -> int:
    manifest_path = _manifest_path(args)
    manifest = integrity.Manifest.from_json(_read_text(manifest_path))
    if args.clave:
        integrity.verify_signature(manifest, keys.load_signing_public_key(args.clave))
        _out(f"Firma del manifiesto válida ({manifest.key_fingerprint})")
    elif manifest.signature is not None:
        _warn("el manifiesto está firmado, pero no se ha comprobado la firma (usa --clave)")
    else:
        _warn("manifiesto sin firmar: un intruso podría haberlo regenerado")
    report = integrity.compare(
        args.directorio, manifest, exclude=_integrity_exclusions(args, manifest_path)
    )
    for change in report.changes:
        detail = f"  ({change.detail})" if change.detail else ""
        _out(f"{change.kind.upper():<11}{change.path}{detail}")
    for item in report.skipped:
        _warn(f"omitido: {item}")
    if report.clean:
        _out(f"Sin cambios: los {report.checked} archivos coinciden con el manifiesto")
        _out(f"(creado el {manifest.created})")
        return EXIT_OK
    _out(f"{len(report.changes)} cambio(s) desde {manifest.created}")
    return EXIT_CHECK_FAILED


# ─── escanear ───────────────────────────────────────────────────────────────


def cmd_scan(args: argparse.Namespace) -> int:
    root: Path = args.ruta
    if not root.exists():
        raise FormatError(f"{root} no existe")
    if args.revelar and args.formato != "texto":
        raise UsageError("--revelar solo se admite con --formato texto")
    baseline = engine.load_baseline(args.linea_base) if args.linea_base else set()
    result = engine.scan_path(
        root, exclude=args.excluir, max_bytes=args.max_bytes, baseline=baseline
    )
    if args.crear_linea_base:
        _write_output(
            args.crear_linea_base, engine.baseline_json(result.findings), overwrite=args.forzar
        )
        _out(f"Línea base con {len(result.findings)} huella(s): {args.crear_linea_base}")
        return EXIT_OK
    if args.revelar:
        _warn("--revelar muestra los secretos completos: no lo uses en CI ni compartas la salida")
    if args.formato == "json":
        rendered = reports.to_json(result)
    elif args.formato == "sarif":
        rendered = reports.to_sarif(result)
    else:
        rendered = reports.to_text(result, reveal=args.revelar)
    if args.salida:
        _write_output(args.salida, rendered, overwrite=args.forzar)
        _info(f"Informe guardado en {args.salida}")
    else:
        sys.stdout.write(rendered)
    return EXIT_CHECK_FAILED if result.findings else EXIT_OK


# ─── clasico ────────────────────────────────────────────────────────────────


def _input_text(args: argparse.Namespace) -> str:
    text: str = args.texto if args.texto is not None else sys.stdin.read()
    if not text.strip():
        raise UsageError("no hay texto (pásalo como argumento o por la entrada estándar)")
    return text


def _classic_transform(args: argparse.Namespace, *, decrypt: bool) -> str:
    alphabet = LANGUAGES[args.idioma].alphabet
    text = _input_text(args)
    if not decrypt:
        text = normalize(text, alphabet)  # sin tildes: no se filtran letras sin cifrar
    if args.algoritmo == "cesar":
        try:
            shift = int(args.clave)
        except ValueError:
            raise UsageError("la clave de César es un número (el desplazamiento)") from None
        return (ciphers.caesar_decrypt if decrypt else ciphers.caesar_encrypt)(
            text, shift, alphabet
        )
    if args.algoritmo == "vigenere":
        key = normalize(args.clave, alphabet)
        if decrypt:
            return ciphers.vigenere_decrypt(text, key, alphabet)
        return ciphers.vigenere_encrypt(text, key, alphabet)
    try:
        a, b = (int(part) for part in args.clave.split(","))
    except ValueError:
        raise UsageError("la clave afín tiene la forma a,b (por ejemplo 5,8)") from None
    if decrypt:
        return ciphers.affine_decrypt(text, a, b, alphabet)
    return ciphers.affine_encrypt(text, a, b, alphabet)


def cmd_classic_encrypt(args: argparse.Namespace) -> int:
    _out(_classic_transform(args, decrypt=False))
    return EXIT_OK


def cmd_classic_decrypt(args: argparse.Namespace) -> int:
    _out(_classic_transform(args, decrypt=True))
    return EXIT_OK


def _preview(text: str, limit: int = 100) -> str:
    flat = " ".join(text.split())
    return flat if len(flat) <= limit else flat[:limit] + "…"


def _show_vigenere(result: analysis.VigenereResult) -> None:
    best = sorted(result.ic_by_period.items(), key=lambda item: -item[1])[:5]
    _out("Índice de coincidencia medio por periodo (los más altos):")
    _out("  " + "  ".join(f"L={period}: {ic:.4f}" for period, ic in best))
    votes = sorted(result.kasiski_votes.items(), key=lambda item: -item[1])[:5]
    if votes:
        _out("Kasiski (periodos que dividen las distancias entre repeticiones):")
        _out("  " + "  ".join(f"L={period}: {count}" for period, count in votes))
    _out(f"Periodo elegido: {result.period}   Clave: {result.key}   χ² = {result.chi2:.1f}")
    _out(f"Texto: {_preview(result.plaintext)}")


def cmd_classic_break(args: argparse.Namespace) -> int:
    language = LANGUAGES[args.idioma]
    text = _input_text(args)
    if args.algoritmo == "vigenere":
        _show_vigenere(analysis.break_vigenere(text, language))
        return EXIT_OK
    if args.algoritmo == "cesar":
        caesar = analysis.break_caesar(text, language)[:3]
        rows = [(f"desplazamiento {c.shift:>2}", c.chi2, c.plaintext) for c in caesar]
    else:
        affine = analysis.break_affine(text, language)[:3]
        rows = [(f"a={c.a:>2}, b={c.b:>2}", c.chi2, c.plaintext) for c in affine]
    _out("Candidatos ordenados por χ² frente a las frecuencias del idioma (menor = mejor):")
    for label, chi2, plaintext in rows:
        _out(f"  {label}  χ²={chi2:9.1f}  {_preview(plaintext, 70)}")
    return EXIT_OK


def cmd_classic_demo(_args: argparse.Namespace) -> int:
    language = LANGUAGES["es"]
    alphabet = language.alphabet
    length = 5 + secrets.randbelow(5)
    key = "".join(secrets.choice(alphabet) for _ in range(length))
    plaintext = normalize(QUIJOTE, alphabet)
    ciphertext = ciphers.vigenere_encrypt(plaintext, key, alphabet)
    _out(f"Clave secreta elegida al azar: {key} ({length} letras)")
    _out(f"Criptograma: {_preview(ciphertext)}")
    _out("")
    _out(f"Rompiéndolo sin la clave ({len(letters_only(ciphertext, alphabet))} letras)…")
    result = analysis.break_vigenere(ciphertext, language)
    _show_vigenere(result)
    success = result.plaintext == plaintext
    _out("")
    _out("✔ Clave recuperada." if success else "✘ No se recuperó la clave esta vez.")
    return EXIT_OK if success else EXIT_CHECK_FAILED


# ─── ataque ─────────────────────────────────────────────────────────────────


def cmd_attack(args: argparse.Namespace) -> int:
    if args.demo == "lista":
        _out("Demostraciones disponibles:")
        for demo_id, (title, _) in registry.DEMOS.items():
            _out(f"  {demo_id:<20}{title}")
        _out("")
        _out("Ejecuta una con `criptolab ataque <id>`, o todas con `criptolab ataque todos`.")
        return EXIT_OK
    _info(ETHICS_NOTE)
    ids = list(registry.DEMOS) if args.demo == "todos" else [args.demo]
    all_ok = True
    for demo_id in ids:
        report = registry.run(demo_id)
        _out(report.render())
        all_ok = all_ok and report.success
    return EXIT_OK if all_ok else EXIT_CHECK_FAILED


# ─── Analizador de argumentos ───────────────────────────────────────────────

_ARGPARSE_ES = (
    ("the following arguments are required", "faltan argumentos obligatorios"),
    ("unrecognized arguments", "argumentos no reconocidos"),
    ("invalid choice", "opción no válida"),
    ("choose from", "elige entre"),
    ("expected one argument", "se esperaba un valor"),
    ("invalid int value", "número entero no válido"),
    ("not allowed with argument", "no se puede combinar con"),
    ("ambiguous option", "opción ambigua"),
    ("could match", "puede ser"),
    ("argument ", "argumento "),
)


class _Formatter(argparse.RawDescriptionHelpFormatter):
    def add_usage(
        self,
        usage: str | None,
        actions: Any,
        groups: Any,
        prefix: str | None = None,
    ) -> None:
        super().add_usage(usage, actions, groups, "uso: " if prefix is None else prefix)


class _Parser(argparse.ArgumentParser):
    """ArgumentParser con la ayuda y los errores más habituales en español."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("formatter_class", _Formatter)
        kwargs["add_help"] = False
        super().__init__(*args, **kwargs)
        self._positionals.title = "argumentos"
        self._optionals.title = "opciones"
        self.add_argument(
            "-h", "--help", action="help", default=argparse.SUPPRESS, help="muestra esta ayuda"
        )

    def error(self, message: str) -> NoReturn:
        for english, spanish in _ARGPARSE_ES:
            message = message.replace(english, spanish)
        self.print_usage(sys.stderr)
        self.exit(EXIT_ERROR, f"{self.prog}: error: {message}\n")


def _positive(text: str) -> int:
    try:
        value = int(text)
    except ValueError:
        raise argparse.ArgumentTypeError(f"{text!r} no es un número entero") from None
    if value < 1:
        raise argparse.ArgumentTypeError("debe ser mayor que cero")
    return value


def _secret_env_option(parser: argparse.ArgumentParser, what: str = "la contraseña") -> None:
    parser.add_argument(
        "--contrasena-env",
        metavar="VARIABLE",
        help=f"lee {what} de esta variable de entorno en vez de pedirla (para scripts)",
    )


def _force_option(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--forzar", action="store_true", help="sobrescribe el archivo de salida")


def _group(
    subparsers: Any, name: str, help_text: str, description: str | None = None
) -> tuple[argparse.ArgumentParser, Any]:
    parser = subparsers.add_parser(name, help=help_text, description=description or help_text)
    parser.set_defaults(func=None, help_parser=parser)
    return parser, parser.add_subparsers(title="órdenes", metavar="ORDEN")


def _command(
    subparsers: Any,
    name: str,
    func: Callable[[argparse.Namespace], int],
    help_text: str,
    description: str | None = None,
) -> argparse.ArgumentParser:
    parser: argparse.ArgumentParser = subparsers.add_parser(
        name, help=help_text, description=description or help_text
    )
    parser.set_defaults(func=func)
    return parser


EPILOG = """\
ejemplos:
  criptolab cifrar informe.pdf                 # pide una contraseña → informe.pdf.clab
  criptolab claves generar --tipo cifrado ana  # ana.key (privada) y ana.pub (pública)
  criptolab cifrar informe.pdf --para ana.pub  # solo quien tenga ana.key lo descifra
  criptolab contrasena frase                   # frase de paso de 7 palabras (~73 bits)
  criptolab contrasena evaluar                 # fortaleza + política NIST, sin eco
  criptolab escanear . --formato sarif -o secretos.sarif
  criptolab ataque todos                       # laboratorio de ataques didácticos

Las contraseñas nunca se pasan como argumentos: se piden sin eco o se leen de una
variable de entorno (--contrasena-env). Códigos de salida: 0 correcto, 1 comprobación
fallida, 2 error de uso o de E/S, 130 interrumpido.
"""


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="criptolab",
        description="CriptoLab: criptografía aplicada y laboratorio de ciberseguridad.",
        epilog=EPILOG,
    )
    parser.add_argument(
        "--version", action="version", version=f"criptolab {__version__}", help="muestra la versión"
    )
    parser.set_defaults(func=None, help_parser=parser)
    sub = parser.add_subparsers(title="órdenes", metavar="ORDEN")

    # claves
    _, keys_sub = _group(sub, "claves", "genera claves X25519/Ed25519 y muestra huellas")
    p = _command(keys_sub, "generar", cmd_keys_generate, "genera un par de claves")
    p.add_argument(
        "--tipo",
        choices=[purpose.value for purpose in keys.KeyPurpose],
        required=True,
        help="cifrado (X25519) o firma (Ed25519)",
    )
    p.add_argument("base", type=Path, help="nombre base: crea BASE.key y BASE.pub")
    p.add_argument(
        "--sin-contrasena", action="store_true", help="guarda la clave privada sin cifrar"
    )
    _secret_env_option(p, "la frase de paso de la clave")
    p = _command(keys_sub, "huella", cmd_keys_fingerprint, "huella SHA-256 de una clave pública")
    p.add_argument("clave", type=Path, help="archivo .pub")

    # cifrar / descifrar / inspeccionar
    p = _command(
        sub,
        "cifrar",
        cmd_encrypt,
        "cifra un archivo con contraseña o para claves públicas",
        "Cifra con ChaCha20-Poly1305 en trozos autenticados (STREAM). Con --para, solo los "
        "dueños de esas claves podrán descifrarlo; sin --para, se pide una contraseña.",
    )
    p.add_argument("archivo", type=Path)
    p.add_argument("-o", "--salida", type=Path, help="por defecto, ARCHIVO.clab")
    p.add_argument(
        "--para", type=Path, action="append", metavar="CLAVE.pub", help="destinatario (repetible)"
    )
    p.add_argument("--kdf", choices=["argon2id", "scrypt"], help="por defecto, Argon2id")
    _secret_env_option(p)
    _force_option(p)

    p = _command(sub, "descifrar", cmd_decrypt, "descifra y autentica un archivo .clab")
    p.add_argument("archivo", type=Path)
    p.add_argument("-o", "--salida", type=Path, help="por defecto, el nombre sin .clab")
    p.add_argument(
        "--identidad", type=Path, action="append", metavar="CLAVE.key", help="clave privada"
    )
    _secret_env_option(p, "la contraseña (o la frase de paso de la clave)")
    _force_option(p)

    p = _command(sub, "inspeccionar", cmd_inspect, "muestra la cabecera de un archivo .clab")
    p.add_argument("archivo", type=Path)

    # firmar / verificar
    p = _command(sub, "firmar", cmd_sign, "firma un archivo con Ed25519 (firma separada)")
    p.add_argument("archivo", type=Path)
    p.add_argument("--clave", type=Path, required=True, metavar="CLAVE.key")
    p.add_argument("-o", "--salida", type=Path, help="por defecto, ARCHIVO.firma")
    _secret_env_option(p, "la frase de paso de la clave")
    _force_option(p)

    p = _command(sub, "verificar", cmd_verify, "verifica una firma Ed25519")
    p.add_argument("archivo", type=Path)
    p.add_argument("--clave", type=Path, required=True, metavar="CLAVE.pub")
    p.add_argument("--firma", type=Path, help="por defecto, ARCHIVO.firma")

    # contrasena
    _, pw_sub = _group(sub, "contrasena", "genera, evalúa y protege contraseñas")
    p = _command(pw_sub, "generar", cmd_password_generate, "contraseña aleatoria")
    p.add_argument("-l", "--longitud", type=_positive, default=20)
    p.add_argument("-n", "--cantidad", type=_positive, default=1)
    p.add_argument("--sin-simbolos", action="store_true")
    p.add_argument("--sin-ambiguos", action="store_true", help="evita I, l, 1, O, 0...")
    p = _command(pw_sub, "frase", cmd_password_passphrase, "frase de paso de palabras al azar")
    p.add_argument("-p", "--palabras", type=_positive, default=7)
    p.add_argument("-n", "--cantidad", type=_positive, default=1)
    p.add_argument("--separador", default="-")
    p.add_argument("--mayusculas", action="store_true", help="primera letra en mayúscula")
    p = _command(
        pw_sub, "evaluar", cmd_password_evaluate, "estima la fortaleza y aplica NIST SP 800-63B-4"
    )
    p.add_argument(
        "--dato-personal",
        action="append",
        default=[],
        metavar="DATO",
        help="nombre, usuario, servicio... que un atacante probaría (repetible)",
    )
    p.add_argument("--mfa", action="store_true", help="la cuenta tiene segundo factor")
    _secret_env_option(p)
    p = _command(
        pw_sub, "filtrada", cmd_password_breached, "consulta Have I Been Pwned (k-anonimato)"
    )
    _secret_env_option(p)
    p = _command(pw_sub, "hash", cmd_password_hash, "hash para almacenar (formato PHC)")
    p.add_argument("--kdf", choices=["argon2id", "scrypt"])
    _secret_env_option(p)
    p = _command(pw_sub, "verificar-hash", cmd_password_verify_hash, "comprueba un hash PHC")
    p.add_argument("hash", help="cadena PHC entre comillas simples: '$argon2id$...'")
    _secret_env_option(p)

    # otp
    _, otp_sub = _group(sub, "otp", "contraseñas de un solo uso TOTP (RFC 6238)")
    otp_new = _command(otp_sub, "nuevo", cmd_otp_new, "crea un secreto y su URI otpauth://")
    otp_new.add_argument("--cuenta", required=True, help="p. ej. ana@ejemplo.org")
    otp_new.add_argument("--emisor", required=True, help="nombre del servicio")
    otp_code = _command(otp_sub, "codigo", cmd_otp_code, "código TOTP actual")
    otp_check = _command(otp_sub, "verificar", cmd_otp_verify, "comprueba un código TOTP")
    otp_check.add_argument("codigo")
    otp_check.add_argument("--ventana", type=int, default=1, help="periodos de tolerancia")
    for p in (otp_new, otp_code, otp_check):
        p.add_argument("--periodo", type=_positive, default=30)
        p.add_argument("--digitos", type=int, choices=range(6, 9), default=6, metavar="6-8")
        p.add_argument("--algoritmo", choices=["SHA1", "SHA256", "SHA512"], default="SHA1")
    for p in (otp_code, otp_check):
        p.add_argument(
            "--secreto-env", metavar="VARIABLE", help="lee el secreto de esta variable de entorno"
        )

    # integridad
    _, fim_sub = _group(sub, "integridad", "monitor de integridad de archivos (FIM)")
    fim_create = _command(fim_sub, "crear", cmd_integrity_create, "crea el manifiesto")
    fim_check = _command(fim_sub, "verificar", cmd_integrity_verify, "compara con el manifiesto")
    for p in (fim_create, fim_check):
        p.add_argument("directorio", type=Path)
        p.add_argument("-m", "--manifiesto", type=Path, help="por defecto, DIR.integridad.json")
        p.add_argument(
            "--excluir", action="append", default=[], metavar="PATRÓN", help="p. ej. '*.log'"
        )
    fim_create.add_argument("--firmar", type=Path, metavar="CLAVE.key", help="clave Ed25519")
    _secret_env_option(fim_create, "la frase de paso de la clave")
    _force_option(fim_create)
    fim_check.add_argument("--clave", type=Path, metavar="CLAVE.pub", help="exige firma válida")

    # escanear
    p = _command(
        sub,
        "escanear",
        cmd_scan,
        "busca secretos filtrados (claves de API, tokens, claves privadas)",
        "Busca secretos en archivos de texto. Por defecto los muestra censurados. "
        f"Marca una línea con «{engine.IGNORE_MARKER}» para ignorarla.",
    )
    p.add_argument("ruta", type=Path, nargs="?", default=Path())
    p.add_argument("--formato", choices=["texto", "json", "sarif"], default="texto")
    p.add_argument("-o", "--salida", type=Path)
    p.add_argument("--excluir", action="append", default=[], metavar="PATRÓN")
    p.add_argument("--linea-base", type=Path, help="ignora los hallazgos ya conocidos")
    p.add_argument("--crear-linea-base", type=Path, metavar="ARCHIVO")
    p.add_argument("--max-bytes", type=_positive, default=engine.DEFAULT_MAX_BYTES)
    p.add_argument("--revelar", action="store_true", help="muestra los secretos sin censurar")
    _force_option(p)

    # clasico
    _, classic_sub = _group(sub, "clasico", "cifrados clásicos y criptoanálisis")
    classic_encrypt = _command(classic_sub, "cifrar", cmd_classic_encrypt, "cifra un texto")
    classic_decrypt = _command(classic_sub, "descifrar", cmd_classic_decrypt, "descifra un texto")
    classic_break = _command(classic_sub, "romper", cmd_classic_break, "rompe un criptograma")
    for p in (classic_encrypt, classic_decrypt, classic_break):
        p.add_argument("algoritmo", choices=["cesar", "vigenere", "afin"])
        if p is not classic_break:
            p.add_argument("--clave", required=True, help="número, palabra o a,b (afín)")
        p.add_argument("texto", nargs="?", help="si se omite, se lee de la entrada estándar")
        p.add_argument("--idioma", choices=sorted(LANGUAGES), default="es")
    _command(classic_sub, "demo", cmd_classic_demo, "cifra el Quijote con Vigenère y lo rompe")

    # ataque
    p = _command(
        sub,
        "ataque",
        cmd_attack,
        "laboratorio de ataques didácticos",
        ETHICS_NOTE,
    )
    p.add_argument(
        "demo",
        nargs="?",
        default="lista",
        choices=["lista", "todos", *registry.DEMOS],
        metavar="DEMO",
        help="'lista' (por defecto), 'todos' o el identificador de una demostración",
    )
    return parser


def _os_reason(exc: OSError) -> str:
    reasons = {
        errno.ENOENT: "no existe",
        errno.EACCES: "permiso denegado",
        errno.EISDIR: "es un directorio",
        errno.ENOTDIR: "no es un directorio",
        errno.EEXIST: "ya existe",
        errno.ENOSPC: "no queda espacio en el disco",
    }
    if exc.errno is None:
        return str(exc)
    reason = reasons.get(exc.errno, exc.strerror or str(exc))
    return f"{exc.filename}: {reason}" if exc.filename else reason


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:  # consolas sin UTF-8: mejor '?' que un error
            reconfigure(errors="replace")
    parser = build_parser()
    args, extra = parser.parse_known_args(argv)
    if extra:
        # Python < 3.13 llena un posicional opcional con "nada" si una opción lo
        # separa del anterior: `clasico cifrar vigenere --clave X "texto"`.
        if getattr(args, "texto", "") is None and len(extra) == 1 and extra[0][:1] != "-":
            args.texto = extra[0]
        else:
            parser.error(f"unrecognized arguments: {' '.join(extra)}")
    if args.func is None:
        args.help_parser.print_help(sys.stderr)
        return EXIT_ERROR
    try:
        return int(args.func(args))
    except KeyboardInterrupt:
        _info("\ninterrumpido")
        return EXIT_INTERRUPTED
    except (DecryptionError, SignatureError) as exc:
        _info(f"criptolab: {exc}")
        return EXIT_CHECK_FAILED
    except CriptoLabError as exc:
        _info(f"criptolab: error: {exc}")
        return EXIT_ERROR
    except OSError as exc:
        _info(f"criptolab: error: {_os_reason(exc)}")
        return EXIT_ERROR
