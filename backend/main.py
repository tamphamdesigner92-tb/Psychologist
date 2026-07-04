"""FastAPI app: serves the chat frontend and pipelines Ollama text streaming
into VieNeu-TTS speech synthesis, sentence by sentence, over one WebSocket."""

import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.staticfiles import StaticFiles

from . import ollama_client, persona
from .segmenter import SentenceSegmenter
from .tts_engine import TTSEngine

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("hoa_sung.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.tts = TTSEngine()
    yield
    app.state.tts.close()


app = FastAPI(lifespan=lifespan)


@app.websocket("/ws/chat")
async def chat_ws(ws: WebSocket):
    await ws.accept()
    tts: TTSEngine = ws.app.state.tts
    send_lock = asyncio.Lock()
    messages: list[dict] = [{"role": "system", "content": persona.SYSTEM_PROMPT}]
    sentence_queue: asyncio.Queue = asyncio.Queue()

    async def safe_send_json(payload: dict):
        async with send_lock:
            await ws.send_json(payload)

    async def send_audio_chunk(seq: int, frame_index: int, chunk):
        async with send_lock:
            await ws.send_json({
                "type": "audio_chunk_header",
                "seq": seq,
                "frame_index": frame_index,
                "sr": 24000,
                "dtype": "f32",
                "channels": 1,
            })
            await ws.send_bytes(chunk.astype("float32").tobytes())

    async def tts_worker():
        seq = 0
        while True:
            sentence = await sentence_queue.get()
            try:
                if sentence is None:
                    await safe_send_json({"type": "turn_audio_done"})
                    continue
                await safe_send_json({"type": "sentence_text", "seq": seq, "text": sentence})
                try:
                    frame_index = 0
                    async for chunk in tts.infer_stream_async(sentence):
                        await send_audio_chunk(seq, frame_index, chunk)
                        frame_index += 1
                except Exception:
                    logger.exception("TTS synthesis failed for seq=%d", seq)
                    await safe_send_json({"type": "error", "detail": "tts_failed"})
                await safe_send_json({"type": "sentence_audio_done", "seq": seq})
                seq += 1
            finally:
                sentence_queue.task_done()

    worker_task = asyncio.create_task(tts_worker())

    try:
        while True:
            raw = await ws.receive_json()
            if raw.get("type") != "user_message":
                continue
            user_text = (raw.get("text") or "").strip()
            if not user_text:
                continue

            is_crisis = persona.detect_crisis(user_text)
            if is_crisis:
                await safe_send_json({"type": "safety_notice", "hotlines": persona.HOTLINES})

            turn_messages = list(messages)
            turn_messages.append({"role": "user", "content": user_text})
            if is_crisis:
                turn_messages.append({"role": "system", "content": persona.CRISIS_SYSTEM_NUDGE})

            segmenter = SentenceSegmenter()
            full_reply: list[str] = []
            try:
                async for delta in ollama_client.stream_chat(turn_messages):
                    full_reply.append(delta)
                    await safe_send_json({"type": "text_delta", "delta": delta})
                    for sentence in segmenter.feed(delta):
                        await sentence_queue.put(sentence)
            except Exception:
                logger.exception("Ollama streaming failed")
                await safe_send_json({"type": "error", "detail": "ollama_failed"})

            for sentence in segmenter.flush():
                await sentence_queue.put(sentence)
            await safe_send_json({"type": "turn_text_done"})
            await sentence_queue.put(None)

            # Drain this turn's audio before accepting the next message, keeping
            # per-turn sequence numbering and history bookkeeping simple.
            await sentence_queue.join()
            await safe_send_json({"type": "turn_complete"})

            messages.append({"role": "user", "content": user_text})
            messages.append({"role": "assistant", "content": "".join(full_reply)})
    except WebSocketDisconnect:
        pass
    finally:
        worker_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await worker_task


_frontend_dir = Path(__file__).resolve().parent.parent / "frontend"
app.mount("/", StaticFiles(directory=_frontend_dir, html=True), name="frontend")
