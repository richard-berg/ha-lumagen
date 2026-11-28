"""Targeted coverage for coordinator setup and power-wait failure paths."""

from __future__ import annotations

import asyncio
import dataclasses
import logging
from unittest.mock import AsyncMock, patch

import pytest
from aiolumagen import LumagenConnectionError, LumagenError
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.lumagen import coordinator as coordinator_module
from custom_components.lumagen.const import CONF_URL, DOMAIN

from .firmware_helpers import CLIENT_FACTORY, make_client, setup_entry


async def test_unexpected_start_error_is_retried_with_context(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """A non-connection handshake failure becomes ConfigEntryNotReady, not a crash."""
    caplog.set_level(logging.DEBUG)
    client = make_client()
    client.start = AsyncMock(side_effect=LumagenError("handshake failed"))
    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_URL: "socket://127.0.0.1:1"}, unique_id="coord-start-error"
    )
    entry.add_to_hass(hass)

    with patch(CLIENT_FACTORY, new=AsyncMock(return_value=client)):
        assert not await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert "Unexpected Lumagen error: handshake failed" in caplog.text


async def test_connection_error_at_start_is_retried_cleanly(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """A dropped handshake becomes ConfigEntryNotReady without a stack trace."""
    caplog.set_level(logging.DEBUG)
    client = make_client()
    client.start = AsyncMock(side_effect=LumagenConnectionError("bridge refused"))
    entry = MockConfigEntry(
        domain=DOMAIN, data={CONF_URL: "socket://127.0.0.1:1"}, unique_id="coord-connect-error"
    )
    entry.add_to_hass(hass)

    with patch(CLIENT_FACTORY, new=AsyncMock(return_value=client)):
        assert not await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert "bridge refused" in caplog.text


async def test_post_handshake_query_failure_does_not_block_setup(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """Best-effort startup queries may fail without taking the entry down."""
    caplog.set_level(logging.DEBUG)
    client = make_client()
    client.query_sharpness = AsyncMock(side_effect=LumagenError("slow device"))
    client.query_sharpness.__name__ = "query_sharpness"

    entry = await setup_entry(hass, client)

    assert entry.state is ConfigEntryState.LOADED
    assert "Initial query_sharpness query failed: slow device" in caplog.text


async def test_wait_for_power_tolerates_query_failure(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """A failed power query while waiting is retried until the deadline."""
    caplog.set_level(logging.DEBUG)
    client = make_client(power_on=False)
    client.query_power = AsyncMock(side_effect=LumagenError("busy"))
    entry = await setup_entry(hass, client)
    coordinator = entry.runtime_data

    with (
        patch.object(coordinator_module, "FIRMWARE_POWER_QUERY_INTERVAL", 0.01),
        pytest.raises(TimeoutError),
    ):
        await coordinator.async_wait_for_power(True, 0.05)

    assert "Power query while waiting failed: busy" in caplog.text


async def test_wait_for_power_wakes_on_a_state_push(hass: HomeAssistant) -> None:
    """A pushed power-on report wakes the listener without waiting for a query."""
    client = make_client(power_on=False)
    entry = await setup_entry(hass, client)
    coordinator = entry.runtime_data

    task = asyncio.create_task(coordinator.async_wait_for_power(True, 1))
    try:
        for _ in range(100):
            if client.query_power.await_count:
                break
            await asyncio.sleep(0.001)
        else:  # pragma: no cover - only fails if the wait never starts
            raise AssertionError("async_wait_for_power never issued a power query")

        client.state = dataclasses.replace(client.state, power_on=True)
        coordinator.async_set_updated_data(client.state)
        await asyncio.wait_for(task, 1)
    finally:
        if not task.done():
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task

    assert client.state.power_on is True
