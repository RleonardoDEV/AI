"""Tests del escáner de secretos.

Los secretos de prueba se FABRICAN en tiempo de ejecución a partir de trozos:
así este archivo no contiene ningún token completo que pueda disparar la
protección contra secretos de GitHub (ni nuestro propio escáner en CI).
"""

from __future__ import annotations

import json
import random
import string

import pytest

from criptolab.scanner import engine, reports
from criptolab.scanner.rules import looks_like_placeholder, shannon_entropy

_rng = random.Random(20261204)
ALNUM = string.ascii_letters + string.digits


def rand(n: int, alphabet: str = ALNUM) -> str:
    return "".join(_rng.choice(alphabet) for _ in range(n))


FAKE = {
    "aws-access-key-id": "AK" + "IA" + rand(16, string.ascii_uppercase + "234567"),
    "github-token": "gh" + "p_" + rand(36),
    "github-token-granular": "github" + "_pat_" + rand(82, ALNUM + "_"),
    "gitlab-token": "gl" + "pat-" + rand(20),
    "slack-token": "xo" + "xb-" + rand(12, string.digits) + "-" + rand(24),
    "stripe-key": "sk" + "_live_" + rand(24),
    "google-api-key": "AI" + "za" + rand(35),
    "anthropic-api-key": "sk-" + "ant-api03-" + rand(90, ALNUM + "-_"),
    "openai-api-key": "sk-" + "proj-" + rand(48),
    "npm-token": "np" + "m_" + rand(36),
    "sendgrid-api-key": "S" + "G." + rand(22) + "." + rand(43),
    "telegram-bot-token": rand(9, string.digits) + ":A" + "A" + rand(33),
    "jwt": "ey" + "J" + rand(20) + ".ey" + "J" + rand(30) + "." + rand(43),
}


@pytest.mark.parametrize("rule_id", sorted(FAKE))
def test_detects_each_provider(rule_id):
    secret = FAKE[rule_id]
    findings = engine.scan_text(f'config = "{secret}"\n', "config.py")
    assert [f.rule_id for f in findings] == [rule_id]
    assert findings[0].secret == secret
    assert findings[0].line == 1 and findings[0].column == len('config = "') + 1


def test_private_key_header():
    text = "-----BEGIN " + "OPENSSH PRIVATE KEY-----\nb3BlbnNzaC1rZXktdjEAAAAA\n"
    (finding,) = engine.scan_text(text, "id_ed25519")
    assert finding.rule_id == "clave-privada" and finding.severity == "alta"


def test_aws_secret_key_and_connection_urls():
    aws = "aws_secret_access_key = " + rand(40, ALNUM + "/+")
    assert [f.rule_id for f in engine.scan_text(aws)] == ["aws-secret-access-key"]
    url = "DATABASE_URL=postgres://app:" + rand(18) + "@db.interna:5432/prod"
    found = engine.scan_text(url)
    assert "url-con-credenciales" in {f.rule_id for f in found}
    assert not engine.scan_text("postgres://usuario:password@localhost/db")  # ejemplo


def test_generic_assignments_need_entropy_and_skip_placeholders():
    assert engine.scan_text(f'password = "{rand(20)}"')
    assert engine.scan_text(f"API_TOKEN={rand(32)}")  # estilo .env
    for benign in [
        'password = "changeme"',
        'password = "<tu-contraseña>"',
        'token = "${GITHUB_TOKEN}"',
        "password = os.environ['PASSWORD']",
        'password_label = "Introduce tu contraseña"',
        'api_key = "xxxxxxxxxxxxxxxx"',
        "SECRET_KEY=${SECRET}",
    ]:
        assert engine.scan_text(benign) == [], benign


def test_specific_rule_wins_over_generic():
    secret = FAKE["stripe-key"]
    findings = engine.scan_text(f'api_key = "{secret}"')
    assert [f.rule_id for f in findings] == ["stripe-key"]


def test_inline_ignore_marker():
    line = f'token = "{FAKE["github-token"]}"  # criptolab:ignorar (token revocado de ejemplo)'
    assert engine.scan_text(line) == []


def test_redaction_never_reveals_the_secret():
    (finding,) = engine.scan_text(FAKE["github-token"])
    assert finding.redacted == FAKE["github-token"][:4] + "…[40]"
    assert FAKE["github-token"] not in repr(finding)
    result = engine.ScanResult(findings=[finding], files_scanned=1)
    for rendered in (reports.to_text(result), reports.to_json(result), reports.to_sarif(result)):
        assert FAKE["github-token"] not in rendered


def test_entropy_and_placeholders():
    assert shannon_entropy("") == 0
    assert shannon_entropy("aaaa") == 0
    assert shannon_entropy("abcd") == pytest.approx(2.0)
    assert looks_like_placeholder("aaaaaaaaaa")
    assert looks_like_placeholder("your-api-key-here")
    assert not looks_like_placeholder(rand(24))


def test_scan_path_walks_skips_and_uses_baseline(tmp_path):
    repo = tmp_path / "repo"
    (repo / "src").mkdir(parents=True)
    (repo / "node_modules" / "lib").mkdir(parents=True)
    (repo / "src" / "app.py").write_text(f'TOKEN = "{FAKE["github-token"]}"\n')
    (repo / "src" / "settings.py").write_text(f'key = "{FAKE["google-api-key"]}"\n')
    (repo / "node_modules" / "lib" / "x.js").write_text(f'k="{FAKE["npm-token"]}"\n')
    (repo / "logo.png").write_bytes(b"\x89PNG\x00\x00" + FAKE["stripe-key"].encode())
    (repo / "grande.txt").write_text("a" * 100)

    result = engine.scan_path(repo, max_bytes=80)
    assert {f.path for f in result.findings} == {"src/app.py", "src/settings.py"}
    assert any("binario" in s for s in result.files_skipped)
    assert any("grande.txt" in s for s in result.files_skipped)

    baseline_file = tmp_path / "base.json"
    first = [f for f in result.findings if f.path == "src/app.py"]
    baseline_file.write_text(engine.baseline_json(first))
    assert FAKE["github-token"] not in baseline_file.read_text()
    again = engine.scan_path(repo, baseline=engine.load_baseline(baseline_file))
    assert [f.path for f in again.findings] == ["src/settings.py"]
    assert again.suppressed == 1

    excluded = engine.scan_path(repo, exclude=["src/settings.py"])
    assert [f.path for f in excluded.findings] == ["src/app.py"]


def test_sarif_structure():
    (finding,) = engine.scan_text(FAKE["aws-access-key-id"], "infra/main.tf")
    sarif = json.loads(reports.to_sarif(engine.ScanResult(findings=[finding], files_scanned=1)))
    assert sarif["version"] == "2.1.0"
    run = sarif["runs"][0]
    assert {r["id"] for r in run["tool"]["driver"]["rules"]} >= {"aws-access-key-id"}
    (res,) = run["results"]
    assert res["ruleId"] == "aws-access-key-id" and res["level"] == "error"
    location = res["locations"][0]["physicalLocation"]
    assert location["artifactLocation"]["uri"] == "infra/main.tf"
    assert location["region"] == {"startLine": 1, "startColumn": 1}


def test_this_repository_has_no_secrets():
    """Comemos nuestra propia comida: el proyecto no debe contener secretos."""
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    result = engine.scan_path(root)
    assert result.findings == [], reports.to_text(result)


def test_code_between_two_string_literals_is_not_a_secret():
    line = 'secret = response.split("secret=")[1].split("&")[0]'
    assert engine.scan_text(line) == []


def test_truncated_values_in_documentation_are_placeholders():
    # La propia salida censurada del escáner ("ghp_…[40]") tampoco debe volver a saltar.
    assert looks_like_placeholder("SHA256:…")
    assert engine.scan_text('"clave": "SHA256:…"') == []
