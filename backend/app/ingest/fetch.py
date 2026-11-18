import asyncio

import httpx


async def fetch_bytes(
    client: httpx.AsyncClient, url: str, retries: int = 2, base_delay: float = 1.0
) -> bytes:
    """GET with exponential-backoff retries; raises the last httpx error."""
    for attempt in range(retries + 1):
        try:
            resp = await client.get(url)
            resp.raise_for_status()
            return resp.content
        except httpx.HTTPError:
            if attempt == retries:
                raise
            await asyncio.sleep(base_delay * 2**attempt)
    raise AssertionError("unreachable")
