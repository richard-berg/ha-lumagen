"""Presentation helpers for values that arrive as device placeholders.

The Lumagen does not omit numeric status fields it cannot measure; it fills
them with zeros. A no-signal ``!I25`` therefore parses successfully into
``source_resolution="0000"``, ``source_aspect="000"`` and so on, which would
otherwise be shown as if they were live measurements.

The raw values stay on :class:`~aiolumagen.LumagenState` — they are what the
device said, and useful for diagnostics. Normalizing belongs at the point of
presentation, in HA entities, not in the library.
"""

from __future__ import annotations


def signal_text(value: str | None) -> str | None:
    """Return displayable signal text, or ``None`` for a placeholder.

    The device's no-signal placeholders are zero-filled numeric fields:
    ``"0000"`` for a resolution, ``"000"`` for an aspect. Any numeric value
    ``<= 0`` is impossible for these fields, so it is treated as absent too.

    Positive numeric fields are returned unchanged, preserving their padding
    where it matters (``"013"`` stays three characters). Non-numeric text is
    passed through so genuinely unexpected device output remains visible
    rather than being silently hidden.
    """
    if value is None:
        return None
    text = value.strip()
    if not text:
        return None
    try:
        numeric = int(text)
    except TypeError, ValueError:
        return text
    return None if numeric <= 0 else text
