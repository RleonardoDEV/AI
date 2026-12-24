"""Construcción del cliente de lenguaje según la configuración."""

from __future__ import annotations

from app.config import Settings
from app.llm.base import LLMClient


def build_llm(settings: Settings) -> LLMClient | None:
    """None = sin proveedor: responde el motor local incluido."""
    match settings.llm_provider:
        case "anthropic":
            # Solo se importa si se usa: es una dependencia opcional.
            from app.llm.claude import ClaudeClient

            return ClaudeClient(
                settings.llm_api_key,
                model=settings.llm_model_synthesis,
                base_url=settings.llm_base_url,
            )
        case "openai" | "azure_openai":
            from app.llm.openai_chat import OpenAIChatClient

            return OpenAIChatClient(
                settings.llm_api_key,
                model=settings.llm_model_synthesis,
                base_url=settings.llm_base_url,
                is_azure=settings.llm_provider == "azure_openai",
            )
        case _:
            return None
