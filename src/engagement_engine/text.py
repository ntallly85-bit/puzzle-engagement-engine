"""Text helpers tuned for Arabic short-form video copy."""

from __future__ import annotations

import re
import unicodedata

_DIACRITICS = re.compile(r"[\u0610-\u061A\u064B-\u065F\u0670\u06D6-\u06ED]")
_TATWEEL = "\u0640"
_NON_WORD = re.compile(r"[^\w\s]", flags=re.UNICODE)
_HEX = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


def strip_diacritics(text: str) -> str:
    """Remove Arabic diacritics and tatweel while keeping the letters."""
    return _DIACRITICS.sub("", text).replace(_TATWEEL, "")


def normalize_for_match(text: str) -> str:
    """Normalize Arabic copy so greetings and phrases compare reliably.

    This is intentionally lossy: it folds alef/ya/ta-marbuta variants, removes
    diacritics and punctuation, and collapses whitespace.
    """
    cleaned = strip_diacritics(unicodedata.normalize("NFKC", text)).lower()
    cleaned = _NON_WORD.sub(" ", cleaned)
    for source, target in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ى", "ي"), ("ة", "ه")):
        cleaned = cleaned.replace(source, target)
    for index in range(10):
        cleaned = cleaned.replace("٠١٢٣٤٥٦٧٨٩"[index], str(index))
        cleaned = cleaned.replace("۰۱۲۳۴۵۶۷۸۹"[index], str(index))
    return " ".join(cleaned.split())


def word_count(text: str) -> int:
    """Count whitespace-separated words after trimming."""
    return len(text.split())


def char_count_no_spaces(text: str) -> int:
    return len("".join(text.split()))


def longest_line_chars(text: str) -> int:
    """Length of the longest line, ignoring whitespace."""
    return max((char_count_no_spaces(line) for line in text.splitlines()), default=0)


def is_hex_color(value: str) -> bool:
    return bool(_HEX.match(value))


def hex_to_rgb(value: str) -> tuple[int, int, int]:
    if not is_hex_color(value):
        raise ValueError(f"invalid hex color: {value!r}")
    raw = value.lstrip("#")
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)


def _linearize(channel: int) -> float:
    srgb = channel / 255.0
    return srgb / 12.92 if srgb <= 0.04045 else ((srgb + 0.055) / 1.055) ** 2.4


def relative_luminance(value: str) -> float:
    r, g, b = (_linearize(c) for c in hex_to_rgb(value))
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(foreground_hex: str, background_hex: str) -> float:
    """WCAG contrast ratio between two hex colors (1.0 to 21.0)."""
    lighter = max(
        relative_luminance(foreground_hex), relative_luminance(background_hex)
    )
    darker = min(relative_luminance(foreground_hex), relative_luminance(background_hex))
    return (lighter + 0.05) / (darker + 0.05)


def starts_with_banned_opening(text: str, banned_openings: list[str]) -> str | None:
    """Return the matched greeting, if the copy opens with a banned greeting."""
    normalized = normalize_for_match(text)
    for opening in banned_openings:
        candidate = normalize_for_match(opening)
        if candidate and (
            normalized == candidate or normalized.startswith(candidate + " ")
        ):
            return opening
    return None


def wrap_text(text: str, max_chars_per_line: int) -> str:
    """Greedy word wrap so each rendered line stays inside the safe width."""
    words = text.split()
    if not words:
        return ""
    lines: list[str] = []
    current = ""
    for word in words:
        candidate = f"{current} {word}".strip()
        if not current or char_count_no_spaces(candidate) <= max_chars_per_line:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return "\n".join(lines)
