"""Non-ASCII commands fail as translated validation errors, with no upstream write.

Regression (issue #3): ``LumagenClient.send_command`` called
``cmd.encode("ascii")`` outside a try block, so a raw ``UnicodeEncodeError``
escaped both the library's exception hierarchy and ``lumagen_command``'s
translation — Home Assistant showed "Unknown error". These tests use a real
``LumagenClient`` over a fake transport, so they exercise the actual encode
path rather than a mock that is already raising the right exception.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

import pytest
from aiolumagen import LumagenClient
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er

from custom_components.lumagen.const import (
    ATTR_COMMAND,
    ATTR_CR,
    DOMAIN,
    SERVICE_SEND_RAW_COMMAND,
)

from .firmware_helpers import setup_entry

_URL = "socket://127.0.0.1:1"
_NON_ASCII = "\u2603"  # snowman


class FakeTransport:
    """Duck-typed aiolumagen transport: records writes and answers the startup handshake."""

    def __init__(self) -> None:
        self.sent: list[bytes] = []
        self._on_data: Callable[[bytes], None] | None = None
        self._on_connection_lost: Callable[[], None] | None = None
        self._connected = False

    @property
    def connected(self) -> bool:
        return self._connected

    def set_data_callback(self, callback: Callable[[bytes], None]) -> None:
        self._on_data = callback

    def set_connection_lost_callback(self, callback: Callable[[], None]) -> None:
        self._on_connection_lost = callback

    async def connect(self) -> None:
        self._connected = True

    async def disconnect(self) -> None:
        self._connected = False

    async def write(self, data: bytes) -> None:
        self.sent.append(data)
        reply: bytes | None = None
        if data == b"ZQS01":
            reply = b"!S01,RadiancePro,030326,1018,003830\r\n"
        elif data == b"ZQI25":
            reply = b"!I25,0,000,0000,0,0,000,000\r\n"
        elif data.startswith(b"ZQS1A"):
            # Per-input label query (ZQS1A0 is input 1); answer so setup's
            # serialized label refresh doesn't sit out its per-input deadline.
            reply = f"!S1A,Source {int(data[-1:]) + 1}\r\n".encode()
        if reply is not None and self._on_data is not None:
            self._on_data(reply)


@pytest.fixture
async def real_entry(hass: HomeAssistant) -> FakeTransport:
    """Load the integration with a real LumagenClient over a fake transport."""
    transport = FakeTransport()
    client = LumagenClient(
        transport,
        power_poll_interval=None,
        status_poll_interval=None,
    )
    entry = await setup_entry(hass, client, url=_URL)
    assert client.available
    try:
        yield transport
    finally:
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()


async def test_send_raw_command_rejects_non_ascii_before_writing(
    hass: HomeAssistant,
    real_entry: FakeTransport,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    before = list(real_entry.sent)

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            DOMAIN,
            SERVICE_SEND_RAW_COMMAND,
            {ATTR_COMMAND: _NON_ASCII, ATTR_CR: True},
            blocking=True,
        )

    assert err.value.translation_key == "invalid_command"
    assert "ASCII" in err.value.translation_placeholders["error"]
    assert real_entry.sent == before
    assert "UnicodeEncodeError" not in caplog.text


async def test_remote_raw_command_rejects_non_ascii_before_writing(
    hass: HomeAssistant,
    real_entry: FakeTransport,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    entity_id = er.async_get(hass).async_get_entity_id("remote", DOMAIN, "test_lumagen_remote")
    assert entity_id is not None
    before = list(real_entry.sent)

    with pytest.raises(ServiceValidationError) as err:
        await hass.services.async_call(
            "remote",
            "send_command",
            {"entity_id": entity_id, "command": [_NON_ASCII]},
            blocking=True,
        )

    assert err.value.translation_key == "invalid_command"
    assert "ASCII" in err.value.translation_placeholders["error"]
    assert real_entry.sent == before
    assert "UnicodeEncodeError" not in caplog.text
