"""Voyage AI dense embedding client (voyage-4, 1024-dim)."""

from __future__ import annotations

import os
from typing import Any


class VoyageEmbedder:
    def __init__(
        self,
        model: str = "voyage-4",
        dimension: int = 1024,
        input_type: str = "document",
        api_key: str | None = None,
        client: Any = None,
        batch_size: int = 128,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        self.model = model
        self.dimension = dimension
        self.input_type = input_type
        self._api_key = api_key
        self._client = client
        self.batch_size = max(1, int(batch_size))

    def _get_client(self) -> Any:
        if self._client is None:
            api_key = self._api_key or os.getenv("VOYAGE_API_KEY")
            if not api_key:
                raise RuntimeError("VOYAGE_API_KEY is required when no client is provided.")
            import voyageai

            self._client = voyageai.Client(api_key=api_key)
        return self._client

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        client = self._get_client()
        vectors: list[list[float]] = []
        for i in range(0, len(texts), self.batch_size):
            batch = texts[i : i + self.batch_size]
            res = client.embed(
                batch,
                model=self.model,
                input_type=self.input_type,
                output_dimension=self.dimension,
            )
            vectors.extend(list(v) for v in res.embeddings)
        return vectors

    def embed_text(self, text: str) -> list[float]:
        res = self.embed([text])
        if not res:
            raise RuntimeError("Voyage AI returned an empty embedding response.")
        return res[0]
