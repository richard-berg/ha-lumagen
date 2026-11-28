"""Config-flow tests for the Lumagen integration.

These run against an in-memory HA via ``pytest-homeassistant-custom-component``
with every aiolumagen touchpoint mocked. They confirm the wiring between
the dropdown, unique-ID generation, validation, and entry creation —
not the library itself (that's covered in aiolumagen's own tests).
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiolumagen import LumagenConnectionError, LumagenError, LumagenState
from homeassistant import config_entries
from homeassistant.components.usb import SerialDevice, USBDevice
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumagen.const import CONF_POLL_INTERVAL, CONF_URL, DOMAIN

FAKE_URL = "esphome://10.0.0.42:6053/?port_name=Lumagen&key=abc"
# Both the config flow validator and __init__ fetch the client via this
# single symbol; patching there covers both paths.
CLIENT_FACTORY = "custom_components.lumagen.coordinator.create_lumagen_client"


def _fake_usb_device(url: str = FAKE_URL, description: str = "Lumagen") -> USBDevice:
    return USBDevice(
        device=url,
        vid="0000",
        pid="0000",
        serial_number=None,
        manufacturer="ESPHome",
        description=description,
    )


def _patch_scan(ports: list[USBDevice]) -> patch:
    """Mock the USB port scan used by the config flow's dropdown."""
    return patch(
        "custom_components.lumagen.config_flow.usb.async_scan_serial_ports",
        return_value=ports,
    )


def _make_client_mock(*, model: str = "RadiancePro", firmware: str = "030225") -> MagicMock:
    client = MagicMock()
    client.start = AsyncMock()
    client.stop = AsyncMock()
    client.connected = True
    client.subscribe = MagicMock(return_value=lambda: None)
    client.state = LumagenState(model=model, firmware=firmware)
    # Validation awaits the device-info reply rather than polling state, so the
    # mock has to return the !S01 payload the real client would.
    client.query_device_info = AsyncMock(return_value=f"{model},{firmware},1018,000000")
    return client


async def test_form_shows_dropdown(hass: HomeAssistant) -> None:
    """First invocation renders the dropdown with scanned ports."""
    with _patch_scan([_fake_usb_device()]):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] in (None, {})


async def test_dropdown_includes_esphome_serial_proxy_ports(hass: HomeAssistant) -> None:
    """SerialDevice entries (e.g. ESPHome serial_proxy URLs) must appear.

    Regression for the day-one bug where ``isinstance(p, USBDevice)``
    filtered out every ESPHome-proxied port because those come back as
    plain ``SerialDevice``, not ``USBDevice``. The dropdown must accept
    both shapes.
    """
    esphome_proxy = SerialDevice(
        device="esphome://10.0.0.42:6053/?port_name=Lumagen&key=abc",
        serial_number=None,
        manufacturer="ESPHome",
        description="Lumagen",
    )
    with _patch_scan([esphome_proxy]):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] in (None, {})
    schema_options = result["data_schema"].schema[CONF_URL].config["options"]
    assert any(opt["value"] == esphome_proxy.device for opt in schema_options)


async def test_happy_path_creates_entry(hass: HomeAssistant) -> None:
    """User picks a port, validation succeeds, entry is created with model title."""
    client = _make_client_mock()
    with (
        _patch_scan([_fake_usb_device()]),
        patch(CLIENT_FACTORY, new=AsyncMock(return_value=client)),
    ):
        init = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            init["flow_id"], {CONF_URL: FAKE_URL}
        )
        # Let HA run the entry-setup chain while the patch is still active.
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {CONF_URL: FAKE_URL}
    # Title is "Lumagen <model>" — firmware must NOT appear here because
    # it changes over OTA updates; it lives in DeviceInfo.sw_version instead.
    assert result["title"] == "Lumagen RadiancePro"


async def test_cannot_connect_surfaces_error(hass: HomeAssistant) -> None:
    """A connection error on validation shows the cannot_connect error string."""
    client = _make_client_mock()
    client.start = AsyncMock(side_effect=LumagenConnectionError("boom"))
    with (
        _patch_scan([_fake_usb_device()]),
        patch(CLIENT_FACTORY, new=AsyncMock(return_value=client)),
    ):
        init = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            init["flow_id"], {CONF_URL: FAKE_URL}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_no_response_when_device_info_never_arrives(hass: HomeAssistant) -> None:
    """A port that opens but never answers reports no_response.

    The client raises the builtin TimeoutError; no wall-clock wait is needed
    here any more because validation awaits a response instead of spinning on
    state until a deadline.
    """
    client = MagicMock()
    client.start = AsyncMock()
    client.stop = AsyncMock()
    client.state = LumagenState()
    client.query_device_info = AsyncMock(side_effect=TimeoutError)
    with (
        _patch_scan([_fake_usb_device()]),
        patch(CLIENT_FACTORY, new=AsyncMock(return_value=client)),
    ):
        init = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            init["flow_id"], {CONF_URL: FAKE_URL}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "no_response"}


async def test_no_response_when_device_info_answers_empty(hass: HomeAssistant) -> None:
    """An empty payload must not pass validation.

    The Lumagen echoes *any* syntactically valid query with an empty payload,
    so `!S01,` proves far less than it looks like it does — certainly not that
    the thing on the far end can identify itself. Accepting it would let a
    wrong-but-reachable port create an entry whose device page has no model.
    """
    client = MagicMock()
    client.start = AsyncMock()
    client.stop = AsyncMock()
    client.state = LumagenState()
    client.query_device_info = AsyncMock(return_value="")
    with (
        _patch_scan([_fake_usb_device()]),
        patch(CLIENT_FACTORY, new=AsyncMock(return_value=client)),
    ):
        init = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            init["flow_id"], {CONF_URL: FAKE_URL}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "no_response"}


async def test_no_ports_reports_actionable_error(hass: HomeAssistant) -> None:
    """An empty scan keeps the form usable and explains what to do next."""
    with _patch_scan([]):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "no_ports"}


async def test_scan_failure_is_reported_without_crashing(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """A failing USB scan must not take the whole config flow down."""
    with patch(
        "custom_components.lumagen.config_flow.usb.async_scan_serial_ports",
        side_effect=RuntimeError("usb subsystem unavailable"),
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "unknown"}
    assert "Could not scan for Lumagen serial ports" in caplog.text


async def test_unexpected_start_error_reports_unknown(hass: HomeAssistant) -> None:
    """A non-connection LumagenError during validation is translated, not raw."""
    client = _make_client_mock()
    client.start = AsyncMock(side_effect=LumagenError("handshake failed"))
    with (
        _patch_scan([_fake_usb_device()]),
        patch(CLIENT_FACTORY, new=AsyncMock(return_value=client)),
    ):
        init = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            init["flow_id"], {CONF_URL: FAKE_URL}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "unknown"}


async def test_disconnect_during_device_info_reports_cannot_connect(
    hass: HomeAssistant,
) -> None:
    """A port that opens and then drops while identifying reports cannot_connect."""
    client = _make_client_mock()
    client.query_device_info = AsyncMock(
        side_effect=LumagenConnectionError("link dropped during handshake")
    )
    with (
        _patch_scan([_fake_usb_device()]),
        patch(CLIENT_FACTORY, new=AsyncMock(return_value=client)),
    ):
        init = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            init["flow_id"], {CONF_URL: FAKE_URL}
        )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "cannot_connect"}


async def test_already_configured_aborts(hass: HomeAssistant) -> None:
    """A second flow for the same URL aborts rather than creating a duplicate."""
    # Prime a first config entry via the happy path.
    client = _make_client_mock()
    with (
        _patch_scan([_fake_usb_device()]),
        patch(CLIENT_FACTORY, new=AsyncMock(return_value=client)),
    ):
        init = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        result = await hass.config_entries.flow.async_configure(
            init["flow_id"], {CONF_URL: FAKE_URL}
        )
        await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY

    # Now try again with the same URL — the validator doesn't even run.
    with _patch_scan([_fake_usb_device()]):
        second_init = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        second_result = await hass.config_entries.flow.async_configure(
            second_init["flow_id"], {CONF_URL: FAKE_URL}
        )
    assert second_result["type"] is FlowResultType.ABORT
    assert second_result["reason"] == "already_configured"


# ---------- Options flow: poll interval ----------


async def test_options_flow_defaults_to_60_and_saves(hass: HomeAssistant) -> None:
    """The options flow round-trips the poll interval into entry.options."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_URL: "socket://10.0.0.5:5000"},
        unique_id="opts-test",
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "init"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], user_input={CONF_POLL_INTERVAL: 15}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # Stored as an int — the NumberSelector hands back a float. The firmware
    # channel isn't submitted here, so the schema default (beta) is stored.
    assert entry.options == {CONF_POLL_INTERVAL: 15, "firmware_channel": "beta"}
    assert isinstance(entry.options[CONF_POLL_INTERVAL], int)


async def test_options_flow_firmware_channel_defaults_to_beta(hass: HomeAssistant) -> None:
    """Beta is the default: Lumagen rarely posts Production builds."""
    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_URL: "socket://10.0.0.5:5000"}, unique_id="chan-default"
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    schema = result["data_schema"].schema
    key = next(k for k in schema if k == "firmware_channel")
    assert key.default() == "beta"
    assert schema[key].config["options"] == ["beta", "production"]


async def test_options_flow_saves_production_and_keeps_poll_interval(
    hass: HomeAssistant,
) -> None:
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_URL: "socket://10.0.0.5:5000"},
        unique_id="chan-prod",
        options={CONF_POLL_INTERVAL: 30},
    )
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    schema = result["data_schema"].schema
    poll_key = next(k for k in schema if k == CONF_POLL_INTERVAL)
    assert poll_key.default() == 30

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        user_input={CONF_POLL_INTERVAL: 30, "firmware_channel": "production"},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options == {CONF_POLL_INTERVAL: 30, "firmware_channel": "production"}


def test_default_poll_interval_is_within_its_own_selectable_range() -> None:
    """The default must be offerable by the options flow and safe for the client."""
    from custom_components.lumagen.const import (
        DEFAULT_POLL_INTERVAL,
        MAX_POLL_INTERVAL,
        MIN_POLL_INTERVAL,
    )
    from custom_components.lumagen.coordinator import _stale_timeout_for

    assert MIN_POLL_INTERVAL <= DEFAULT_POLL_INTERVAL <= MAX_POLL_INTERVAL
    # aiolumagen raises if the staleness timeout doesn't exceed the interval.
    assert _stale_timeout_for(DEFAULT_POLL_INTERVAL) > DEFAULT_POLL_INTERVAL


def test_stale_timeout_scales_with_poll_interval() -> None:
    """aiolumagen rejects stale_timeout <= poll interval; ours must always clear it."""
    from custom_components.lumagen.coordinator import _stale_timeout_for

    # Default keeps the library's historical 90s exactly.
    assert _stale_timeout_for(60) == 90.0
    # Short and long intervals both stay strictly above the interval.
    for interval in (5, 10, 15, 30, 60, 120, 300, 600):
        assert _stale_timeout_for(interval) > interval


async def test_client_constructs_at_every_selectable_interval() -> None:
    """Guard the ValueError in LumagenClient for the whole options range.

    The library raises if stale_timeout <= the longest poll interval, so a
    badly-derived timeout would only blow up at runtime for the user who
    picked that value. Walk the selectable range instead.
    """
    from custom_components.lumagen.const import MAX_POLL_INTERVAL, MIN_POLL_INTERVAL
    from custom_components.lumagen.coordinator import create_lumagen_client

    for interval in (MIN_POLL_INTERVAL, 15, 60, MAX_POLL_INTERVAL):
        client = await create_lumagen_client("socket://127.0.0.1:1", interval)
        assert client is not None
