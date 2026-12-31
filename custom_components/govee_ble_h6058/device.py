"""One Govee lamp: its BLE link and the values read from it."""

from __future__ import annotations

from collections.abc import Callable
import logging

from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo
from homeassistant.util import dt as dt_util

from .ble import GoveeBleLink
from .const import DOMAIN, ModelInfo
from .protocol import (
    CMD_BRIGHTNESS,
    CMD_COLOR,
    CMD_FIRMWARE,
    CMD_POWER,
    CMD_SLEEP,
    CMD_VERSIONS,
    CMD_WAKE_UP,
    MUSIC_SENSITIVITY_MAX,
    ColorReading,
    MusicReading,
    SceneReading,
    SleepTimer,
    StatusReading,
    WakeUpTimer,
    clock_frame,
    decode_brightness,
    decode_color,
    decode_firmware,
    decode_hardware,
    decode_music,
    decode_scene,
    decode_sleep,
    decode_status,
    decode_wake_up,
    query_frame,
)

_LOGGER = logging.getLogger(__name__)

# What the lamp shows: a plain colour, a scene or music mode.
type Reading = ColorReading | SceneReading | MusicReading


class GoveeDevice:
    """State shared by all entities of one lamp."""

    def __init__(
        self, hass: HomeAssistant, address: str, model: ModelInfo, name: str, entry_id: str
    ) -> None:
        self._hass = hass
        self._entry_id = entry_id
        self.address = address
        self.model = model
        self.name = name
        self.connected = False
        self.has_app_features = model.has_app_features
        self.brightness: int | None = None  # last one reported, on the lamp's scale
        self.sleep: SleepTimer | None = None
        self.wake_up: WakeUpTimer | None = None
        self.music_sensitivity = MUSIC_SENSITIVITY_MAX
        self.music_soft: bool | None = None  # None while not in music mode
        self.firmware: str | None = None
        self.hardware: str | None = None
        self.status: StatusReading | None = None
        # Gets every brightness (0-brightness_max), colour and scene the lamp reports. Not stored:
        # an old reading must not come back after a newer command.
        self.on_reading: Callable[[int | Reading], None] | None = None
        self._listeners: list[Callable[[], None]] = []
        self.link = GoveeBleLink(
            name,
            # Re-resolved in every connection round so the best connectable scanner is used.
            lambda: bluetooth.async_ble_device_from_address(hass, address, connectable=True),
            on_frame=self.handle_frame,
            on_state=self.handle_state,
            on_released=self._notify,
            slow_queries=[query_frame(CMD_SLEEP), query_frame(CMD_WAKE_UP)]
            if self.has_app_features
            else (),
            clock=(lambda: clock_frame(dt_util.now())) if self.has_app_features else None,
        )

    @property
    def unique_prefix(self) -> str:
        """MAC without colons, the base of every entity's unique id."""
        return self.address.replace(":", "")

    @property
    def power(self) -> bool | None:
        """Power state the lamp last reported."""
        return self.status.power if self.status else None

    @property
    def device_info(self) -> DeviceInfo:
        """Shared by all entities so they end up on one device."""
        return DeviceInfo(
            identifiers={(DOMAIN, self.address)},
            connections={(CONNECTION_BLUETOOTH, self.address)},
            name=self.name,
            manufacturer="Govee",
            model=self.model.model,
        )

    @callback
    def async_add_listener(self, update: Callable[[], None]) -> Callable[[], None]:
        """Call `update` whenever a value changes; returns a remove function."""
        self._listeners.append(update)

        def _remove() -> None:
            if update in self._listeners:
                self._listeners.remove(update)

        return _remove

    @callback
    def _notify(self) -> None:
        for update in list(self._listeners):
            update()

    @callback
    def handle_state(self, connected: bool) -> None:
        """Link went up or down."""
        if connected != self.connected:
            self.connected = connected
            self._notify()

    @callback
    def handle_frame(self, cmd: int, payload: bytes) -> None:
        """Called for every valid 0xAA reply from the lamp."""
        _LOGGER.debug("%s: reply 0x%02x %s", self.name, cmd, bytes(payload).hex(" "))
        changed = False
        if cmd == CMD_POWER:
            status = decode_status(payload)
            if status != self.status:
                self.status = status
                changed = True
        elif cmd in (CMD_BRIGHTNESS, CMD_COLOR):
            reading: int | Reading | None
            if cmd == CMD_BRIGHTNESS:
                reading = decode_brightness(payload)
                self.brightness = reading or self.brightness
            else:
                reading = decode_color(payload) or decode_scene(payload) or decode_music(payload)
            if reading is not None and self.on_reading is not None:
                self.on_reading(reading)
        elif cmd == CMD_FIRMWARE:
            firmware = decode_firmware(payload)
            if firmware and firmware != self.firmware:
                self.firmware = firmware
                self.sync_device_registry()
                changed = True
        elif cmd == CMD_SLEEP:
            sleep = decode_sleep(payload)
            changed = sleep != self.sleep
            self.sleep = sleep
        elif cmd == CMD_WAKE_UP:
            wake_up = decode_wake_up(payload)
            changed = wake_up != self.wake_up
            self.wake_up = wake_up
        elif cmd == CMD_VERSIONS:
            hardware = decode_hardware(payload)
            if hardware and hardware != self.hardware:
                self.hardware = hardware
                self.sync_device_registry()
        if changed:
            self._notify()

    @callback
    def set_music(self, soft: bool | None, sensitivity: int | None = None) -> None:
        """Music mode as commanded, or as reported and accepted by the light."""
        self.music_soft = soft
        if sensitivity is not None and sensitivity != self.music_sensitivity:
            self.music_sensitivity = sensitivity
            self._notify()

    @callback
    def sync_device_registry(self) -> None:
        """Put the firmware and hardware versions on the device page."""
        registry = dr.async_get(self._hass)
        identifier = (DOMAIN, self.address)
        device = registry.async_get_device_by_identifier(identifier, self._entry_id)
        if device is None:
            return
        if self.firmware and device.sw_version != self.firmware:
            registry.async_update_device(device.id, sw_version=self.firmware)
        if self.hardware and device.hw_version != self.hardware:
            registry.async_update_device(device.id, hw_version=self.hardware)
