"""Embeddings (OpenAI text-embedding-3-large, shortened to `dimensions`)."""

from collections.abc import Sequence
from typing import Protocol


class Embedder(Protocol):
    dimensions: int

    async def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


class OpenAIEmbedder:
    def __init__(self, model: str, dimensions: int, api_key: str, batch_size: int = 64) -> None:
        from openai import AsyncOpenAI

        self.client = AsyncOpenAI(api_key=api_key, max_retries=3, timeout=60)
        self.model = model
        self.dimensions = dimensions
        self.batch_size = batch_size

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            batch = [t[:24000] for t in texts[i : i + self.batch_size]]  # stay under 8k tokens
            resp = await self.client.embeddings.create(
                model=self.model, input=batch, dimensions=self.dimensions
            )
            out.extend(d.embedding for d in sorted(resp.data, key=lambda d: d.index))
        return out


def build_embedder() -> OpenAIEmbedder:
    from app.config import get_settings

    s = get_settings()
    if s.openai_api_key is None:
        raise RuntimeError("OPENAI_API_KEY is required for embeddings")
    return OpenAIEmbedder(
        s.openai_embedding_model, s.embedding_dimensions, s.openai_api_key.get_secret_value()
    )
