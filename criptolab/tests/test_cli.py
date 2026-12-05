"""Tests de la interfaz de línea de órdenes (se llama a `main` en el propio proceso)."""

from __future__ import annotations

import argparse
import io
import json
import random
import string
import urllib.error
from collections.abc import Iterator
from pathlib import Path

import pytest

from criptolab import cli
from criptolab.attacks import registry
from criptolab.classical import ciphers
from criptolab.classical.languages import normalize
from criptolab.classical.samples import QUIJOTE
from criptolab.crypto.kdf import ScryptParams

FAST = ScryptParams(log2_n=4, r=1, p=1)  # solo para que los tests sean rápidos
PASSWORD = "caballo-grapa-bateria-correcto-luna"  # criptolab:ignorar (de prueba)


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(cli, "_kdf_params", lambda name: FAST)
    monkeypatch.setenv("CL_PW", PASSWORD)

    def unexpected_prompt(prompt: str) -> str:
        raise AssertionError(f"la CLI no debería preguntar aquí: {prompt!r}")

    monkeypatch.setattr(cli, "_prompt", unexpected_prompt)


def run(*args: str) -> int:
    return cli.main(list(args))


def _all_actions(parser: argparse.ArgumentParser) -> Iterator[argparse.Action]:
    for action in parser._actions:
        yield action
        if isinstance(action, argparse._SubParsersAction):
            for subparser in action.choices.values():
                yield from _all_actions(subparser)


# ─── Generalidades ──────────────────────────────────────────────────────────


def test_without_command_shows_help(capsys):
    assert run() == 2
    assert "órdenes" in capsys.readouterr().err


def test_group_without_subcommand_shows_its_help(capsys):
    assert run("contrasena") == 2
    assert "evaluar" in capsys.readouterr().err


def test_version(capsys):
    with pytest.raises(SystemExit) as exc:
        run("--version")
    assert exc.value.code == 0
    assert capsys.readouterr().out.startswith("criptolab ")


def test_usage_errors_are_in_spanish(capsys):
    with pytest.raises(SystemExit) as exc:
        run("cifrar")
    assert exc.value.code == 2
    assert "faltan argumentos obligatorios" in capsys.readouterr().err


def test_secrets_are_never_command_line_arguments():
    """Regla de diseño: ninguna opción recibe directamente una contraseña o un secreto."""
    options = {opt for action in _all_actions(cli.build_parser()) for opt in action.option_strings}
    assert "--contrasena-env" in options
    assert not options & {"--contrasena", "--password", "--secreto", "--clave-secreta"}


def test_missing_input_file(capsys):
    assert run("cifrar", "no-existe.txt", "--contrasena-env", "CL_PW") == 2
    assert "no existe" in capsys.readouterr().err


def test_missing_environment_variable(monkeypatch, capsys):
    monkeypatch.delenv("NO_EXISTE_XYZ", raising=False)
    Path("nota.txt").write_text("hola")
    assert run("cifrar", "nota.txt", "--contrasena-env", "NO_EXISTE_XYZ") == 2
    assert "NO_EXISTE_XYZ" in capsys.readouterr().err


def test_ctrl_c_exits_130(monkeypatch):
    def interrupt(prompt: str) -> str:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "_prompt", interrupt)
    Path("nota.txt").write_text("hola")
    assert run("cifrar", "nota.txt") == 130


# ─── Cifrado con contraseña ─────────────────────────────────────────────────


def test_encrypt_inspect_decrypt_with_password(capsys):
    Path("nota.txt").write_text("secreto: 42\n")
    assert run("cifrar", "nota.txt", "--contrasena-env", "CL_PW") == 0
    assert Path("nota.txt.clab").exists()
    assert run("inspeccionar", "nota.txt.clab") == 0
    assert "contraseña" in capsys.readouterr().out
    assert run("descifrar", "nota.txt.clab", "-o", "claro.txt", "--contrasena-env", "CL_PW") == 0
    assert Path("claro.txt").read_text() == "secreto: 42\n"


def test_wrong_password_and_tampering_exit_1_without_output(monkeypatch, capsys):
    Path("nota.txt").write_text("x" * 1000)
    assert run("cifrar", "nota.txt", "--contrasena-env", "CL_PW") == 0
    monkeypatch.setenv("CL_MALA", "otra-contrasena-cualquiera")
    assert run("descifrar", "nota.txt.clab", "-o", "a.txt", "--contrasena-env", "CL_MALA") == 1
    assert not Path("a.txt").exists()
    assert "contraseña incorrecta o archivo manipulado" in capsys.readouterr().err
    data = bytearray(Path("nota.txt.clab").read_bytes())
    data[-5] ^= 1
    Path("nota.txt.clab").write_bytes(bytes(data))
    assert run("descifrar", "nota.txt.clab", "-o", "b.txt", "--contrasena-env", "CL_PW") == 1
    assert not Path("b.txt").exists()  # nada de texto claro sin autenticar en disco


def test_refuses_to_overwrite_without_forzar(capsys):
    Path("nota.txt").write_text("hola")
    Path("nota.txt.clab").write_text("ya estaba")
    assert run("cifrar", "nota.txt", "--contrasena-env", "CL_PW") == 2
    assert "ya existe" in capsys.readouterr().err
    assert Path("nota.txt.clab").read_text() == "ya estaba"
    assert run("cifrar", "nota.txt", "--contrasena-env", "CL_PW", "--forzar") == 0


def test_interactive_password_must_be_confirmed(monkeypatch, capsys):
    Path("nota.txt").write_text("hola")
    answers = iter([PASSWORD, "distinta"])
    monkeypatch.setattr(cli, "_prompt", lambda prompt: next(answers))
    assert run("cifrar", "nota.txt") == 2
    assert "no coinciden" in capsys.readouterr().err
    answers = iter([PASSWORD, PASSWORD, PASSWORD])
    assert run("cifrar", "nota.txt") == 0
    assert run("descifrar", "nota.txt.clab", "-o", "copia.txt") == 0
    assert Path("copia.txt").read_text() == "hola"


def test_weak_password_triggers_warning(monkeypatch, capsys):
    monkeypatch.setenv("CL_DEBIL", "123456")
    Path("nota.txt").write_text("hola")
    assert run("cifrar", "nota.txt", "--contrasena-env", "CL_DEBIL") == 0
    assert "muy débil" in capsys.readouterr().err


# ─── Claves públicas y firmas ───────────────────────────────────────────────


def test_public_key_encryption_with_protected_identity(monkeypatch, capsys):
    monkeypatch.setenv("CL_KP", "frase-de-paso-de-la-clave")
    assert run("claves", "generar", "--tipo", "cifrado", "ana", "--contrasena-env", "CL_KP") == 0
    assert run("claves", "generar", "--tipo", "cifrado", "luis", "--sin-contrasena") == 0
    assert Path("ana.key").stat().st_mode & 0o777 == 0o600
    assert run("claves", "huella", "ana.pub") == 0
    assert "SHA256:" in capsys.readouterr().out

    Path("plan.txt").write_text("plan")
    assert run("cifrar", "plan.txt", "--para", "ana.pub", "--para", "luis.pub") == 0
    assert run(
        "descifrar", "plan.txt.clab", "-o", "a.txt", "--identidad", "ana.key",
        "--contrasena-env", "CL_KP",
    ) == 0  # fmt: skip
    assert run("descifrar", "plan.txt.clab", "-o", "l.txt", "--identidad", "luis.key") == 0
    assert Path("a.txt").read_text() == Path("l.txt").read_text() == "plan"

    assert run("descifrar", "plan.txt.clab", "-o", "c.txt") == 2  # falta --identidad
    assert run("claves", "generar", "--tipo", "cifrado", "eva", "--sin-contrasena") == 0
    assert run("descifrar", "plan.txt.clab", "-o", "e.txt", "--identidad", "eva.key") == 1
    assert not Path("e.txt").exists()


def test_recipients_and_password_are_exclusive():
    assert run("claves", "generar", "--tipo", "cifrado", "ana", "--sin-contrasena") == 0
    Path("plan.txt").write_text("plan")
    assert run("cifrar", "plan.txt", "--para", "ana.pub", "--contrasena-env", "CL_PW") == 2


def test_sign_and_verify(capsys):
    assert run("claves", "generar", "--tipo", "firma", "yo", "--sin-contrasena") == 0
    Path("contrato.txt").write_text("acepto")
    assert run("firmar", "contrato.txt", "--clave", "yo.key") == 0
    assert Path("contrato.txt.firma").exists()
    assert run("verificar", "contrato.txt", "--clave", "yo.pub") == 0
    assert "FIRMA VÁLIDA" in capsys.readouterr().out
    Path("contrato.txt").write_text("acepto... o no")
    assert run("verificar", "contrato.txt", "--clave", "yo.pub") == 1
    assert "NO VÁLIDA" in capsys.readouterr().err
    assert run("claves", "generar", "--tipo", "cifrado", "cif", "--sin-contrasena") == 0
    assert run("firmar", "contrato.txt", "--clave", "cif.key", "--forzar") == 2


# ─── Contraseñas ────────────────────────────────────────────────────────────


def test_password_generators(capsys):
    assert run("contrasena", "generar", "-n", "3", "-l", "24", "--sin-simbolos") == 0
    lines = capsys.readouterr().out.split()
    assert len(lines) == 3 and all(len(line) == 24 and line.isalnum() for line in lines)
    assert run("contrasena", "frase", "-p", "5", "--separador", ".") == 0
    assert capsys.readouterr().out.strip().count(".") == 4


def test_password_evaluation(monkeypatch, capsys):
    monkeypatch.setenv("P", "dragon2024")
    assert run("contrasena", "evaluar", "--contrasena-env", "P") == 1
    out = capsys.readouterr().out
    assert "NO cumple" in out and "dragon" not in out  # nunca se muestra la contraseña
    monkeypatch.setenv("P", "templo-espada-llegar-noche-cola-violeta")
    assert run("contrasena", "evaluar", "--contrasena-env", "P") == 0
    assert "muy fuerte" in capsys.readouterr().out


def test_password_hash_and_verify(monkeypatch, capsys):
    assert run("contrasena", "hash", "--contrasena-env", "CL_PW") == 0
    encoded = capsys.readouterr().out.strip()
    assert encoded.startswith("$scrypt$")
    assert run("contrasena", "verificar-hash", encoded, "--contrasena-env", "CL_PW") == 0
    monkeypatch.setenv("OTRA", "otra-contrasena-distinta")
    assert run("contrasena", "verificar-hash", encoded, "--contrasena-env", "OTRA") == 1
    assert run("contrasena", "verificar-hash", "$no$valido", "--contrasena-env", "CL_PW") == 2


def test_breach_check(monkeypatch, capsys):
    counts = iter([3, 0])
    monkeypatch.setattr(cli.breaches, "pwned_count", lambda password: next(counts))
    assert run("contrasena", "filtrada", "--contrasena-env", "CL_PW") == 1
    captured = capsys.readouterr()
    assert "FILTRADA" in captured.out and "prefijo" in captured.err
    assert run("contrasena", "filtrada", "--contrasena-env", "CL_PW") == 0

    def offline(password: str) -> int:
        raise urllib.error.URLError("sin red")

    monkeypatch.setattr(cli.breaches, "pwned_count", offline)
    assert run("contrasena", "filtrada", "--contrasena-env", "CL_PW") == 2


# ─── OTP ────────────────────────────────────────────────────────────────────


def test_otp_new_code_and_verify(monkeypatch, capsys):
    assert run("otp", "nuevo", "--cuenta", "ana@ejemplo.org", "--emisor", "Lab") == 0
    out = capsys.readouterr().out
    assert "otpauth://totp/Lab:ana@ejemplo.org?" in out
    monkeypatch.setenv("OTP_S", out.split("secret=")[1].split("&")[0])
    assert run("otp", "codigo", "--secreto-env", "OTP_S") == 0
    code = capsys.readouterr().out.strip()
    assert len(code) == 6 and code.isdigit()
    assert run("otp", "verificar", code, "--secreto-env", "OTP_S") == 0
    assert run("otp", "verificar", "12345", "--secreto-env", "OTP_S") == 1


# ─── Integridad ─────────────────────────────────────────────────────────────


def test_integrity_signed_manifest_inside_monitored_directory(capsys):
    assert run("claves", "generar", "--tipo", "firma", "admin", "--sin-contrasena") == 0
    web = Path("web")
    web.mkdir()
    (web / "index.html").write_text("<h1>Hola</h1>")
    (web / "debug.log").write_text("ruido")
    manifest = ["-m", "web/manifiesto.json"]
    signed = ["--firmar", "admin.key", "--excluir", "*.log"]
    assert run("integridad", "crear", "web", *manifest, *signed) == 0
    assert run("integridad", "verificar", "web", *manifest, "--clave", "admin.pub") == 0
    capsys.readouterr()

    (web / "index.html").write_text("<h1>HACKEADO</h1>")
    (web / "shell.php").write_text("<?php ?>")
    (web / "otro.log").write_text("más ruido")
    assert run("integridad", "verificar", "web", *manifest, "--clave", "admin.pub") == 1
    out = capsys.readouterr().out
    assert "MODIFICADO index.html" in out and "AÑADIDO    shell.php" in out
    assert "otro.log" not in out and "manifiesto.json" not in out

    path = web / "manifiesto.json"
    path.write_text(path.read_text().replace('"*.log"', '"*.log", "*.php"'))
    assert run("integridad", "verificar", "web", *manifest, "--clave", "admin.pub") == 1
    assert "NO VÁLIDA" in capsys.readouterr().err


def test_integrity_default_manifest_lives_next_to_directory(capsys):
    Path("datos").mkdir()
    Path("datos/a.txt").write_text("a")
    assert run("integridad", "crear", "datos") == 0
    assert Path("datos.integridad.json").exists()
    assert "SIN firmar" in capsys.readouterr().out
    assert run("integridad", "verificar", "datos") == 0
    Path("datos/a.txt").unlink()
    assert run("integridad", "verificar", "datos") == 1


# ─── Escáner de secretos ────────────────────────────────────────────────────


def _fake_github_token() -> str:
    rng = random.Random(5)
    alphabet = string.ascii_letters + string.digits
    return "gh" + "p_" + "".join(rng.choice(alphabet) for _ in range(36))


def test_scan_redacts_by_default_and_supports_baselines(capsys):
    token = _fake_github_token()
    Path("repo").mkdir()
    Path("repo/config.py").write_text(f'TOKEN = "{token}"\n')
    assert run("escanear", "repo") == 1
    out = capsys.readouterr().out
    assert "github-token" in out and token not in out
    assert run("escanear", "repo", "--revelar") == 1
    assert token in capsys.readouterr().out
    assert run("escanear", "repo", "--formato", "json", "--revelar") == 2

    assert run("escanear", "repo", "--formato", "sarif", "-o", "informe.sarif") == 1
    sarif = Path("informe.sarif").read_text()
    assert json.loads(sarif)["version"] == "2.1.0" and token not in sarif

    assert run("escanear", "repo", "--crear-linea-base", "base.json") == 0
    assert token not in Path("base.json").read_text()
    assert run("escanear", "repo", "--linea-base", "base.json") == 0
    assert run("escanear", "no-existe") == 2


# ─── Criptografía clásica ───────────────────────────────────────────────────


def test_classical_encrypt_decrypt(capsys):
    assert run("clasico", "cifrar", "vigenere", "--clave", "limón", "Ataque al amanecer") == 0
    ciphertext = capsys.readouterr().out.strip()
    assert ciphertext != "Ataque al amanecer"
    assert run("clasico", "descifrar", "vigenere", "--clave", "LIMON", ciphertext) == 0
    assert capsys.readouterr().out.strip() == "Ataque al amanecer"
    assert run("clasico", "cifrar", "afin", "--clave", "3,1", "hola") == 2  # 3 no es invertible
    assert run("clasico", "cifrar", "cesar", "--clave", "x", "hola") == 2


def test_classical_text_can_go_before_or_after_the_options(capsys):
    assert run("clasico", "cifrar", "cesar", "Hola", "--clave", "1") == 0
    assert run("clasico", "cifrar", "cesar", "--clave", "1", "Hola") == 0
    assert capsys.readouterr().out.split() == ["Ipmb", "Ipmb"]
    with pytest.raises(SystemExit):
        run("clasico", "cifrar", "cesar", "--clave", "1", "Hola", "sobra")


def test_classical_reads_standard_input(monkeypatch, capsys):
    monkeypatch.setattr("sys.stdin", io.StringIO("Hola mundo"))
    assert run("clasico", "cifrar", "cesar", "--clave", "1") == 0
    assert capsys.readouterr().out.strip() == "Ipmb nvñep"


def test_classical_breaking(capsys):
    ciphertext = ciphers.vigenere_encrypt(normalize(QUIJOTE), "CERVANTES")
    assert run("clasico", "romper", "vigenere", ciphertext) == 0
    assert "Clave: CERVANTES" in capsys.readouterr().out
    ciphertext = ciphers.affine_encrypt(normalize(QUIJOTE), 5, 8)
    assert run("clasico", "romper", "afin", ciphertext) == 0
    first = capsys.readouterr().out.splitlines()[1]
    assert "a= 5, b= 8" in first and "En un lugar de la Mancha" in first
    assert run("clasico", "demo") == 0
    assert "✔ Clave recuperada" in capsys.readouterr().out


# ─── Laboratorio de ataques ─────────────────────────────────────────────────


def test_attack_list_and_run(capsys):
    assert run("ataque") == 0
    out = capsys.readouterr().out
    assert all(demo_id in out for demo_id in registry.DEMOS)
    assert run("ataque", "mersenne") == 0
    captured = capsys.readouterr()
    assert "✔ ATAQUE CON ÉXITO" in captured.out and "delito" in captured.err
    with pytest.raises(SystemExit):
        run("ataque", "no-existe")
