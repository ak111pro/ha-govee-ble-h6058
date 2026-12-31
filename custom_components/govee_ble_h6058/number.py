"""Music sensitivity and the settings of the sleep and wake-up timer."""

from __future__ import annotations

from dataclasses import replace

from homeassistant.components.number import NumberEntity, RestoreNumber
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import GoveeConfigEntry
from .entity import GoveeLinkEntity
from .protocol import (
    CMD_COLOR,
    CMD_SLEEP,
    CMD_WAKE_UP,
    MUSIC_SENSITIVITY_MAX,
    music_frame,
    query_frame,
)

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GoveeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the settings when the model has music mode and timers."""
    device = entry.runtime_data
    if device.has_app_features:
        async_add_entities(
            [
                GoveeMusicSensitivity(device, "music_sensitivity"),
                GoveeSleepDuration(device, "sleep_timer_duration"),
                GoveeWakeUpFade(device, "wake_up_fade"),
                GoveeWakeUpBrightness(device, "wake_up_brightness"),
            ]
        )


class _GoveeNumber(GoveeLinkEntity, NumberEntity):
    _attr_entity_category = EntityCategory.CONFIG
    _attr_native_step = 1

    @property
    def available(self) -> bool:
        return super().available and self.native_value is not None


class GoveeMusicSensitivity(_GoveeNumber, RestoreNumber):
    """Microphone sensitivity. The lamp only knows it in music mode, so it is kept here."""

    _attr_translation_key = "music_sensitivity"
    _attr_native_min_value = 0
    _attr_native_max_value = MUSIC_SENSITIVITY_MAX

    async def async_added_to_hass(self) -> None:
        """Bring back the last value; a report of the lamp in music mode replaces it."""
        await super().async_added_to_hass()
        last = await self.async_get_last_number_data()
        if last and last.native_value is not None and self._device.music_soft is None:
            self._device.music_sensitivity = int(last.native_value)

    @property
    def native_value(self) -> int:
        return self._device.music_sensitivity

    async def async_set_native_value(self, value: float) -> None:
        """Used at once in music mode, otherwise the next time it starts."""
        if (soft := self._device.music_soft) is not None:
            await self._send_frames(music_frame(int(value), soft), query_frame(CMD_COLOR, [0x01]))
        self._device.set_music(self._device.music_soft, int(value))


class GoveeSleepDuration(_GoveeNumber):
    """Length of the sleep timer. A change while it runs starts it again."""

    _attr_translation_key = "sleep_timer_duration"
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_native_min_value = 1
    _attr_native_max_value = 240

    @property
    def native_value(self) -> int | None:
        return self._device.sleep.minutes if self._device.sleep else None

    async def async_set_native_value(self, value: float) -> None:
        """Set the length; the timer stays on or off."""
        if (timer := self._device.sleep) is not None:
            timer = replace(timer, minutes=int(value))
            await self._send_frames(timer.frame(), query_frame(CMD_SLEEP))


class _WakeUpNumber(_GoveeNumber):
    _field: str

    @property
    def native_value(self) -> int | None:
        return getattr(self._device.wake_up, self._field, None)

    async def async_set_native_value(self, value: float) -> None:
        """Change one setting; the timer stays on or off."""
        if (timer := self._device.wake_up) is not None:
            timer = replace(timer, **{self._field: int(value)})
            await self._send_frames(timer.frame(), query_frame(CMD_WAKE_UP))


class GoveeWakeUpFade(_WakeUpNumber):
    """How long the lamp takes to reach the wake-up brightness."""

    _attr_translation_key = "wake_up_fade"
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_native_min_value = 10  # the lamp raises anything lower to 10
    _attr_native_max_value = 60
    _field = "fade"


class GoveeWakeUpBrightness(_WakeUpNumber):
    """Brightness at the end of the wake-up timer."""

    _attr_translation_key = "wake_up_brightness"
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_native_min_value = 1
    _attr_native_max_value = 100
    _field = "brightness"
