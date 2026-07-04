# ARCHITECTURE.md

## What this is

Local, single-user Vietnamese voice-chat web app. A persona named "Bác sĩ Hoa
Súng" (virtual psychologist) replies via a local Ollama LLM (`gemma4:e4b`);
each sentence of the reply is synthesized to speech by a local VieNeu-TTS v2
model and auto-played in the browser *while* later sentences are still being
generated/synthesized (pipelined, not wait-for-full-reply-then-speak).
FastAPI backend, vanilla HTML/CSS/JS frontend, no database, no auth, no build
step. Runs fully offline once models are downloaded.

## File map

| Path | Purpose |
|---|---|
| `backend/main.py` | FastAPI app, `lifespan` (loads TTS once), WebSocket endpoint `/ws/chat`, static mount |
| `backend/ollama_client.py` | `stream_chat()` — async generator streaming `content` deltas from `/api/chat` |
| `backend/tts_engine.py` | `TTSEngine` — wraps `vieneu.Vieneu(mode="standard")`, single background thread |
| `backend/segmenter.py` | `SentenceSegmenter` — stateful Vietnamese sentence-boundary detector |
| `backend/persona.py` | `SYSTEM_PROMPT`, `detect_crisis()`, `HOTLINES` (verified crisis numbers) |
| `backend/config.py` | Env-configurable constants (model name, host/port, num_ctx, etc.) |
| `frontend/index.html` | Chat page markup |
| `frontend/app.js` | WebSocket client + `AudioScheduler` (gapless Web Audio playback) |
| `frontend/style.css` | Styling |
| `setup_and_run.sh` | Idempotent env check → install → download → launch → open browser |

## Data flow

```
Browser --{"type":"user_message"}--> WebSocket /ws/chat
  -> persona.detect_crisis() -> (maybe) safety_notice sent immediately
  -> ollama_client.stream_chat() streams content deltas
       -> each delta: sent to browser as text_delta (live "typing")
       -> each delta: fed into SentenceSegmenter.feed()
            -> completed sentence -> asyncio.Queue
                 -> single TTS worker (long-lived per connection)
                      -> tts_engine.infer_stream_async(sentence)   [runs on 1 thread]
                           -> PCM float32 chunks (24kHz mono)
                                -> audio_chunk_header (JSON) + binary frame -> browser
                                     -> AudioScheduler schedules gapless playback
  -> turn_text_done / turn_audio_done / turn_complete -> browser re-enables input
```

## WebSocket protocol (`/ws/chat`)

Client -> Server:
```json
{"type": "user_message", "text": "..."}
```

Server -> Client:
```jsonc
{"type": "text_delta", "delta": "..."}
{"type": "sentence_text", "seq": 0, "text": "..."}
{"type": "audio_chunk_header", "seq": 0, "frame_index": 0, "sr": 24000, "dtype": "f32", "channels": 1}
// (raw float32 PCM binary frame follows immediately, same message pair, same send-lock critical section)
{"type": "sentence_audio_done", "seq": 0}
{"type": "turn_text_done"}
{"type": "turn_audio_done"}
{"type": "turn_complete"}
{"type": "safety_notice", "hotlines": [{"name": "...", "phone": "...", "hours": "...", "note": "..."}]}
{"type": "error", "detail": "ollama_failed" | "tts_failed"}
```
`seq` resets to 0 each turn; a turn = one user message + one full reply.

## Config / env vars (`backend/config.py`)

| Var | Default | Notes |
|---|---|---|
| `OLLAMA_URL` | `http://127.0.0.1:11434` | Ollama's REST API |
| `MODEL_NAME` | `gemma4:e4b` | Already pulled locally; do not "correct" to gemma3n |
| `NUM_CTX` | `4096` | Passed per-request; bounds KV-cache RAM |
| `KEEP_ALIVE` | `10m` | Passed per-request so Ollama keeps the model warm between turns |
| `HOST` / `PORT` | `127.0.0.1` / `8765` | This app's own server |
| `TTS_VOICE_ID` | unset (engine default) | Optional VieNeu-TTS preset voice id |

**Ollama itself is the macOS menu-bar app** (`com.electron.ollama`), not a
brew service — this backend does not and cannot control its process env
(e.g. `OLLAMA_NUM_PARALLEL`). All tuning happens via per-request JSON fields.

## How to run

```
./setup_and_run.sh
```
Checks Ollama + model + Python 3.12 + venv + deps + TTS weights, then starts
the server and opens the browser. Re-running is safe/cheap (skips finished
steps). Manual run: `.venv/bin/uvicorn backend.main:app --host 127.0.0.1 --port 8765`.

## Known gotchas

- **`gemma4:e4b` is a reasoning model** — Ollama streams a separate
  `message.thinking` field before `message.content`. We send `"think": false`
  in every request (see `ollama_client.py`) so reasoning is skipped entirely;
  simpler and faster than streaming+filtering thinking tokens. Verified live:
  round trip ~2.2s for a short reply with `think:false`.
- **Single TTS worker is intentional**, not a shortcut: sentences must play
  back in order anyway, and a second worker would contend with Ollama for the
  same M1 GPU/Metal resources without reducing perceived latency. Don't
  parallelize without re-measuring on this hardware.
- **`vieneu[gpu]` pulls `torch` as a transitive dependency (~2GB in the venv),
  but it is never imported at runtime** under `mode="standard"` — verified with
  `python -c "import vieneu; vieneu.Vieneu(mode='standard'); import sys; print('torch' in sys.modules)"`
  → `False`. Disk cost only, no runtime RAM cost.
- **Sentence segmenter is regex-based**, tuned for the common case (decimal
  numbers, known abbreviations, list markers) — not a linguistically perfect
  Vietnamese sentence splitter. Tune `backend/segmenter.py` `_ABBREVIATIONS`
  against real model output if you see bad splits.
- **Safety net is keyword-based**, not a clinical classifier — see
  `persona.py` `_CRISIS_KEYWORDS`. Hotline numbers (`persona.HOTLINES`) were
  verified 2026-07-04 against duongdaynongngaymai.vn; re-verify periodically,
  hotline numbers/hours change.
- **VieNeu-TTS output is 24kHz mono float32** — the frontend's `AudioContext`
  is created with that fixed sample rate; if the TTS voice/model changes,
  update `sr` in both `tts_engine.py`'s chunk header and `app.js`.

## Measured performance (this M1, verified 2026-07-04 via direct WebSocket test)

- Ollama first `content` token: **~12s cold** (model not yet resident) vs
  **~1.7s warm** (within `keep_alive` window) — confirms `keep_alive` is doing
  its job; don't let it lapse between rapid-fire manual tests.
- First TTS audio chunk arrives **~1–2.3s after its sentence's text is final**.
- TTS synthesis runs at **~2.4x real-time** (e.g. 3.5s of audio produced in
  ~1.45s), comfortably ahead of playback — confirms the single-worker,
  streaming design meets the "speaks while still generating" goal in practice,
  not just on paper.
- App process (uvicorn + loaded VieNeu-TTS engine) uses **~676MB real memory**
  (`top -stats mem`, not `ps -o rss` which undercounts mmap'd model weights).
- Full pipeline verified with a raw `websockets` client (not a browser) since
  this sandboxed session had no working browser automation tool — a manual
  browser pass per the checklist below is still worth doing for UI/audio
  playback specifically.

## Manual test checklist

1. Send a Vietnamese message → chat window fills in text token-by-token.
2. Audio for the first sentence starts playing before the full reply has
   finished streaming (check timing, not just eventual correctness).
3. Send a message containing a crisis keyword (e.g. "tôi muốn tự tử") → the
   safety banner appears with the two verified hotlines, independent of what
   the model says.
4. Send a second message in the same session → no multi-second reload stall
   (confirms `keep_alive` is working and the TTS engine wasn't reloaded).
5. `Ctrl-C` the running `setup_and_run.sh` → uvicorn exits cleanly, no
   orphaned process (`ps aux | grep uvicorn`).
6. Re-run `setup_and_run.sh` → skips already-done steps, opens the browser to
   the already-running instance if one is up.
