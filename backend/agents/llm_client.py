"""Shared local Ollama (qwen3:8b) HTTP client with no-think mode & keep_alive."""

from __future__ import annotations

import re
import requests

from backend.config import OLLAMA_BASE_URL, OLLAMA_MODEL


def _strip_thinking(text: str) -> str:
    """Strip any residual <think>...</think> blocks before returning to customers."""
    cleaned = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL | re.IGNORECASE)
    return cleaned.strip()


def invoke_llm(system_prompt: str, user_prompt: str, timeout_sec: int = 35) -> str:
    """Call local Ollama /api/chat with think=False, /no_think, and keep_alive=30m."""
    resp = requests.post(
        f"{OLLAMA_BASE_URL.rstrip('/')}/api/chat",
        json={
            "model": OLLAMA_MODEL,
            "messages": [
                {"role": "system", "content": f"/no_think\n{system_prompt}"},
                {"role": "user", "content": f"/no_think\n{user_prompt}"},
            ],
            "stream": False,
            "think": False,
            "keep_alive": "30m",
            "options": {
                "temperature": 0.1,
                "num_predict": 480,
                "num_ctx": 4096,
            },
        },
        timeout=timeout_sec,
    )
    resp.raise_for_status()
    data = resp.json()
    content = (data.get("message") or {}).get("content", "")
    return _strip_thinking(str(content))
