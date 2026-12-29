"""Streamed reply text → speakable chunks (B7). TTS starts on the first sentence instead of the whole reply.

* Boundaries: . ! ? । followed by whitespace/end (so "2.5 kcal" is never split), or a newline.
* The FIRST chunk may end at a comma once it is ≥ FIRST_MIN chars — first audio sooner.
* Chunks longer than MAX_CHARS are split at the last comma/space (Bulbul accepts 2,500 chars/msg; short
  chunks keep barge-in responsive).
* Markdown/emoji noise is stripped before speaking (the model is told not to use it, but be safe).
"""
from __future__ import annotations

import re

FIRST_MIN = 40
MAX_CHARS = 240
_END = re.compile(r"([.!?।]+)(?=\s|$)|\n+")
_MD = re.compile(r"(\*\*|__|`+|^#+\s*|^\s*[-*•]\s+)", re.M)
_EMOJI = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF]")


def clean(text: str) -> str:
    t = _EMOJI.sub("", _MD.sub("", text or ""))
    return re.sub(r"\s+", " ", t).strip()


class SentenceChunker:
    def __init__(self):
        self.buf = ""
        self.emitted = 0

    def _split_long(self, s: str) -> list[str]:
        out = []
        while len(s) > MAX_CHARS:
            cut = max(s.rfind(",", 0, MAX_CHARS), s.rfind(" ", 0, MAX_CHARS))
            cut = cut if cut > 20 else MAX_CHARS
            out.append(s[:cut + 1].strip())
            s = s[cut + 1:]
        return out + ([s.strip()] if s.strip() else [])

    def feed(self, text: str) -> list[str]:
        self.buf += text or ""
        out: list[str] = []
        while True:
            m = _END.search(self.buf)
            if m:
                piece, self.buf = self.buf[:m.end()], self.buf[m.end():]
                piece = clean(piece)
                if piece:
                    out += self._split_long(piece)
                continue
            if self.emitted == 0 and not out and len(self.buf) >= FIRST_MIN and "," in self.buf[FIRST_MIN // 2:]:
                cut = self.buf.rfind(",")
                piece, self.buf = clean(self.buf[:cut + 1]), self.buf[cut + 1:]
                if piece:
                    out.append(piece)
                continue
            if len(self.buf) > MAX_CHARS * 2:
                parts = self._split_long(clean(self.buf))
                out += parts[:-1]
                self.buf = parts[-1] if parts else ""
            break
        self.emitted += len(out)
        return out

    def flush(self) -> list[str]:
        rest, self.buf = clean(self.buf), ""
        out = self._split_long(rest) if rest else []
        self.emitted += len(out)
        return out
