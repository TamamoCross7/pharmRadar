import asyncio
import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = frozenset({429, 500, 502, 503, 504})


async def request_json_with_retry(
    client: httpx.AsyncClient,
    url: str,
    *,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    semaphore: asyncio.Semaphore | None = None,
    max_retries: int = 4,
    backoff_base: float = 1.0,
) -> dict[str, Any]:
    """GET a JSON document with bounded concurrency and exponential backoff.

    Retries on transport errors, HTTP 429 and 5xx. Other 4xx responses raise
    immediately because retrying a bad request can never succeed.
    """
    gate = semaphore or asyncio.Semaphore(1)
    last_error: Exception | None = None

    for attempt in range(max_retries + 1):
        try:
            async with gate:
                response = await client.get(url, params=params, headers=headers)
            if response.status_code in RETRYABLE_STATUS_CODES:
                raise httpx.HTTPStatusError(
                    f"retryable status {response.status_code}",
                    request=response.request,
                    response=response,
                )
            response.raise_for_status()
            return response.json()
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code not in RETRYABLE_STATUS_CODES:
                raise
            last_error = exc
        except httpx.TransportError as exc:
            last_error = exc

        if attempt < max_retries:
            delay = backoff_base * (2**attempt)
            logger.warning("Request failed (%s); retry %d in %.1fs", last_error, attempt + 1, delay)
            await asyncio.sleep(delay)

    assert last_error is not None
    raise last_error
