"""Bluetooth connection, battery saver, sleep timer and wake-up timer switches."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import STATE_OFF, EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util

from . import GoveeConfigEntry
from .entity import GoveeEntity, GoveeLinkEntity
from .protocol import (
    CMD_POWER,
    CMD_SLEEP,
    CMD_WAKE_UP,
    battery_saver_frame,
    clock_frame,
    query_frame,
)

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GoveeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the switches the model supports."""
    device = entry.runtime_data
    async_add_entities([GoveeConnectionSwitch(device, "bluetooth_connection")])
    if device.model.has_battery:
        async_add_entities([GoveeBatterySaverSwitch(device, "battery_saver")])
    if device.has_app_features:
        async_add_entities(
            [GoveeSleepSwitch(device, "sleep_timer"), GoveeWakeUpSwitch(device, "wake_up_timer")]
        )


class GoveeConnectionSwitch(GoveeEntity, SwitchEntity, RestoreEntity):
    """Off releases the lamp for the Govee app; any command from here turns it on again."""

    _attr_translation_key = "bluetooth_connection"
    _attr_entity_category = EntityCategory.CONFIG

    async def async_added_to_hass(self) -> None:
        """A released lamp stays released after a restart."""
        await super().async_added_to_hass()
        last = await self.async_get_last_state()
        if last is not None and last.state == STATE_OFF:
            self._device.link.release()

    @property
    def is_on(self) -> bool:
        return not self._device.link.released

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Connect again."""
        self._device.link.resume()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disconnect and stay disconnected."""
        self._device.link.release()


class _GoveeSwitch(GoveeLinkEntity, SwitchEntity):
    """Not optimistic: shows what the lamp reports."""

    @property
    def available(self) -> bool:
        return super().available and self.is_on is not None

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on."""
        await self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off."""
        await self._set(False)

    async def _set(self, on: bool) -> None:
        raise NotImplementedError


class GoveeBatterySaverSwitch(_GoveeSwitch):
    """The Govee app's battery saver mode."""

    _attr_translation_key = "battery_saver"
    _attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self) -> bool | None:
        status = self._device.status
        return status.battery_saver if status else None

    async def _set(self, on: bool) -> None:
        await self._send_frames(battery_saver_frame(on), query_frame(CMD_POWER))


class GoveeSleepSwitch(_GoveeSwitch):
    """Dims the lamp from its current brightness to off."""

    _attr_translation_key = "sleep_timer"

    @property
    def is_on(self) -> bool | None:
        return self._device.sleep.on if self._device.sleep else None

    async def _set(self, on: bool) -> None:
        if (timer := self._device.sleep) is None:
            return
        brightness = self._device.brightness if on else None
        timer = replace(timer, on=on, brightness=brightness or timer.brightness)
        await self._send_frames(timer.frame(), query_frame(CMD_SLEEP))


class GoveeWakeUpSwitch(_GoveeSwitch):
    """Brightens the lamp up to the wake-up time."""

    _attr_translation_key = "wake_up_timer"

    @property
    def is_on(self) -> bool | None:
        return self._device.wake_up.on if self._device.wake_up else None

    async def _set(self, on: bool) -> None:
        if (timer := self._device.wake_up) is None:
            return
        await self._send_frames(
            clock_frame(dt_util.now()), replace(timer, on=on).frame(), query_frame(CMD_WAKE_UP)
        )
