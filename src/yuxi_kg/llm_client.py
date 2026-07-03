from __future__ import annotations

import os
from typing import Any


class LLMClient:
    def __init__(self, *, model: str, timeout: float, model_params: dict[str, Any] | None = None):
        self.model = model
        self.timeout = timeout
        self.model_params = model_params or {}
        try:
            from openai import AsyncOpenAI
        except ImportError as exc:
            raise RuntimeError("Install project dependencies to use the LLM extractor") from exc
        self.client = AsyncOpenAI(
            api_key=os.getenv("OPENAI_API_KEY"),
            base_url=os.getenv("OPENAI_BASE_URL") or None,
            timeout=timeout,
        )

    async def call(self, prompt: str) -> str:
        response = await self.client.chat.completions.create(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            stream=False,
            **self.model_params,
        )
        return response.choices[0].message.content or ""
