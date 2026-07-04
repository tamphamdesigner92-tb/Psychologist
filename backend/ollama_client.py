"""Thin async streaming client for Ollama's /api/chat."""

import json
from collections.abc import AsyncIterator

import httpx

from . import config


async def stream_chat(messages: list[dict], num_ctx: int = config.NUM_CTX) -> AsyncIterator[str]:
    """Yield content deltas from Ollama. Reasoning ("thinking") is disabled via
    think:false, so only spoken-reply content is ever streamed here."""
    payload = {
        "model": config.MODEL_NAME,
        "messages": messages,
        "stream": True,
        "think": False,
        "keep_alive": config.KEEP_ALIVE,
        "options": {
            "num_ctx": num_ctx,
            "temperature": 0.7,
            "num_predict": 400,
        },
    }
    async with httpx.AsyncClient(timeout=None) as client:
        async with client.stream("POST", f"{config.OLLAMA_URL}/api/chat", json=payload) as resp:
            resp.raise_for_status()
            async for line in resp.aiter_lines():
                if not line:
                    continue
                chunk = json.loads(line)
                content = chunk.get("message", {}).get("content", "")
                if content:
                    yield content
                if chunk.get("done"):
                    return
