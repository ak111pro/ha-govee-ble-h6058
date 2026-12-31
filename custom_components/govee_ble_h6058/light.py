"""Light entity: on/off, brightness, RGB, colour temperature and scenes."""

from __future__ import annotations

import asyncio
import time
from typing import Any

from homeassistant.components.light import (
    EFFECT_OFF,
    ColorMode,
    LightEntity,
    LightEntityFeature,
    LightServiceArgument,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_call_later

from . import GoveeConfigEntry
from .const import DOMAIN
from .device import GoveeDevice, Reading
from .entity import GoveeLinkEntity
from .protocol import (
    MusicReading,
    SceneReading,
    brightness_frame,
    color_temp_frame,
    lamp_brightness,
    music_frame,
    power_frame,
    rgb_frame,
    scene_frames,
)
from .scenes import SCENES

PARALLEL_UPDATES = 0

# After a command, ignore the lamp's reported power state for this long: a keep-alive reply
# that was already in flight could still show the old state.
POWER_SYNC_HOLDOFF = 3.5

# Shown when a scene ends and no earlier colour is known.
DEFAULT_KELVIN = 2700

# Effects of the music mode, with the "soft" flag.
MUSIC = {"Music: Soft": True, "Music: Dynamic": False}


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
        self._scenes = SCENES[device.model.model] if device.has_app_features else {}
        if self._scenes:
            self._attr_supported_features = LightEntityFeature.EFFECT
            self._attr_effect_list = [EFFECT_OFF, *MUSIC, *self._scenes]
            self._attr_effect = EFFECT_OFF
        self._last_command = 0.0
        self._pending = 0  # commands being sent
        # What reached the lamp or was read from it; shown again when a command fails.
        self._sent: dict[str, Any] = {
            "_attr_is_on": None,
            "_attr_brightness": None,
            "_attr_color_mode": ColorMode.RGB,
            "_attr_rgb_color": None,
            "_attr_color_temp_kelvin": None,
            "_attr_effect": self._attr_effect,
        }
        # The last plain colour, for the end of a scene.
        self._plain: dict[str, Any] = {}
        self._holdoff_unsub: CALLBACK_TYPE | None = None

    async def async_added_to_hass(self) -> None:
        """Follow the lamp's real on/off state (restart, physical button, app)."""
        await super().async_added_to_hass()
        self.async_on_remove(self._cancel_holdoff)
        self._device.on_reading = self._handle_reading

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on, optionally with brightness, colour or colour temperature."""
        frames = [power_frame(True)]
        state: dict[str, Any] = {"_attr_is_on": True}
        if LightServiceArgument.BRIGHTNESS in kwargs:
            brightness = kwargs[LightServiceArgument.BRIGHTNESS]
            frames.append(brightness_frame(brightness, self._device.model.brightness_max))
            state["_attr_brightness"] = brightness
        effect = kwargs.get(LightServiceArgument.EFFECT)
        if effect == EFFECT_OFF and self._attr_effect != EFFECT_OFF:
            # Back to the colour from before the scene, unless the call brings its own.
            plain = self._plain or {"color_temp_kelvin": DEFAULT_KELVIN}
            if not {LightServiceArgument.RGB_COLOR, LightServiceArgument.COLOR_TEMP_KELVIN} & {
                *kwargs
            }:
                kwargs = {**kwargs, **plain}
        if self._scenes and effect in MUSIC:
            frames.append(music_frame(self._device.music_sensitivity, MUSIC[effect]))
            state |= self._effect_state(effect)
        elif effect in self._scenes:
            scene = self._scenes[effect]
            frames += scene_frames(scene.code, scene.params)
            state |= self._effect_state(effect)
        elif LightServiceArgument.RGB_COLOR in kwargs:
            red, green, blue = kwargs[LightServiceArgument.RGB_COLOR]
            frames.append(rgb_frame(red, green, blue))
            state |= self._rgb_state((red, green, blue))
        elif LightServiceArgument.COLOR_TEMP_KELVIN in kwargs:
            kelvin = kwargs[LightServiceArgument.COLOR_TEMP_KELVIN]
            frames.append(color_temp_frame(kelvin))
            state |= self._kelvin_state(kelvin)
        await self._send(frames, state)
        if "_attr_effect" in state:
            self._device.set_music(MUSIC.get(state["_attr_effect"]))

    def _rgb_state(self, rgb: tuple[int, int, int]) -> dict[str, Any]:
        self._plain = {"rgb_color": rgb}
        return self._plain_state(ColorMode.RGB) | {"_attr_rgb_color": rgb}

    def _kelvin_state(self, kelvin: int) -> dict[str, Any]:
        self._plain = {"color_temp_kelvin": kelvin}
        return self._plain_state(ColorMode.COLOR_TEMP) | {"_attr_color_temp_kelvin": kelvin}

    def _plain_state(self, mode: ColorMode) -> dict[str, Any]:
        return {"_attr_color_mode": mode, "_attr_effect": EFFECT_OFF if self._scenes else None}

    @staticmethod
    def _effect_state(effect: str) -> dict[str, Any]:
        # An effect brings its own colours; Home Assistant shows only the brightness then.
        return {"_attr_color_mode": ColorMode.BRIGHTNESS, "_attr_effect": effect}

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off."""
        await self._send([power_frame(False)], {"_attr_is_on": False})

    @callback
    def _handle_device_update(self) -> None:
        changed = self._sync_availability()
        power = self._device.power
        if (
            power is not None
            and power != self._attr_is_on
            and time.monotonic() - self._last_command >= POWER_SYNC_HOLDOFF
        ):
            self._attr_is_on = power
            changed = True
        if changed:
            self.async_write_ha_state()

    @callback
    def _handle_reading(self, reading: int | Reading) -> None:
        """Follow a brightness, colour or effect set at the lamp or in the app.

        Around a command, or while the lamp is off, the reading may not be the current value. It
        is skipped then: the next one follows within seconds.
        """
        if (
            self._pending
            or not self._device.power
            or time.monotonic() - self._last_command < POWER_SYNC_HOLDOFF
        ):
            return
        state: dict[str, Any]
        if isinstance(reading, int):
            maximum = self._device.model.brightness_max
            if not 0 < reading <= maximum:
                return
            # Compared on the lamp's coarser scale, so a commanded value stays exactly as set.
            current = self._attr_brightness
            if current is not None and lamp_brightness(current, maximum) == reading:
                return
            state = {"_attr_brightness": round(reading / maximum * 255)}
        elif isinstance(reading, (SceneReading, MusicReading)):
            if not self._scenes:
                return
            if isinstance(reading, MusicReading):
                names = (name for name, soft in MUSIC.items() if soft == reading.soft)
            else:
                names = (name for name, scene in self._scenes.items() if scene.code == reading.code)
            state = self._effect_state(next(names, "") or f"Scene {reading.code}")
        elif reading.kelvin and reading.rgb == (0xFF, 0xFF, 0xFF):
            # What color_temp_frame() writes; rgb_frame() leaves the Kelvin bytes at 0.
            state = self._kelvin_state(reading.kelvin)
        else:
            state = self._rgb_state(reading.rgb)
        if isinstance(reading, MusicReading):
            self._device.set_music(reading.soft, reading.sensitivity)
        elif not isinstance(reading, int):
            self._device.set_music(None)
        if any(getattr(self, attr) != value for attr, value in state.items()):
            self._sent.update(state)
            self._apply(state)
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
