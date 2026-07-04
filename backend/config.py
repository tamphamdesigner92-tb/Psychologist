import os

OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
MODEL_NAME = os.environ.get("MODEL_NAME", "gemma4:e4b")
NUM_CTX = int(os.environ.get("NUM_CTX", "4096"))
KEEP_ALIVE = os.environ.get("KEEP_ALIVE", "10m")

HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8765"))

# VieNeu-TTS voice id used for the persona. None = engine default voice.
TTS_VOICE_ID = os.environ.get("TTS_VOICE_ID") or None
