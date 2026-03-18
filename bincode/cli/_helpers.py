"""Shared CLI helpers: console, streaming utilities, etc."""
from __future__ import annotations

import re
import sys
import time

from rich.console import Console

console = Console(soft_wrap=True)


def stream_print(text: str, delay_ms: int = 0) -> None:
    """Print text with optional word-by-word streaming delay."""
    if not text:
        sys.stdout.write("\n")
        sys.stdout.flush()
        return
    if delay_ms <= 0:
        chunk_size = 48
        for idx in range(0, len(text), chunk_size):
            sys.stdout.write(text[idx : idx + chunk_size])
            sys.stdout.flush()
        sys.stdout.write("\n")
        sys.stdout.flush()
        return

    tokens = re.findall(r"\S+\s*|\n", text)
    for token in tokens:
        sys.stdout.write(token)
        sys.stdout.flush()
        time.sleep(max(0, delay_ms) / 1000.0)
    if not text.endswith("\n"):
        sys.stdout.write("\n")
        sys.stdout.flush()


def consume_stream(chunks, delay_ms: int = 0) -> str:
    """Consume an iterable of string chunks, printing as they arrive."""
    parts: list[str] = []
    wrote = False
    for chunk in chunks:
        if not chunk:
            continue
        parts.append(chunk)
        sys.stdout.write(chunk)
        sys.stdout.flush()
        wrote = True
        if delay_ms > 0:
            time.sleep(max(0, delay_ms) / 1000.0)
    if wrote:
        sys.stdout.write("\n")
        sys.stdout.flush()
    return "".join(parts)
