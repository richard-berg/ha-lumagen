"""Number entities for the Lumagen Radiance Pro.

* **Sharpness level** (0-7) — read from ``state.sharpness_level``,
  written via ``set_sharpness`` which preserves the current ``enabled``
  and ``sensitivity`` values. Defaults to ``enabled=False, sensitivity="N"``
  if those haven't been observed yet (the slider on its own doesn't
  imply sharpening should be on).
* **Minimum fan speed** (1-10) — write-only, and unavoidably so. No
  fan-speed query exists: it's absent from the Lumagen RS-232 doc and the
  firmware-strings command table, and probing the plausible undocumented
  slots (``ZQI55``-``ZQI57``, ``ZQS05``-``ZQS07``) returned empty payloads,
  which on this firmware is indistinguishable from a nonexistent code.
  So the slider tracks the last value we sent: it reads "unknown" until
  first set, and a change made on the device itself can't be seen. We
  deliberately don't seed a fake starting value — that would claim to
  report device state we don't have. The range is in the device's own
  units (what its menu displays); aiolumagen converts to the 0-based wire
  value.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from math import isfinite

from aiolumagen import LumagenClient, LumagenState
from homeassistant.components.number import (
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import LumagenConfigEntry, LumagenCoordinator, lumagen_command
from .entity import LumagenBaseEntity

# Valid ZY417 max-nits values: 0 disables mapping, otherwise 50-10000. The
# library enforces the same range at the command encoder, but only after the
# entity has coerced the value to an int — so 10000.9 would truncate into a
# valid 10000. Check here, where the user's original value is still visible.
_HDR_NITS_DISABLED: int = 0
_HDR_NITS_MIN: int = 50
_HDR_NITS_MAX: int = 10000


@dataclass(frozen=True, kw_only=True)
class LumagenNumberDescription(NumberEntityDescription):
    """Number description with a value-from-state and a writer.

    ``value_fn`` may return None for write-only knobs that have no
    corresponding query; the entity falls back to a locally-tracked
    "last set" value in that case.

    ``set_fn`` is ``None`` for the compound-write knobs whose write path
    :meth:`LumagenNumber.async_set_native_value` handles itself (the ZY521
    sharpness triple and the ZY417 HDR mapping pair need coordinator state,
    not just the client). ``None`` rather than a stand-in callable so a
    mismatch between the override branch and the description fails loudly
    instead of quietly sending a fan-speed command.
    """

    value_fn: Callable[[LumagenState], int | None]
    set_fn: Callable[[LumagenClient, LumagenState, int], Awaitable[None]] | None = None


def _whole_number(value: float) -> int:
    """Coerce a service value to ``int``, rejecting NaN/inf/fractions.

    ``int()`` raises ``ValueError`` for NaN and ``OverflowError`` for
    infinities, neither of which the command wrapper translates — HA showed
    "Unknown error". It also truncates silently (50.5 nits became 50, 7.9
    sharpness became 7). Sliders and boxes deliver floats, so integrality is
    checked here before anything is written or remembered.
    """
    try:
        number = float(value)
    except TypeError, ValueError, OverflowError:
        number = float("nan")
    if not isfinite(number) or not number.is_integer():
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="invalid_number_value",
            translation_placeholders={"value": str(value)},
        )
    return int(number)


async def _set_fan_speed(client: LumagenClient, _state: LumagenState, level: int) -> None:
    await client.set_fan_speed(level)


# HDR intensity-mapping max nits is a compound write — pairs with the
# gamma-mode select. Both entities share optimistic state on the
# coordinator since neither has a device-side query. The setter is
# wired up in the entity class (it needs the coordinator, not just the
# client), so this knob's description has no set_fn.
NUMBERS: tuple[LumagenNumberDescription, ...] = (
    LumagenNumberDescription(
        key="sharpness_level",
        translation_key="sharpness_level",
        native_min_value=0,
        native_max_value=7,
        native_step=1,
        mode=NumberMode.SLIDER,
        value_fn=lambda s: s.sharpness_level,
        # Compound ZY521 write — dispatched via the coordinator so enabled
        # and sensitivity are preserved, so no set_fn (see the description).
    ),
    LumagenNumberDescription(
        key="fan_speed",
        translation_key="fan_speed",
        # 1-10 to match the number the Lumagen shows in its own menu. The
        # wire value is one lower; aiolumagen's fan_speed_command owns that
        # conversion, so this range is in device units.
        native_min_value=1,
        native_max_value=10,
        native_step=1,
        mode=NumberMode.SLIDER,
        entity_category=EntityCategory.CONFIG,
        # No query for fan speed — value_fn always returns None and we
        # fall back to the locally-tracked last-set value in the entity.
        value_fn=lambda _s: None,
        set_fn=_set_fan_speed,
    ),
    LumagenNumberDescription(
        key="hdr_mapping_max_nits",
        translation_key="hdr_mapping_max_nits",
        native_min_value=0,
        native_max_value=10000,
        native_step=50,
        native_unit_of_measurement="cd/m²",
        mode=NumberMode.BOX,
        entity_category=EntityCategory.CONFIG,
        # Read from coordinator's optimistic state, not LumagenState —
        # the entity overrides native_value to do this. No set_fn for this
        # entry; the entity dispatches directly to the coordinator's
        # compound writer.
        value_fn=lambda _s: None,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LumagenConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    async_add_entities(LumagenNumber(coordinator, description) for description in NUMBERS)


class LumagenNumber(LumagenBaseEntity, NumberEntity):
    """Bidirectional number backed by aiolumagen state + setter.

    The HDR mapping max-nits entry is a special case: the underlying
    ZY417 command pairs the nits value with a gamma-mode select. Both
    halves live as optimistic state on the coordinator; this entity
    reads/writes through that shared state rather than via state_fn.
    """

    entity_description: LumagenNumberDescription

    def __init__(
        self,
        coordinator: LumagenCoordinator,
        description: LumagenNumberDescription,
    ) -> None:
        super().__init__(coordinator, key=description.key)
        self.entity_description = description
        # Local fallback for write-only knobs (fan speed). Stays None
        # until the user changes it, at which point we display what they set.
        self._optimistic_value: int | None = None

    @property
    def native_value(self) -> int | None:
        if self.entity_description.key == "hdr_mapping_max_nits":
            return self.coordinator.hdr_mapping_max_nits
        from_state = self.entity_description.value_fn(self.coordinator.data)
        if from_state is not None:
            return from_state
        return self._optimistic_value

    @lumagen_command
    async def async_set_native_value(self, value: float) -> None:
        level = _whole_number(value)
        if self.entity_description.key == "hdr_mapping_max_nits":
            if level != _HDR_NITS_DISABLED and not _HDR_NITS_MIN <= level <= _HDR_NITS_MAX:
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="invalid_hdr_mapping_nits",
                    translation_placeholders={"value": str(level)},
                )
            # Compound write: preserve the current gamma_mode from the
            # coordinator's optimistic state.
            await self.coordinator.async_set_hdr_mapping(
                display_max_nits=level,
            )
            self.async_write_ha_state()
            return
        if self.entity_description.key == "sharpness_level":
            await self.coordinator.async_set_sharpness(level=level)
            self._optimistic_value = level
            self.async_write_ha_state()
            return
        set_fn = self.entity_description.set_fn
        if set_fn is None:
            raise HomeAssistantError(
                f"Lumagen number {self.entity_description.key!r} has no write path; "
                "an entity override was expected to handle it."
            )
        await set_fn(self.coordinator.client, self.coordinator.data, level)
        # Track locally so the slider doesn't snap back when value_fn returns None.
        self._optimistic_value = level
        self.async_write_ha_state()
