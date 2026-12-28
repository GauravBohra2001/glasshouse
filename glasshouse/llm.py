"""The only file in the repo that calls a model. Azure OpenAI through the openai SDK.

Notes that cost time if missed: max_completion_tokens, not max_tokens; model= takes the deployment
name; the SDK builds its own path from azure_endpoint. The key is read here, passed to the client,
and never logged or returned.
"""

from __future__ import annotations

import logging
import os
from typing import Any

from dotenv import load_dotenv
from openai import AzureOpenAI

from glasshouse import config

log = logging.getLogger(__name__)

ENV_VARS = ("AZURE_OPENAI_ENDPOINT", "AZURE_OPENAI_API_KEY", "AZURE_OPENAI_DEPLOYMENT", "AZURE_OPENAI_API_VERSION")
TIMEOUT_S = 20.0
MAX_RETRIES = 1
MAX_COMPLETION_TOKENS = 4096


def configured() -> bool:
    """True only if every Azure variable is set and non-blank."""
    load_dotenv(config.REPO_ROOT / ".env")
    return all(os.environ.get(v, "").strip() for v in ENV_VARS)


def deployment() -> str:
    return os.environ.get("AZURE_OPENAI_DEPLOYMENT", "")


def complete(system: str, user: str, schema: dict[str, Any]) -> str:
    """One structured-output completion. Raises openai.OpenAIError on timeout or API failure."""
    client = AzureOpenAI(
        api_version=os.environ["AZURE_OPENAI_API_VERSION"],
        azure_endpoint=os.environ["AZURE_OPENAI_ENDPOINT"],
        api_key=os.environ["AZURE_OPENAI_API_KEY"],
        timeout=TIMEOUT_S,
        max_retries=MAX_RETRIES,
    )
    resp = client.chat.completions.create(
        model=deployment(),
        messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
        max_completion_tokens=MAX_COMPLETION_TOKENS,
        response_format={"type": "json_schema", "json_schema": {"name": "glasshouse_proposal", "strict": True,
                                                                "schema": schema}},
    )
    log.info("model %s replied, %s completion tokens", deployment(), getattr(resp.usage, "completion_tokens", "?"))
    return resp.choices[0].message.content or ""
