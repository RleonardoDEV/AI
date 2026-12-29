from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path
from typing import ClassVar
from xml.etree import ElementTree

import pytest
from pydantic import ValidationError

from app.brand import APP_NAME, APP_VERSION
from app.config import AppEnv, Settings

ROOT = Path(__file__).parents[2]


def _settings(**overrides: object) -> Settings:
    base: dict[str, object] = {"_env_file": None}
    return Settings(**{**base, **overrides})  # type: ignore[arg-type]


class TestGraphScopeGuard:
    """docs/04 §2: combinar Sites.Selected con un ámbito amplio lo anula.

    Es un fallo silencioso — todo sigue funcionando, solo que con acceso a todo
    el contenido del usuario — así que se rechaza al arrancar.
    """

    def test_sites_selected_alone_is_accepted(self) -> None:
        settings = _settings(graph_scopes="https://graph.microsoft.com/Sites.Selected")
        assert settings.graph_scope_list == ["https://graph.microsoft.com/Sites.Selected"]

    def test_broad_scopes_alone_are_accepted(self) -> None:
        scopes = "https://graph.microsoft.com/Files.Read.All https://graph.microsoft.com/Sites.Read.All"
        assert len(_settings(graph_scopes=scopes).graph_scope_list) == 2

    @pytest.mark.parametrize(
        "broad",
        ["Files.Read.All", "Sites.Read.All", "Files.ReadWrite.All", "Sites.ReadWrite.All"],
    )
    def test_mixing_is_rejected(self, broad: str) -> None:
        with pytest.raises(ValidationError, match="pierde su efecto restrictivo"):
            _settings(
                graph_scopes=f"https://graph.microsoft.com/Sites.Selected "
                f"https://graph.microsoft.com/{broad}"
            )

    def test_message_names_the_offending_scope(self) -> None:
        with pytest.raises(ValidationError, match="Files.Read.All"):
            _settings(graph_scopes="Sites.Selected Files.Read.All")


class TestContentLogging:
    def test_allowed_in_local(self) -> None:
        settings = _settings(app_env=AppEnv.LOCAL, log_document_content=True)
        settings.validate_runtime()

    def test_rejected_outside_local(self) -> None:
        settings = _settings(
            app_env=AppEnv.PRODUCTION,
            log_document_content=True,
            azure_tenant_id="t",
            azure_api_client_id="c",
        )
        with pytest.raises(ValueError, match="solo se admite en APP_ENV=local"):
            settings.validate_runtime()

    def test_default_is_off(self) -> None:
        assert _settings().log_document_content is False


class TestDerivedValues:
    def test_authority_and_audience(self) -> None:
        settings = _settings(azure_tenant_id="tid", azure_api_client_id="cid")
        assert settings.entra_authority == "https://login.microsoftonline.com/tid"
        assert settings.api_audience == "api://cid"
        assert settings.microsoft_configured is True

    def test_not_configured_without_ids(self) -> None:
        assert _settings().microsoft_configured is False

    def test_production_requires_microsoft_ids(self) -> None:
        with pytest.raises(ValueError, match="AZURE_TENANT_ID"):
            _settings(app_env=AppEnv.PRODUCTION).validate_runtime()

    def test_sessions_last_less_with_entra(self) -> None:
        assert _settings().session_days == 30
        assert _settings(auth_provider="entra").session_days == 7
        assert _settings(auth_provider="entra", session_ttl_days=1).session_days == 1


class TestEntra:
    """Lo que falta se dice al arrancar, no el día que alguien no puede entrar."""

    GOOD: ClassVar[dict[str, object]] = {
        "auth_provider": "entra",
        "azure_tenant_id": "11111111-2222-3333-4444-555555555555",
        "azure_api_client_id": "cid",
        "azure_api_client_secret": "s",
        "public_url": "https://proyectos.example.com",
    }

    @pytest.mark.parametrize(
        "change", [{}, {"azure_api_client_secret": "", "azure_api_certificate": "entra.pem"}]
    )
    def test_complete_is_accepted(self, change: dict[str, object]) -> None:
        _settings(**{**self.GOOD, **change}).validate_runtime()

    @pytest.mark.parametrize(
        ("change", "message"),
        [
            ({"azure_api_client_secret": ""}, "AZURE_API_CERTIFICATE"),
            ({"public_url": ""}, "PUBLIC_URL"),
            ({"azure_tenant_id": "common"}, "cualquier otra"),
            ({"azure_tenant_id": "Organizations"}, "cualquier otra"),
        ],
    )
    def test_incomplete_is_refused(self, change: dict[str, object], message: str) -> None:
        with pytest.raises(ValueError, match=message):
            _settings(**{**self.GOOD, **change}).validate_runtime()


class TestExampleFile:
    """Copiar .env.example es el primer paso de cualquiera que instala esto."""

    # Hoy no cambian nada: solo impiden una configuración peligrosa cuando exista la conexión
    # con SharePoint, o si alguien quisiera registrar el contenido de los documentos.
    GUARDS: ClassVar[set[str]] = {"GRAPH_SCOPES", "LOG_DOCUMENT_CONTENT", "RETRIEVAL_PROVIDER"}

    def test_it_works_untouched(self, monkeypatch: pytest.MonkeyPatch) -> None:
        for name in Settings.model_fields:
            monkeypatch.delenv(name.upper(), raising=False)
        example = Settings(_env_file=ROOT / ".env.example")  # type: ignore[call-arg]
        example.validate_runtime()
        assert example == Settings(_env_file=None)  # type: ignore[call-arg]

    def test_it_mentions_every_setting(self) -> None:
        text = (ROOT / ".env.example").read_text(encoding="utf-8")
        named = set(re.findall(r"^(?:# )?([A-Z_]+)=", text, re.MULTILINE))
        assert {name.upper() for name in Settings.model_fields} - named == self.GUARDS

    def test_empty_variables_count_as_not_set(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Compose pasa «AUTH_PROVIDER=» como una variable vacía, no como una que falta."""
        monkeypatch.setenv("AUTH_PROVIDER", "")
        monkeypatch.setenv("SESSION_TTL_DAYS", "")
        assert _settings().auth_provider is None
        assert _settings().session_days == 30


def test_the_version_is_the_same_everywhere() -> None:
    """Servidor, interfaz y aplicación nativa se publican juntos, con una sola etiqueta."""
    package = json.loads((ROOT / "frontend/package.json").read_text(encoding="utf-8"))
    cargo = tomllib.loads((ROOT / "frontend/src-tauri/Cargo.toml").read_text(encoding="utf-8"))
    assert package["version"] == cargo["package"]["version"] == APP_VERSION


def test_the_name_is_the_same_everywhere() -> None:
    """Los sitios que hay que tocar para cambiarlo son estos, y docs/SETUP.md los enumera."""
    frontend = ROOT / "frontend"
    written = {
        "src/lib/brand.ts": f'APP_NAME = "{APP_NAME}"',
        "index.html": f"<title>{APP_NAME}</title>",
        "public/manifest.webmanifest": f'"name": "{APP_NAME}"',
        "src-tauri/tauri.conf.json": f'"productName": "{APP_NAME}"',
        "src-tauri/gen/android/app/src/main/res/values/strings.xml": f'"{APP_NAME}"',
    }
    guide = (ROOT / "docs/SETUP.md").read_text(encoding="utf-8")
    for path, text in written.items():
        assert text in (frontend / path).read_text(encoding="utf-8"), path
        assert f"frontend/{path}" in guide, path


def test_native_resources_are_valid_xml() -> None:
    """Un fallo aquí no se vería hasta publicar: las aplicaciones de Android y de Mac no se compilan
    en cada cambio, y un comentario con dos guiones seguidos basta para que no salgan."""
    native = ROOT / "frontend/src-tauri"
    files = [native / "Info.plist", *sorted((native / "gen/android/app/src/main").rglob("*.xml"))]
    assert len(files) > 1
    broken = {}
    for file in files:
        try:
            ElementTree.parse(file)
        except ElementTree.ParseError as error:
            broken[file.name] = str(error)
    assert not broken


def test_what_is_not_built_yet_is_refused() -> None:
    with pytest.raises(ValueError, match="todavía no está disponible"):
        _settings(retrieval_provider="m365").validate_runtime()
