"""Configuración de la aplicación.

Toda la configuración llega por variables de entorno. Ningún secreto vive en el
código ni en el repositorio (ver docs/04, sección 5).
"""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class AppEnv(StrEnum):
    LOCAL = "local"
    STAGING = "staging"
    PRODUCTION = "production"


# Orígenes desde los que hablan los clientes empaquetados con Tauri. El navegador
# servido por la propia API no necesita CORS: comparte origen.
_NATIVE_ORIGINS = "tauri://localhost http://tauri.localhost https://tauri.localhost"


class Settings(BaseSettings):
    """Configuración tipada. Falla al arrancar si algo obligatorio falta."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
        # «AJUSTE=» sin nada detrás es no haberlo rellenado, no pedir un valor vacío.
        env_ignore_empty=True,
    )

    app_env: AppEnv = AppEnv.LOCAL
    log_level: str = "INFO"

    # Registrar contenido de documentos solo se admite en depuración local.
    log_document_content: bool = False

    # ── Acceso ────────────────────────────────────────────────────────
    # local = cuentas propias · entra = Microsoft Entra ID (docs/07).
    # Sin valor: local en APP_ENV=local y entra en cualquier otro entorno. Usar
    # cuentas locales fuera de local tiene que ser una decisión explícita.
    auth_provider: Literal["local", "entra"] | None = None
    # Días que dura una sesión. Sin valor: 30 con cuentas propias, que se alargan al
    # usarla, y 7 con Entra ID, que no se alargan: quien deja la organización deja de
    # entrar sin que nadie tenga que acordarse de quitarle la cuenta.
    session_ttl_days: int | None = Field(default=None, ge=1, le=365)
    # Sin valor: activada solo en local.
    demo_enabled: bool | None = None
    cors_origins: str = f"http://localhost:5173 {_NATIVE_ORIGINS}"
    # Carpeta con el cliente web compilado. Si existe, la API lo sirve.
    web_dist: str = ""
    # Dirección con la que se llega desde fuera, para los enlaces que se copian
    # (calendario, informes compartidos). Sin valor, la de cada petición.
    public_url: str = ""

    # ── Microsoft Entra ID ────────────────────────────────────────────
    azure_tenant_id: str = ""
    azure_api_client_id: str = ""
    # Con qué demuestra este servidor quién es. Microsoft pide un certificado en producción:
    # fichero .pem con la clave privada y el certificado, o .pfx. Con los dos, manda él.
    azure_api_certificate: str = ""
    azure_api_certificate_password: str = ""
    azure_api_client_secret: str = ""
    graph_scopes: str = "https://graph.microsoft.com/Sites.Selected"

    # ── Recuperación y modelo ─────────────────────────────────────────
    retrieval_provider: Literal["local", "m365"] = "local"
    # local = motor determinista incluido, no llama a ningún servicio.
    # "fake" se mantiene como sinónimo de "local" por compatibilidad.
    llm_provider: Literal["local", "fake", "anthropic", "openai", "azure_openai"] = "local"
    llm_api_key: str = ""
    llm_base_url: str = ""
    # El identificador del modelo es configuración, nunca un literal en el
    # código (ADR-010). Vacío = se elige de la lista que publica el proveedor.
    llm_model_synthesis: str = ""

    # ── Base de datos ─────────────────────────────────────────────────
    # SQLite permite arrancar sin Docker. En servidor, PostgreSQL (compose.yaml).
    database_url: str = "sqlite+aiosqlite:///./data/atalaya.db"

    # ── Calendario ────────────────────────────────────────────────────
    timezone: str = "Europe/Madrid"

    # ── Retención y límites ───────────────────────────────────────────
    audit_retention_days: int = 365
    conversation_retention_days: int = 90
    chunk_retention_days: int = 180
    # Avisos de la bandeja y registro de ejecuciones de las rutinas.
    notice_retention_days: int = 90
    max_evidence_per_answer: int = Field(default=12, ge=1, le=50)

    # Si la proporción de filas en cuarentena supera este umbral, el Health
    # del proyecto pasa a UNKNOWN en lugar de calcularse con datos dudosos.
    quarantine_ratio_unknown: float = Field(default=0.20, ge=0.0, le=1.0)

    @property
    def effective_auth_provider(self) -> Literal["local", "entra"]:
        if self.auth_provider is not None:
            return self.auth_provider
        return "local" if self.app_env is AppEnv.LOCAL else "entra"

    @property
    def uses_entra(self) -> bool:
        return self.effective_auth_provider == "entra"

    @property
    def session_days(self) -> int:
        return self.session_ttl_days or (7 if self.uses_entra else 30)

    @property
    def is_demo_enabled(self) -> bool:
        return self.app_env is AppEnv.LOCAL if self.demo_enabled is None else self.demo_enabled

    @property
    def uses_language_model(self) -> bool:
        return self.llm_provider not in ("local", "fake")

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.rstrip("/") for o in self.cors_origins.split() if o]

    @property
    def graph_scope_list(self) -> list[str]:
        return [s for s in self.graph_scopes.split() if s]

    @property
    def entra_authority(self) -> str:
        return f"https://login.microsoftonline.com/{self.azure_tenant_id}"

    @property
    def api_audience(self) -> str:
        return f"api://{self.azure_api_client_id}"

    @property
    def microsoft_configured(self) -> bool:
        """True si hay credenciales suficientes para hablar con Entra ID/Graph."""
        return bool(self.azure_tenant_id and self.azure_api_client_id)

    @field_validator("public_url")
    @classmethod
    def _plain_origin(cls, v: str) -> str:
        v = v.strip().rstrip("/")
        if v and not v.startswith(("https://", "http://")):
            raise ValueError("PUBLIC_URL es una dirección completa: https://proyectos.ejemplo.com")
        return v

    @field_validator("graph_scopes")
    @classmethod
    def _reject_broad_scopes_with_selected(cls, v: str) -> str:
        """Impide combinar Sites.Selected con ámbitos amplios.

        Files.Read.All o Sites.Read.All anulan el efecto restrictivo de
        Sites.Selected: los permisos de Graph son aditivos y prevalece el más
        permisivo (docs/04, aviso crítico). Configurar ambos a la vez es casi
        siempre un error, y silencioso, así que se rechaza al arrancar.
        """
        scopes = {s.rsplit("/", 1)[-1] for s in v.split() if s}
        broad = {"Files.Read.All", "Sites.Read.All", "Files.ReadWrite.All", "Sites.ReadWrite.All"}
        if "Sites.Selected" in scopes and (offenders := scopes & broad):
            raise ValueError(
                "Sites.Selected pierde su efecto restrictivo si se concede también "
                f"{sorted(offenders)}. Elige una de las dos opciones de docs/04 §2, no ambas."
            )
        return v

    def validate_runtime(self) -> None:
        """Comprobaciones que cruzan varios campos. Se llama al arrancar."""
        if self.log_document_content and self.app_env is not AppEnv.LOCAL:
            raise ValueError(
                "LOG_DOCUMENT_CONTENT=true solo se admite en APP_ENV=local. "
                "Registrar contenido de documentos corporativos fuera de local "
                "es una fuga de datos (docs/04 §4)."
            )
        if self.uses_entra:
            self._validate_entra()
        if self.retrieval_provider == "m365":
            raise ValueError(
                "RETRIEVAL_PROVIDER=m365 todavía no está disponible. Los documentos se suben "
                "a cada proyecto y se buscan aquí: usa RETRIEVAL_PROVIDER=local."
            )
        if self.uses_language_model and not self.llm_api_key:
            raise ValueError(
                f"LLM_PROVIDER={self.llm_provider} exige LLM_API_KEY. Sin clave, usa "
                "LLM_PROVIDER=local."
            )
        if self.llm_provider == "azure_openai" and not self.llm_base_url:
            raise ValueError("LLM_PROVIDER=azure_openai exige LLM_BASE_URL.")
        if self.llm_provider in ("openai", "azure_openai") and not self.llm_model_synthesis:
            # Con Azure es el nombre del despliegue, que solo conoce quien lo creó.
            raise ValueError(f"LLM_PROVIDER={self.llm_provider} exige LLM_MODEL_SYNTHESIS.")

    def _validate_entra(self) -> None:
        if not self.microsoft_configured:
            raise ValueError(
                "Faltan AZURE_TENANT_ID / AZURE_API_CLIENT_ID fuera de local. Para usar "
                "cuentas propias en un servidor, declara AUTH_PROVIDER=local."
            )
        if self.azure_tenant_id.lower() in ("common", "organizations", "consumers"):
            raise ValueError(
                "AZURE_TENANT_ID tiene que ser el de tu organización: con "
                f"«{self.azure_tenant_id}» podría entrar gente de cualquier otra."
            )
        if not (self.azure_api_certificate or self.azure_api_client_secret):
            raise ValueError(
                "AUTH_PROVIDER=entra exige AZURE_API_CERTIFICATE, o AZURE_API_CLIENT_SECRET."
            )
        if not self.public_url:
            raise ValueError(
                "AUTH_PROVIDER=entra exige PUBLIC_URL: es la dirección a la que Microsoft "
                "devuelve a la persona, y tiene que estar dada de alta en Entra ID."
            )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    settings = Settings()
    settings.validate_runtime()
    return settings
