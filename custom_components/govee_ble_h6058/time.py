"""Wake-up time."""

from __future__ import annotations

from dataclasses import replace
from datetime import time

from homeassistant.components.time import TimeEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import GoveeConfigEntry
from .entity import GoveeLinkEntity
from .protocol import CMD_WAKE_UP, clock_frame, query_frame

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GoveeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the wake-up time when the model has the timer."""
    device = entry.runtime_data
    if device.has_app_features:
        async_add_entities([GoveeWakeUpTime(device, "wake_up_time")])


class GoveeWakeUpTime(GoveeLinkEntity, TimeEntity):
    """Time of the wake-up timer, stored in the lamp."""

    _attr_translation_key = "wake_up_time"
    _attr_entity_category = EntityCategory.CONFIG

    @property
    def native_value(self) -> time | None:
        timer = self._device.wake_up
        return time(timer.hour, timer.minute) if timer else None

    @property
    def available(self) -> bool:
        return super().available and self._device.wake_up is not None

    async def async_set_value(self, value: time) -> None:
        """Set the time; the timer stays on or off."""
        if (timer := self._device.wake_up) is None:
            return
        timer = replace(timer, hour=value.hour, minute=value.minute)
        await self._send_frames(clock_frame(dt_util.now()), timer.frame(), query_frame(CMD_WAKE_UP))
