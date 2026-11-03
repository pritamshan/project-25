"""OpenRouter client. The only module that builds a request to the provider."""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from .config import OPENROUTER_API_URL, OPENROUTER_KEY_URL, REQUEST_TIMEOUT


class ProviderError(Exception):
    """OpenRouter could not confirm what a run needs before it starts."""


@dataclass
class Reply:
    """The outcome of one request. `error` is None when there is usable content."""

    content: str = ""
    error: str | None = None
    retryable: bool = False
    retry_after: float = 0.0
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    cost: float | None = None


def make_client(transport: httpx.AsyncBaseTransport, api_key: str = "") -> httpx.AsyncClient:
    """The transport is required, so nothing reaches the network unless the caller chose it."""
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    return httpx.AsyncClient(transport=transport, headers=headers, timeout=REQUEST_TIMEOUT,
                             trust_env=False)


async def free_requests_left(client: httpx.AsyncClient) -> int:
    """How many free-model requests OpenRouter still allows the key's account this UTC day."""
    try:
        response = await client.get(OPENROUTER_KEY_URL)
    except httpx.HTTPError as exc:
        raise ProviderError(f"could not reach OpenRouter: {exc!r}") from exc
    if response.status_code != 200:
        raise ProviderError(f"OpenRouter refused the key check: HTTP {response.status_code}: "
                            f"{response.text[:200]}")
    try:
        return int(response.json()["data"]["free_model_daily_requests"]["remaining"])
    except (ValueError, KeyError, TypeError) as exc:
        raise ProviderError("OpenRouter did not report today's free-model allowance") from exc


async def query_model(client: httpx.AsyncClient, model: str, prompt: str) -> Reply:
    """Send one prompt. Provider problems are reported in the Reply, not raised.

    No response_format: the free Nemotron endpoint does not list it as supported, and its page
    says an unsupported parameter is a 400. JSON faults are handled by the parser instead.
    """
    payload = {"model": model, "messages": [{"role": "user", "content": prompt}]}
    try:
        response = await client.post(OPENROUTER_API_URL, json=payload)
    except httpx.TimeoutException:
        return Reply(error="the request timed out", retryable=True)
    except httpx.HTTPError as exc:
        return Reply(error=f"network error: {exc}", retryable=True)
