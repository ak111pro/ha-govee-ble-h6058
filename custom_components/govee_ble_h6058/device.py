"""One Govee lamp: its BLE link and the values read from it."""

from __future__ import annotations

import logging
from collections.abc import Callable

from homeassistant.components import bluetooth
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import CONNECTION_BLUETOOTH, DeviceInfo

from .ble import GoveeBleLink
from .const import DOMAIN, ModelInfo
from .protocol import (
    CMD_BRIGHTNESS,
    CMD_COLOR,
    CMD_FIRMWARE,
    CMD_POWER,
    ColorReading,
    StatusReading,
    decode_brightness,
    decode_color,
    decode_firmware,
    decode_status,
)

_LOGGER = logging.getLogger(__name__)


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
        self.firmware: str | None = None
        self.status: StatusReading | None = None
        # Brightness the lamp reported to a 0xAA 0x04 query, on its own 0-brightness_max scale.
        self.reported_brightness_raw: int | None = None
        # Colour (RGB and Kelvin) the lamp reported to a 0xAA 0x05 query.
        self.reported_color: ColorReading | None = None
        self._listeners: list[Callable[[], None]] = []
        self.link = GoveeBleLink(
            name,
            # Re-resolved on every connection attempt so the best connectable scanner is used.
            lambda: bluetooth.async_ble_device_from_address(hass, address, connectable=True),
            on_frame=self.handle_frame,
            on_state=self.handle_state,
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
    def reported_brightness(self) -> int | None:
        """Brightness the lamp last reported, scaled to Home Assistant's 0-255."""
        if self.reported_brightness_raw is None:
            return None
        return round(self.reported_brightness_raw / self.model.brightness_max * 255)

    @property
    def device_info(self) -> DeviceInfo:
        """Shared by all entities so they end up on one device."""
        info = DeviceInfo(
            identifiers={(DOMAIN, self.address)},
            connections={(CONNECTION_BLUETOOTH, self.address)},
            name=self.name,
            manufacturer="Govee",
            model=self.model.model,
        )
        if self.firmware:
            info["sw_version"] = self.firmware
        return info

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
        elif cmd == CMD_BRIGHTNESS:
            brightness = decode_brightness(payload)
            if brightness is not None and brightness > self.model.brightness_max:
                brightness = None
            if brightness != self.reported_brightness_raw:
                self.reported_brightness_raw = brightness
                changed = True
        elif cmd == CMD_COLOR:
            color = decode_color(payload)
            if color != self.reported_color:
                self.reported_color = color
                changed = True
        elif cmd == CMD_FIRMWARE:
            firmware = decode_firmware(payload)
            if firmware and firmware != self.firmware:
                self.firmware = firmware
                self.sync_device_registry()
                changed = True
        if changed:
            self._notify()

    @callback
    def sync_device_registry(self) -> None:
        """Put the firmware version on the device page."""
        if not self.firmware:
            return
        registry = dr.async_get(self._hass)
        identifier = (DOMAIN, self.address)
        # Since HA 2026.10 a lookup by identifier belongs to one config entry; the old
        # async_get_device(identifiers=...) is deprecated and stops working in 2027.8.
        if hasattr(registry, "async_get_device_by_identifier"):
            device = registry.async_get_device_by_identifier(identifier, self._entry_id)
        else:
            device = registry.async_get_device(identifiers={identifier})
        if device is not None and device.sw_version != self.firmware:
            registry.async_update_device(device.id, sw_version=self.firmware)
