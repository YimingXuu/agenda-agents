"""LLM client setup: Azure AI Foundry "v1" endpoint, classic Azure OpenAI, or standard OpenAI."""
from __future__ import annotations

from .config import Config


def _v1_base_url(endpoint: str) -> str:
    """'https://x.services.ai.azure.com/openai/v1/responses' -> 'https://x.services.ai.azure.com/openai/v1/'"""
    ep = endpoint.strip().rstrip("/")
    for tail in ("/responses", "/chat/completions"):
        if ep.endswith(tail):
            ep = ep[: -len(tail)]
    return ep.rstrip("/") + "/"


def make_client(cfg: Config):
    """Async OpenAI-compatible client used by the agents and the vision tool."""
    if cfg.use_azure:
        if "/openai/v1" in cfg.azure_endpoint:          # Foundry v1 endpoint (lecture setup)
            from openai import AsyncOpenAI
            return AsyncOpenAI(api_key=cfg.azure_api_key, base_url=_v1_base_url(cfg.azure_endpoint))
        from openai import AsyncAzureOpenAI             # classic https://x.openai.azure.com
        return AsyncAzureOpenAI(api_key=cfg.azure_api_key, azure_endpoint=cfg.azure_endpoint,
                                api_version=cfg.azure_api_version)
    from openai import AsyncOpenAI
    return AsyncOpenAI()


def configure_sdk(cfg: Config) -> None:
    """Point the Agents SDK at Azure when configured (tracing off: it needs a plain OpenAI key)."""
    if not cfg.use_azure:
        return
    from agents import set_default_openai_api, set_default_openai_client, set_tracing_disabled
    set_default_openai_client(make_client(cfg), use_for_tracing=False)
    set_default_openai_api("responses" if "/openai/v1" in cfg.azure_endpoint else "chat_completions")
    set_tracing_disabled(True)
