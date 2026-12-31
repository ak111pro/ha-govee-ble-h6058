"""Base entity."""

from __future__ import annotations

from typing import Any

from homeassistant.core import CALLBACK_TYPE, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.event import async_call_later

from .const import DOMAIN
from .device import GoveeDevice

# Entities turn unavailable only after the BLE link has been down this long, so the routine
# reconnects (lamp idle timeout, proxy hiccups) do not make them flap.
AVAILABILITY_GRACE = 45.0


class GoveeEntity(Entity):
    """Entity of one lamp, updated from the lamp's replies (no polling)."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, device: GoveeDevice, key: str | None = None) -> None:
        self._device = device
        self._attr_device_info = device.device_info
        self._attr_unique_id = f"{device.unique_prefix}_{key}" if key else device.unique_prefix

    async def async_added_to_hass(self) -> None:
        """Follow the lamp's updates."""
        self.async_on_remove(self._device.async_add_listener(self._handle_device_update))

    def _handle_device_update(self) -> None:
        self.async_write_ha_state()


class GoveeLinkEntity(GoveeEntity):
    """Available while the BLE link is up, and for AVAILABILITY_GRACE seconds after it drops.

    Also while the link is released on purpose: the next command brings it back.
    """

    def __init__(self, device: GoveeDevice, key: str | None = None) -> None:
        super().__init__(device, key)
        self._unavailable_unsub: CALLBACK_TYPE | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(self._cancel_unavailable_timer)
        # Not connected yet (startup): the grace period starts now.
        self._sync_availability()

    async def _send_frames(self, *frames: bytes) -> None:
        """Send to the lamp; a query as the last frame brings the new value at once."""
        try:
            await self._device.link.send(frames)
        except ConnectionError as exc:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="send_failed",
                translation_placeholders={"name": self._device.name, "error": str(exc)},
            ) from exc

    def _handle_device_update(self) -> None:
        self._sync_availability()
        super()._handle_device_update()

    @callback
    def _sync_availability(self) -> bool:
        """Follow the link state; True when availability changed now."""
        if self._device.connected or self._device.link.released:
            self._cancel_unavailable_timer()
            if not self._attr_available:
                self._attr_available = True
                return True
            return False
        if self._attr_available and self._unavailable_unsub is None:
            self._unavailable_unsub = async_call_later(
                self.hass, AVAILABILITY_GRACE, self._grace_expired
            )
        return False

    @callback
    def _grace_expired(self, _now: Any = None) -> None:
        self._unavailable_unsub = None
        if self._attr_available and not (self._device.connected or self._device.link.released):
            self._attr_available = False
            self.async_write_ha_state()

    @callback
    def _cancel_unavailable_timer(self) -> None:
        if self._unavailable_unsub is not None:
            self._unavailable_unsub()
            self._unavailable_unsub = None
