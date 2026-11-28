"""No-signal presentation regression tests.

A real no-signal ``!I25`` is not missing fields — the Lumagen fills them with
numeric placeholders such as ``0000`` and ``000``. Those parse successfully,
so the integration has to decide not to present them as live measurements.

These tests feed an actual line through aiolumagen's protocol and then read
the HA entities, rather than hand-building a ``LumagenState``. That keeps the
parser and the presentation layer aligned on the wire format.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from aiolumagen import LumagenState
from aiolumagen.protocol import LumagenProtocol

from custom_components.lumagen.media_player import LumagenMediaPlayer
from custom_components.lumagen.presentation import signal_text
from custom_components.lumagen.select import SELECTS, LumagenSelect
from custom_components.lumagen.sensor import SENSORS, LumagenSensor

# Full v5 no-signal report: zeroed source/output resolution and aspect fields,
# no source, output still scanning progressively, device powered on.
_NO_SIGNAL_I25 = (
    b"!I25,0,000,0000,0,0,000,000,-,0,0000,0,0,000,0000,000,0,0,n,P,01,01,000,000,A,1\r\n"
)

_SENSORS_BY_KEY = {description.key: description for description in SENSORS}


def _parse_state(line: bytes) -> LumagenState:
    """Feed a status line through the real protocol and return the state."""
    updates: list[LumagenState] = []

    def _collect(state: LumagenState, _codes: tuple[str, ...]) -> None:
        updates.append(state)

    protocol = LumagenProtocol(_collect)
    protocol.feed_bytes(line)
    assert updates, "the protocol rejected the status line"
    return updates[-1]


def _no_signal_state() -> LumagenState:
    return _parse_state(_NO_SIGNAL_I25)


def _media_player(state: LumagenState) -> LumagenMediaPlayer:
    coordinator = MagicMock()
    coordinator.data = state
    entity = LumagenMediaPlayer.__new__(LumagenMediaPlayer)
    entity.coordinator = coordinator
    return entity


def _aspect_select(state: LumagenState) -> LumagenSelect:
    coordinator = MagicMock()
    coordinator.data = state
    entity = LumagenSelect.__new__(LumagenSelect)
    entity.coordinator = coordinator
    entity.entity_description = next(d for d in SELECTS if d.key == "aspect_select")
    entity._optimistic_option = None
    return entity


def _sensor(state: LumagenState, key: str) -> LumagenSensor:
    coordinator = MagicMock()
    coordinator.data = state
    entity = LumagenSensor.__new__(LumagenSensor)
    entity.coordinator = coordinator
    entity.entity_description = _SENSORS_BY_KEY[key]
    return entity


# ---------- The raw state keeps the wire values ----------


def test_no_signal_line_parses_to_the_expected_placeholders() -> None:
    """Guard the fixture itself: these are the values the presentation hides."""
    state = _no_signal_state()
    assert state.source_resolution == "0000"
    assert state.source_aspect == "000"
    assert state.content_aspect == "000"
    assert state.output_resolution == "0000"
    assert state.output_aspect == "000"
    assert state.detected_source_aspect == "000"
    assert state.detected_content_aspect == "000"
    assert state.power_on is True


# ---------- Presentation helper ----------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, None),
        ("", None),
        ("   ", None),
        ("0", None),
        ("000", None),
        ("0000", None),
        ("-1", None),
        ("2160", "2160"),
        ("178", "178"),
        ("013", "013"),  # positive values keep their padding
        ("abc", "abc"),  # unexpected text stays visible for diagnosis
    ],
)
def test_signal_text_hides_placeholders(raw: str | None, expected: str | None) -> None:
    assert signal_text(raw) == expected


# ---------- Media card ----------


def test_no_signal_media_title_is_none() -> None:
    assert _media_player(_no_signal_state()).media_title is None


def test_no_signal_media_attributes_hide_resolution_placeholders() -> None:
    attributes = _media_player(_no_signal_state()).extra_state_attributes
    assert attributes["source_resolution"] is None
    assert attributes["output_resolution"] is None


# ---------- Aspect select ----------


def test_no_signal_aspect_select_has_no_current_option() -> None:
    """``000`` must not snap to the bottom preset and claim 4:3 is detected."""
    assert _aspect_select(_no_signal_state()).current_option is None


# ---------- Raw signal sensors ----------


@pytest.mark.parametrize(
    "key",
    [
        "source_resolution",
        "source_resolution_full",
        "source_aspect",
        "content_aspect",
        "output_resolution",
        "output_resolution_full",
        "output_aspect",
        "detected_source_aspect",
        "detected_content_aspect",
    ],
)
def test_no_signal_raw_signal_sensors_are_unknown(key: str) -> None:
    assert _sensor(_no_signal_state(), key).native_value is None
