"""Wraps vieneu.Vieneu (VieNeu-TTS v2, mode="standard") behind a single
background thread so blocking llama.cpp/onnxruntime calls never block the
FastAPI event loop. Loaded once at process startup; see main.py lifespan."""

import asyncio
import logging
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor

import numpy as np

from . import config

logger = logging.getLogger("hoa_sung.tts")

_STOP = object()


class TTSEngine:
    def __init__(self):
        from vieneu import Vieneu

        logger.info("Loading VieNeu-TTS v2 (mode=standard)...")
        self._tts = Vieneu(mode="standard")
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="tts")
        self._voice = None
        if config.TTS_VOICE_ID:
            self._voice = self._tts.get_preset_voice(config.TTS_VOICE_ID)
        logger.info(
            "VieNeu-TTS v2 ready, %d preset voices available",
            len(self._tts.list_preset_voices()),
        )

    def list_preset_voices(self):
        return self._tts.list_preset_voices()

    async def infer_stream_async(self, text: str) -> AsyncIterator[np.ndarray]:
        loop = asyncio.get_running_loop()
        gen = await loop.run_in_executor(self._executor, self._make_gen, text)
        while True:
            chunk = await loop.run_in_executor(self._executor, self._safe_next, gen)
            if chunk is _STOP:
                return
            yield chunk

    def _make_gen(self, text: str):
        kwargs = {"voice": self._voice} if self._voice else {}
        return self._tts.infer_stream(text, **kwargs)

    @staticmethod
    def _safe_next(gen):
        try:
            return next(gen)
        except StopIteration:
            return _STOP

    def close(self):
        self._executor.shutdown(wait=True)
        self._tts.close()
