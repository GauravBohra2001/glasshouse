"""The only file in the repo that calls a model. Azure OpenAI, through Pydantic AI and the openai SDK.

Notes that cost time if missed: the token limit goes out as max_completion_tokens (Pydantic AI does this
for Azure, see pydantic_ai/models/openai/_chat_model.py, the profile flag supports_max_completion_tokens);
model= takes the deployment name; the SDK builds its own path from azure_endpoint. The key is read here,
handed to the client, and never logged or returned.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from dotenv import load_dotenv
from openai import AsyncAzureOpenAI
from pydantic_ai import Agent
from pydantic_ai.models import Model
from pydantic_ai.models.openai import OpenAIChatModel
from pydantic_ai.providers.azure import AzureProvider
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import UsageLimits

from glasshouse import config

log = logging.getLogger(__name__)

ENV_VARS = ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_DEPLOYMENT", "AZURE_OPENAI_API_VERSION")
TIMEOUT_S = 20.0  # per request
MAX_RETRIES = 1
MAX_COMPLETION_TOKENS = 4096


def configured() -> bool:
    """True only if every Azure variable is set and non-blank."""
    load_dotenv(config.REPO_ROOT / ".env")
    return all(os.environ.get(v, "").strip() for v in ENV_VARS)


def deployment() -> str:
    return os.environ.get("AZURE_OPENAI_DEPLOYMENT", "")


def azure_model() -> Model:
    client = AsyncAzureOpenAI(
        api_version=os.environ["AZURE_OPENAI_API_VERSION"],
        azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
        api_key=os.environ["AZURE_OPENAI_API_KEY"],
        timeout=TIMEOUT_S,
        max_retries=MAX_RETRIES,
    )
    return OpenAIChatModel(deployment(), provider=AzureProvider(openai_client=client))


def run(agent: Agent[Any, Any], model: Model, prompt: str, deps: Any, tokens: int, seconds: float,
        request_limit: int) -> Any:
    """Run the agent loop. The only call site that can reach a model over the network."""
    return agent.run_sync(
        prompt, model=model, deps=deps, timeout=seconds,
        model_settings=ModelSettings(max_tokens=MAX_COMPLETION_TOKENS, timeout=TIMEOUT_S),
        usage_limits=UsageLimits(request_limit=request_limit, total_tokens_limit=tokens),
    )
