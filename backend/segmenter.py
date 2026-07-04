"""Stateful sentence-boundary detector for streamed Vietnamese text.

Feed text deltas as they arrive from the LLM; get back complete sentences as
soon as they can be confidently identified, so each can be dispatched to TTS
without waiting for the rest of the reply. Regex-based, not a linguistically
perfect Vietnamese sentence splitter — see ARCHITECTURE.md "Known gotchas".
"""

import re

_ABBREVIATIONS = {
    "ts", "bs", "th.s", "gs", "pgs", "ths",
    "tp", "q", "p",
    "vd", "vv",
    "mr", "mrs", "ms", "dr", "prof",
}

_LIST_MARKER_RE = re.compile(r"(^|\n)\s*(\d{1,2}[.)]|[a-zA-Z][.)]|[-*•])\s*$")
_ELLIPSIS_RE = re.compile(r"\.{2,}|…")
_DECIMAL_RE = re.compile(r"\d[.,]\d")
_SENT_END_RE = re.compile(r"([.!?…]+)(\s+|$)")


class SentenceSegmenter:
    def __init__(self, min_chars: int = 2, max_buffer_chars: int = 400):
        self._buf = ""
        self.min_chars = min_chars
        self.max_buffer_chars = max_buffer_chars

    def feed(self, delta: str) -> list[str]:
        self._buf += delta
        out = []
        while True:
            sentence, rest = self._try_split(self._buf)
            if sentence is None:
                break
            out.append(sentence)
            self._buf = rest

        if len(self._buf) > self.max_buffer_chars:
            cut = self._buf.rfind(" ", 0, self.max_buffer_chars)
            cut = cut if cut > 0 else self.max_buffer_chars
            out.append(self._buf[:cut].strip())
            self._buf = self._buf[cut:].lstrip()
        return out

    def flush(self) -> list[str]:
        tail = self._buf.strip()
        self._buf = ""
        return [tail] if tail else []

    def _try_split(self, buf: str):
        for m in _SENT_END_RE.finditer(buf):
            end_idx = m.end()
            punct_start = m.start()

            if _DECIMAL_RE.match(buf, max(0, punct_start - 1)):
                continue
            if m.group(1) == "." and self._is_abbreviation(buf, punct_start):
                continue
            if _LIST_MARKER_RE.search(buf[:end_idx]):
                continue

            candidate = buf[:end_idx].strip()
            if len(candidate) < self.min_chars:
                continue
            if _ELLIPSIS_RE.fullmatch(m.group(1)) and len(candidate) < 8:
                continue

            return candidate, buf[end_idx:]
        return None, buf

    @staticmethod
    def _is_abbreviation(buf: str, punct_idx: int) -> bool:
        word_start = punct_idx
        while word_start > 0 and buf[word_start - 1].isalnum():
            word_start -= 1
        word = buf[word_start:punct_idx].lower()
        return word in _ABBREVIATIONS
