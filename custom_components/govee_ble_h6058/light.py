"""Light entity: on/off, brightness, RGB and colour temperature."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from homeassistant.components.light import ColorMode, LightEntity, LightServiceArgument
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_call_later

from . import GoveeConfigEntry
from .const import DOMAIN
from .device import GoveeDevice
from .entity import GoveeLinkEntity
from .protocol import (
    ColorReading,
    brightness_frame,
    color_temp_frame,
    power_frame,
    rgb_frame,
)

PARALLEL_UPDATES = 0

# After a command, ignore the lamp's reported power state for this long: a keep-alive reply
# that was already in flight could still show the old state.
POWER_SYNC_HOLDOFF = 3.5


async def async_setup_entry(
    hass: HomeAssistant,
    entry: GoveeConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the light of one lamp."""
    async_add_entities([GoveeLight(entry.runtime_data)])


class GoveeLight(GoveeLinkEntity, LightEntity):
    """The lamp. State is optimistic and follows the lamp's power reports."""

    _attr_name = None
    _attr_supported_color_modes = {ColorMode.RGB, ColorMode.COLOR_TEMP}

    def __init__(self, device: GoveeDevice) -> None:
        super().__init__(device)
        self._attr_min_color_temp_kelvin = device.model.min_kelvin
        self._attr_max_color_temp_kelvin = device.model.max_kelvin
        # Required from the first state write, before any colour reply arrives; the first
        # 0xAA 0x05 reading corrects it.
        self._attr_color_mode = ColorMode.RGB
        self._last_command = 0.0
        self._pending = 0  # commands being sent
        # What reached the lamp; shown again when a command fails.
        self._sent: dict[str, Any] = {
            "_attr_is_on": None,
            "_attr_brightness": None,
            "_attr_color_mode": ColorMode.RGB,
            "_attr_rgb_color": None,
            "_attr_color_temp_kelvin": None,
        }
        self._holdoff_unsub: CALLBACK_TYPE | None = None

    async def async_added_to_hass(self) -> None:
        """Follow the lamp's real on/off state (restart, physical button, app)."""
        await super().async_added_to_hass()
        self.async_on_remove(self._cancel_holdoff)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on, optionally with brightness, colour or colour temperature."""
        frames = [power_frame(True)]
        state: dict[str, Any] = {"_attr_is_on": True}
        if LightServiceArgument.BRIGHTNESS in kwargs:
            brightness = kwargs[LightServiceArgument.BRIGHTNESS]
            frames.append(brightness_frame(brightness, self._device.model.brightness_max))
            state["_attr_brightness"] = brightness
        if LightServiceArgument.RGB_COLOR in kwargs:
            red, green, blue = kwargs[LightServiceArgument.RGB_COLOR]
            frames.append(rgb_frame(red, green, blue))
            state["_attr_color_mode"] = ColorMode.RGB
            state["_attr_rgb_color"] = (red, green, blue)
        elif LightServiceArgument.COLOR_TEMP_KELVIN in kwargs:
            kelvin = kwargs[LightServiceArgument.COLOR_TEMP_KELVIN]
            frames.append(color_temp_frame(kelvin))
            state["_attr_color_mode"] = ColorMode.COLOR_TEMP
            state["_attr_color_temp_kelvin"] = kelvin
        await self._send(frames, state)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off."""
        await self._send([power_frame(False)], {"_attr_is_on": False})

    @callback
    def _adopt_reported_color(self, color: ColorReading) -> bool:
        """Apply the lamp's reported colour; True when an attribute changed.

        White RGB with a Kelvin value in range is what `color_temp_frame()` writes, so it
        is read back as a colour temperature; anything else is an RGB colour.
        """
        kelvin_valid = (
            self._attr_min_color_temp_kelvin <= color.kelvin <= self._attr_max_color_temp_kelvin
        )
        if color.rgb == (0xFF, 0xFF, 0xFF) and kelvin_valid:
            if (
                self._attr_color_mode != ColorMode.COLOR_TEMP
                or self._attr_color_temp_kelvin != color.kelvin
            ):
                self._attr_color_mode = ColorMode.COLOR_TEMP
                self._attr_color_temp_kelvin = color.kelvin
                return True
            return False
        if self._attr_color_mode != ColorMode.RGB or self._attr_rgb_color != color.rgb:
            self._attr_color_mode = ColorMode.RGB
            self._attr_rgb_color = color.rgb
            return True
        return False

    @callback
    def _handle_device_update(self) -> None:
        changed = self._sync_availability()
        # A keep-alive reply already in flight may predate our last command; trust the lamp's
        # report only once the hold-off is over.
        reported = time.monotonic() - self._last_command >= POWER_SYNC_HOLDOFF
        power = self._device.power
        if power is not None and power != self._attr_is_on and reported:
            self._attr_is_on = power
            changed = True
        brightness = self._device.reported_brightness
        if brightness is not None and brightness != self._attr_brightness and reported:
            self._attr_brightness = brightness
            changed = True
        color = self._device.reported_color
        if color is not None and reported and self._adopt_reported_color(color):
            changed = True
        if changed:
            self.async_write_ha_state()

    @callback
    def _cancel_holdoff(self) -> None:
        if self._holdoff_unsub is not None:
            self._holdoff_unsub()
            self._holdoff_unsub = None

    @callback
    def _recheck_power(self, _now: Any = None) -> None:
        self._holdoff_unsub = None
        self._handle_device_update()

    async def _send(self, frames: list[bytes], state: dict[str, Any]) -> None:
        """Send over the persistent link and publish the commanded state."""
        self._last_command = time.monotonic()
        # Shown to the next command at once: brightness_step and toggle start from it.
        self._apply(state)
        self._pending += 1
        try:
            await self._device.link.send(frames)
        except ConnectionError as exc:
            self._finish_send(None)
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="send_failed",
                translation_placeholders={"name": self._device.name, "error": str(exc)},
            ) from exc
        except asyncio.CancelledError:
            # E.g. an automation in restart mode. With the link up the frames are probably out.
            self._finish_send(state if self._device.connected else None)
            raise
        self._last_command = time.monotonic()
        self._finish_send(state)

    @callback
    def _finish_send(self, sent: dict[str, Any] | None) -> None:
        """Publish the state after a command; `sent` is None when it did not reach the lamp."""
        self._pending -= 1
        if sent is not None:
            self._sent.update(sent)
        if not self._pending:
            # Also after a success: while waiting for a reconnect the lamp's reports still showed
            # the old state.
            self._apply(self._sent)
            if sent is None and self._device.power is not None:
                self._attr_is_on = self._device.power
        self.async_write_ha_state()
        # No polling: re-check the lamp's report once the hold-off is over.
        self._cancel_holdoff()
        self._holdoff_unsub = async_call_later(
            self.hass, POWER_SYNC_HOLDOFF + 0.2, self._recheck_power
        )

    @callback
    def _apply(self, state: dict[str, Any]) -> None:
        for attr, value in state.items():
            setattr(self, attr, value)
