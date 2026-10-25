"""Text preparation shared by optional speech implementations."""

import html
import re


def text_for_speech(text: str) -> str:
    """Turn model Markdown into text suitable for a speech synthesizer."""
    text = re.sub(r"!\[([^]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\[([^]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"<https?://[^>]+>", "", text)
    text = re.sub(r"(?m)^\s{0,3}(?:#{1,6}|>|[-+*]|\d+[.)])\s+", "", text)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text)
    text = text.replace("```", "").replace("`", "")
    text = text.replace("**", "").replace("__", "").replace("~~", "")
    text = text.replace("*", "")
    text = re.sub(r"\\([\\`*{}\[\]()#+.!_>~-])", r"\1", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def ends_sentence(text: str) -> bool:
    return bool(re.search(r"[.!?][\"')\]}*_~`]*\s*$", text))
