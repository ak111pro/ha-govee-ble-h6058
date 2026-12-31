"""Setup, entities, commands and unload with a mocked BLE link."""

from __future__ import annotations

import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock, patch

import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
    mock_restore_cache,
)

from custom_components.govee_ble_h6058 import PLATFORMS
from custom_components.govee_ble_h6058 import light as light_module
from custom_components.govee_ble_h6058.const import DOMAIN
from custom_components.govee_ble_h6058.diagnostics import async_get_config_entry_diagnostics
from custom_components.govee_ble_h6058.entity import AVAILABILITY_GRACE
from custom_components.govee_ble_h6058.protocol import (
    CMD_POWER,
    CMD_SLEEP,
    CMD_WAKE_UP,
    SleepTimer,
    WakeUpTimer,
    battery_saver_frame,
    brightness_frame,
    clock_frame,
    color_temp_frame,
    music_frame,
    power_frame,
    query_frame,
    rgb_frame,
    scene_frames,
)
from custom_components.govee_ble_h6058.scenes import SCENES
from homeassistant.components.light import (
    ATTR_BRIGHTNESS,
    ATTR_COLOR_MODE,
    ATTR_COLOR_TEMP_KELVIN,
    ATTR_RGB_COLOR,
    ColorMode,
)
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.const import ATTR_ENTITY_ID, STATE_OFF, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, State
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .conftest import ADDRESS, make_entry

FROM_ADDRESS = "custom_components.govee_ble_h6058.bluetooth.async_ble_device_from_address"
LIGHT = "light.desk_lamp"
SAVER = "switch.desk_lamp_battery_saver"
CONNECTION = "switch.desk_lamp_bluetooth_connection"
SENSITIVITY = "number.desk_lamp_music_sensitivity"
SLEEP = "switch.desk_lamp_sleep_timer"
SLEEP_DURATION = "number.desk_lamp_sleep_timer_duration"
WAKE_UP = "switch.desk_lamp_wake_up_timer"
WAKE_UP_TIME = "time.desk_lamp_wake_up_time"


@pytest.fixture
async def setup_lamp(hass: HomeAssistant, mock_link, ble_device):
    """Set up an H6058 entry named 'Desk lamp'; returns (entry, send, stop)."""
    send, stop = mock_link
    entry = make_entry()
    entry.add_to_hass(hass)
    with patch(FROM_ADDRESS, return_value=ble_device):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    return entry, send, stop


def _reply(entry, cmd: int, payload: bytes) -> None:
    entry.runtime_data.handle_frame(cmd, payload + bytes(17 - len(payload)))


async def test_setup_creates_entities_with_mac_unique_ids(
    hass: HomeAssistant, setup_lamp, entity_registry: er.EntityRegistry
):
    entry, _send, _stop = setup_lamp
    assert entry.state is ConfigEntryState.LOADED
    ids = {
        e.unique_id: e.entity_id
        for e in er.async_entries_for_config_entry(entity_registry, entry.entry_id)
    }
    assert ids == {
        "A1B2C3D4E5F6": LIGHT,
        "A1B2C3D4E5F6_battery": "sensor.desk_lamp_battery",
        "A1B2C3D4E5F6_battery_saver": "switch.desk_lamp_battery_saver",
        "A1B2C3D4E5F6_bluetooth_connection": CONNECTION,
        "A1B2C3D4E5F6_charging": "binary_sensor.desk_lamp_charging",
        "A1B2C3D4E5F6_music_sensitivity": SENSITIVITY,
        "A1B2C3D4E5F6_plugged_in": "binary_sensor.desk_lamp_plugged_in",
        "A1B2C3D4E5F6_sleep_timer": SLEEP,
        "A1B2C3D4E5F6_sleep_timer_duration": SLEEP_DURATION,
        "A1B2C3D4E5F6_wake_up_brightness": "number.desk_lamp_wake_up_brightness",
        "A1B2C3D4E5F6_wake_up_fade": "number.desk_lamp_wake_up_fade",
        "A1B2C3D4E5F6_wake_up_time": WAKE_UP_TIME,
        "A1B2C3D4E5F6_wake_up_timer": WAKE_UP,
    }
    # Unknown until the lamp's first status reply.
    assert hass.states.get("sensor.desk_lamp_battery").state == STATE_UNAVAILABLE


async def test_untested_mains_model_has_no_battery_entities(
    hass: HomeAssistant, mock_link, ble_device, entity_registry: er.EntityRegistry
):
    entry = make_entry(model="H613A", title="Strip")
    entry.add_to_hass(hass)
    with patch(FROM_ADDRESS, return_value=ble_device):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    entities = er.async_entries_for_config_entry(entity_registry, entry.entry_id)
    assert {e.entity_id for e in entities} == {
        "light.strip",
        "switch.strip_bluetooth_connection",
    }


async def test_not_ready_when_no_scanner_sees_the_lamp(hass: HomeAssistant, mock_link):
    entry = make_entry()
    entry.add_to_hass(hass)
    with patch(FROM_ADDRESS, return_value=None):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY


async def test_unsupported_model_fails_permanently(hass: HomeAssistant, mock_link, ble_device):
    """An unknown model is a setup error, not a retry loop."""
    entry = make_entry(model="H0000")
    entry.add_to_hass(hass)
    with patch(FROM_ADDRESS, return_value=ble_device):
        assert not await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert "H0000" in entry.reason


def _advance(hass: HomeAssistant, seconds: float) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))


async def test_light_unavailable_once_the_link_stays_down(hass: HomeAssistant, setup_lamp):
    entry, _send, _stop = setup_lamp
    device = entry.runtime_data
    device.handle_state(True)
    _reply(entry, 0x01, bytes([0x01, 0x00, 0x5C]))
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state == STATE_ON

    device.handle_state(False)
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state == STATE_ON  # still within the grace period

    _advance(hass, AVAILABILITY_GRACE + 1)
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state == STATE_UNAVAILABLE

    device.handle_state(True)  # back at once, with the lamp's last reported state
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state == STATE_ON


async def test_brief_reconnect_does_not_flap(hass: HomeAssistant, setup_lamp):
    entry, _send, _stop = setup_lamp
    device = entry.runtime_data
    device.handle_state(True)
    await hass.async_block_till_done()
    device.handle_state(False)
    _advance(hass, AVAILABILITY_GRACE / 2)
    await hass.async_block_till_done()
    device.handle_state(True)
    await hass.async_block_till_done()
    _advance(hass, AVAILABILITY_GRACE * 2)
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state != STATE_UNAVAILABLE


async def test_light_unavailable_when_the_link_never_comes_up(hass: HomeAssistant, setup_lamp):
    assert hass.states.get(LIGHT).state != STATE_UNAVAILABLE
    _advance(hass, AVAILABILITY_GRACE + 1)
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state == STATE_UNAVAILABLE


async def test_status_reply_updates_power_and_battery(hass: HomeAssistant, setup_lamp):
    entry, _send, _stop = setup_lamp
    _reply(entry, 0x01, bytes([0x01, 0x00, 0xD4]))  # on, charging
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state == STATE_ON
    battery = hass.states.get("sensor.desk_lamp_battery")
    assert battery.state == "100"
    assert battery.attributes["charge_state"] == "charging"
    assert battery.attributes["raw_status_byte"] == 0xD4
    assert hass.states.get("binary_sensor.desk_lamp_charging").state == STATE_ON
    assert hass.states.get("binary_sensor.desk_lamp_plugged_in").state == STATE_ON

    _reply(entry, 0x01, bytes([0x00, 0x00, 0x40]))  # off, on battery
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state == STATE_OFF
    assert hass.states.get("sensor.desk_lamp_battery").state == "80"
    assert hass.states.get("binary_sensor.desk_lamp_charging").state == STATE_OFF
    assert hass.states.get("binary_sensor.desk_lamp_plugged_in").state == STATE_OFF


async def test_charging_sensors_need_the_link_but_the_battery_level_stays(
    hass: HomeAssistant, setup_lamp
):
    entry, _send, _stop = setup_lamp
    device = entry.runtime_data
    device.handle_state(True)
    _reply(entry, 0x01, bytes([0x01, 0x00, 0xD4]))  # on, charging
    device.handle_state(False)
    await hass.async_block_till_done()
    sensors = ("binary_sensor.desk_lamp_charging", "binary_sensor.desk_lamp_plugged_in")
    assert [hass.states.get(sensor).state for sensor in sensors] == [STATE_ON, STATE_ON]

    _advance(hass, AVAILABILITY_GRACE + 1)
    await hass.async_block_till_done()
    assert [hass.states.get(sensor).state for sensor in sensors] == [STATE_UNAVAILABLE] * 2
    assert hass.states.get("sensor.desk_lamp_battery").state == "100"

    device.handle_state(True)
    await hass.async_block_till_done()
    assert [hass.states.get(sensor).state for sensor in sensors] == [STATE_ON, STATE_ON]


async def test_released_lamp_stays_usable(hass: HomeAssistant, setup_lamp):
    entry, _send, _stop = setup_lamp
    device = entry.runtime_data
    device.handle_state(True)
    _reply(entry, 0x01, bytes([0x01, 0x00, 0x5C]))
    assert hass.states.get(CONNECTION).state == STATE_ON

    await hass.services.async_call(
        "switch", "turn_off", {ATTR_ENTITY_ID: CONNECTION}, blocking=True
    )
    device.handle_state(False)
    _advance(hass, AVAILABILITY_GRACE + 1)
    await hass.async_block_till_done()
    assert hass.states.get(CONNECTION).state == STATE_OFF
    assert hass.states.get(LIGHT).state == STATE_ON  # last known state, still usable

    await hass.services.async_call("switch", "turn_on", {ATTR_ENTITY_ID: CONNECTION}, blocking=True)
    assert hass.states.get(CONNECTION).state == STATE_ON
    _advance(hass, 2 * AVAILABILITY_GRACE + 2)  # wanted again, but the lamp is not there
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state == STATE_UNAVAILABLE
    assert hass.states.get(CONNECTION).state == STATE_ON


async def test_release_survives_a_restart(hass: HomeAssistant, mock_link, ble_device):
    mock_restore_cache(hass, [State(CONNECTION, STATE_OFF)])
    entry = make_entry()
    entry.add_to_hass(hass)
    with patch(FROM_ADDRESS, return_value=ble_device):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    assert entry.runtime_data.link.released
    assert hass.states.get(CONNECTION).state == STATE_OFF


async def test_battery_saver_follows_the_lamp(hass: HomeAssistant, setup_lamp):
    entry, _send, _stop = setup_lamp
    device = entry.runtime_data
    device.handle_state(True)
    await hass.async_block_till_done()
    assert hass.states.get(SAVER).state == STATE_UNAVAILABLE  # no status reply yet

    for value, state in ((0x01, STATE_ON), (0x00, STATE_OFF), (0x07, STATE_UNAVAILABLE)):
        _reply(entry, 0x01, bytes([0x00, 0x00, 0x94, value]))
        await hass.async_block_till_done()
        assert hass.states.get(SAVER).state == state


async def test_battery_saver_needs_the_link(hass: HomeAssistant, setup_lamp):
    entry, _send, _stop = setup_lamp
    device = entry.runtime_data
    device.handle_state(True)
    _reply(entry, 0x01, bytes([0x01, 0x00, 0x94, 0x01]))
    device.handle_state(False)
    _advance(hass, AVAILABILITY_GRACE + 1)
    await hass.async_block_till_done()
    assert hass.states.get(SAVER).state == STATE_UNAVAILABLE


@pytest.mark.parametrize(("service", "on"), [("turn_on", True), ("turn_off", False)])
async def test_battery_saver_command_waits_for_the_lamps_report(
    hass: HomeAssistant, setup_lamp, service: str, on: bool
):
    entry, send, _stop = setup_lamp
    before, after = (STATE_OFF, STATE_ON) if on else (STATE_ON, STATE_OFF)
    _reply(entry, 0x01, bytes([0x01, 0x00, 0x94, 0x00 if on else 0x01]))
    await hass.services.async_call("switch", service, {ATTR_ENTITY_ID: SAVER}, blocking=True)
    assert send.await_args.args[0] == (battery_saver_frame(on), query_frame(CMD_POWER))
    assert hass.states.get(SAVER).state == before
    _reply(entry, 0x01, bytes([0x01, 0x00, 0x94, 0x01 if on else 0x00]))
    await hass.async_block_till_done()
    assert hass.states.get(SAVER).state == after


async def test_failed_battery_saver_command_raises(hass: HomeAssistant, setup_lamp):
    entry, send, _stop = setup_lamp
    _reply(entry, 0x01, bytes([0x01, 0x00, 0x94, 0x00]))
    await hass.async_block_till_done()
    send.side_effect = ConnectionError("no link")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("switch", "turn_on", {ATTR_ENTITY_ID: SAVER}, blocking=True)
    assert hass.states.get(SAVER).state == STATE_OFF


async def test_firmware_goes_to_the_device(
    hass: HomeAssistant, setup_lamp, device_registry: dr.DeviceRegistry
):
    entry, _send, _stop = setup_lamp
    _reply(entry, 0x06, b"1.01.11")
    device = device_registry.async_get_device_by_identifier((DOMAIN, ADDRESS), entry.entry_id)
    assert device.sw_version == "1.01.11"
    _reply(entry, 0x07, b"\x033.02.02")
    device = device_registry.async_get(device.id)
    assert (device.sw_version, device.hw_version) == ("1.01.11", "3.02.02")
    assert device.model == "H6058"
    assert device.manufacturer == "Govee"
    assert device.name == "Desk lamp"


async def test_firmware_lookup_is_scoped_to_the_config_entry(
    hass: HomeAssistant, mock_link, ble_device, device_registry: dr.DeviceRegistry
):
    """Since HA 2026.10 identifiers are unique per config entry only.

    A device of another entry with the same identifier, registered first, keeps its data.
    """
    other = MockConfigEntry(
        domain=DOMAIN, title="Other", unique_id="other", disabled_by=ConfigEntryDisabler.USER
    )
    other.add_to_hass(hass)
    foreign = device_registry.async_get_or_create(
        config_entry_id=other.entry_id, identifiers={(DOMAIN, ADDRESS)}, name="Other"
    )
    entry = make_entry()
    entry.add_to_hass(hass)
    with patch(FROM_ADDRESS, return_value=ble_device):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()

    _reply(entry, 0x06, b"1.02.03")
    lamp = device_registry.async_get_device_by_identifier((DOMAIN, ADDRESS), entry.entry_id)
    assert lamp.id != foreign.id
    assert lamp.sw_version == "1.02.03"
    assert device_registry.async_get(foreign.id).sw_version is None


async def test_turn_on_with_brightness_and_colour(hass: HomeAssistant, setup_lamp):
    _entry, send, _stop = setup_lamp
    await hass.services.async_call(
        "light",
        "turn_on",
        {ATTR_ENTITY_ID: LIGHT, ATTR_BRIGHTNESS: 128, ATTR_RGB_COLOR: (255, 140, 0)},
        blocking=True,
    )
    assert send.await_args.args[0] == [
        power_frame(True),
        brightness_frame(128, 100),
        rgb_frame(255, 140, 0),
    ]
    state = hass.states.get(LIGHT)
    assert state.state == STATE_ON
    assert state.attributes[ATTR_BRIGHTNESS] == 128
    assert state.attributes[ATTR_COLOR_MODE] == ColorMode.RGB

    await hass.services.async_call(
        "light", "turn_on", {ATTR_ENTITY_ID: LIGHT, ATTR_COLOR_TEMP_KELVIN: 2700}, blocking=True
    )
    assert send.await_args.args[0] == [power_frame(True), color_temp_frame(2700)]
    state = hass.states.get(LIGHT)
    assert state.attributes[ATTR_COLOR_MODE] == ColorMode.COLOR_TEMP
    assert state.attributes[ATTR_COLOR_TEMP_KELVIN] == 2700
    assert state.attributes["min_color_temp_kelvin"] == 2200
    assert state.attributes["max_color_temp_kelvin"] == 6500


async def test_h6159_uses_0_255_brightness(hass: HomeAssistant, mock_link, ble_device):
    send, _stop = mock_link
    entry = make_entry(model="H6159", title="Strip")
    entry.add_to_hass(hass)
    with patch(FROM_ADDRESS, return_value=ble_device):
        await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    await hass.services.async_call(
        "light", "turn_on", {ATTR_ENTITY_ID: "light.strip", ATTR_BRIGHTNESS: 200}, blocking=True
    )
    assert send.await_args.args[0][1] == brightness_frame(200, 255)


async def test_command_state_is_held_against_a_stale_reply(hass: HomeAssistant, setup_lamp):
    entry, _send, _stop = setup_lamp
    _reply(entry, 0x01, bytes([0x00, 0x00, 0x5C]))  # lamp reports off
    await hass.async_block_till_done()
    await hass.services.async_call("light", "turn_on", {ATTR_ENTITY_ID: LIGHT}, blocking=True)
    assert hass.states.get(LIGHT).state == STATE_ON
    # A keep-alive reply that was in flight still says "off": ignored during the hold-off.
    _reply(entry, 0x01, bytes([0x00, 0x00, 0x5D]))
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state == STATE_ON


async def test_lamp_report_wins_after_the_hold_off(hass: HomeAssistant, setup_lamp):
    entry, _send, _stop = setup_lamp
    with patch.object(light_module, "POWER_SYNC_HOLDOFF", 0):
        await hass.services.async_call("light", "turn_off", {ATTR_ENTITY_ID: LIGHT}, blocking=True)
        assert hass.states.get(LIGHT).state == STATE_OFF
        _reply(entry, 0x01, bytes([0x01, 0x00, 0x5C]))  # physical button turned it on
        await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state == STATE_ON


async def test_failed_send_raises_and_restores_reported_state(hass: HomeAssistant, setup_lamp):
    entry, send, _stop = setup_lamp
    _reply(entry, 0x01, bytes([0x00, 0x00, 0x5C]))
    await hass.async_block_till_done()
    send.side_effect = ConnectionError("no link")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call("light", "turn_on", {ATTR_ENTITY_ID: LIGHT}, blocking=True)
    assert hass.states.get(LIGHT).state == STATE_OFF


async def test_delayed_command_is_published_with_the_commanded_state(
    hass: HomeAssistant, setup_lamp
):
    """The link comes back during the send, after the hold-off, with the old state reported."""
    entry, send, _stop = setup_lamp
    _reply(entry, 0x01, bytes([0x00, 0x00, 0x5C]))
    await hass.async_block_till_done()

    async def _reconnect(_frames):
        entry.runtime_data.handle_state(True)
        assert hass.states.get(LIGHT).state == STATE_OFF

    send.side_effect = _reconnect
    with patch.object(light_module, "POWER_SYNC_HOLDOFF", 0):
        await hass.services.async_call(
            "light", "turn_on", {ATTR_ENTITY_ID: LIGHT, ATTR_BRIGHTNESS: 204}, blocking=True
        )
    state = hass.states.get(LIGHT)
    assert state.state == STATE_ON
    assert state.attributes[ATTR_BRIGHTNESS] == 204


async def test_next_command_sees_the_commanded_state_during_a_send(hass: HomeAssistant, setup_lamp):
    """brightness_step and toggle start from the entity's state, also while a send still runs."""
    entry, send, _stop = setup_lamp
    _reply(entry, 0x01, bytes([0x01, 0x00, 0x5C]))
    await hass.services.async_call(
        "light", "turn_on", {ATTR_ENTITY_ID: LIGHT, ATTR_BRIGHTNESS: 100}, blocking=True
    )
    release = asyncio.Event()

    async def _slow(_frames):
        await release.wait()

    send.side_effect = _slow
    steps = [
        hass.async_create_task(
            hass.services.async_call(
                "light", "turn_on", {ATTR_ENTITY_ID: LIGHT, "brightness_step": 20}, blocking=True
            )
        )
        for _ in range(2)
    ]
    for _ in range(10):
        await asyncio.sleep(0)
    release.set()
    await asyncio.gather(*steps)
    assert hass.states.get(LIGHT).attributes[ATTR_BRIGHTNESS] == 140


@pytest.mark.parametrize(("connected", "brightness"), [(True, 200), (False, 50)])
async def test_cancelled_command(hass: HomeAssistant, setup_lamp, connected, brightness):
    """Sent with the link up, not sent while waiting for a reconnect; power reports still count."""
    entry, send, _stop = setup_lamp
    device = entry.runtime_data
    device.handle_state(True)
    _reply(entry, 0x01, bytes([0x01, 0x00, 0x5C]))
    await hass.services.async_call(
        "light", "turn_on", {ATTR_ENTITY_ID: LIGHT, ATTR_BRIGHTNESS: 50}, blocking=True
    )
    device.handle_state(connected)
    send.side_effect = asyncio.CancelledError
    light = hass.data["entity_components"]["light"].get_entity(LIGHT)
    with pytest.raises(asyncio.CancelledError):
        await light.async_turn_on(brightness=200)
    assert hass.states.get(LIGHT).attributes[ATTR_BRIGHTNESS] == brightness

    with patch.object(light_module, "POWER_SYNC_HOLDOFF", 0):
        _reply(entry, 0x01, bytes([0x00, 0x00, 0x5C]))  # the lamp says it is off
        await hass.async_block_till_done()
    assert hass.states.get(LIGHT).state == STATE_OFF


async def test_failed_send_keeps_brightness_and_colour(hass: HomeAssistant, setup_lamp):
    entry, send, _stop = setup_lamp
    _reply(entry, 0x01, bytes([0x01, 0x00, 0x5C]))
    await hass.services.async_call(
        "light",
        "turn_on",
        {ATTR_ENTITY_ID: LIGHT, ATTR_BRIGHTNESS: 128, ATTR_RGB_COLOR: (255, 140, 0)},
        blocking=True,
    )
    send.side_effect = ConnectionError("no link")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "light",
            "turn_on",
            {ATTR_ENTITY_ID: LIGHT, ATTR_BRIGHTNESS: 204, ATTR_COLOR_TEMP_KELVIN: 2700},
            blocking=True,
        )
    state = hass.states.get(LIGHT)
    assert state.state == STATE_ON
    assert state.attributes[ATTR_BRIGHTNESS] == 128
    assert state.attributes[ATTR_COLOR_MODE] == ColorMode.RGB
    assert state.attributes[ATTR_RGB_COLOR] == (255, 140, 0)


RED = bytes.fromhex("0dff00000000")
WHITE_4000K = bytes.fromhex("0dffffff0fa0ffcda6")


async def test_brightness_and_colour_are_read_back(hass: HomeAssistant, setup_lamp):
    entry, _send, _stop = setup_lamp
    _reply(entry, 0x01, bytes([0x01, 0x00, 0x5C]))
    _reply(entry, 0x04, bytes([0x32]))
    _reply(entry, 0x05, RED)
    state = hass.states.get(LIGHT)
    assert state.attributes[ATTR_BRIGHTNESS] == 128
    assert state.attributes[ATTR_COLOR_MODE] == ColorMode.RGB
    assert state.attributes[ATTR_RGB_COLOR] == (255, 0, 0)

    _reply(entry, 0x05, WHITE_4000K)
    state = hass.states.get(LIGHT)
    assert state.attributes[ATTR_COLOR_MODE] == ColorMode.COLOR_TEMP
    assert state.attributes[ATTR_COLOR_TEMP_KELVIN] == 4000


async def test_readings_do_not_count_while_the_lamp_is_off(hass: HomeAssistant, setup_lamp):
    entry, _send, _stop = setup_lamp
    _reply(entry, 0x01, bytes([0x01, 0x00, 0x5C]))
    _reply(entry, 0x04, bytes([0x32]))
    _reply(entry, 0x04, bytes([0x00]))  # 0 is never a brightness
    assert hass.states.get(LIGHT).attributes[ATTR_BRIGHTNESS] == 128

    _reply(entry, 0x01, bytes([0x00, 0x00, 0x5C]))
    _reply(entry, 0x04, bytes([0x10]))
    _reply(entry, 0x01, bytes([0x01, 0x00, 0x5C]))
    assert hass.states.get(LIGHT).attributes[ATTR_BRIGHTNESS] == 128


async def test_old_reading_does_not_undo_a_command(hass: HomeAssistant, setup_lamp):
    entry, send, _stop = setup_lamp
    _reply(entry, 0x01, bytes([0x01, 0x00, 0x5C]))
    _reply(entry, 0x04, bytes([0x32]))
    _reply(entry, 0x05, RED)

    async def _reply_during_send(_frames):
        with patch.object(light_module, "POWER_SYNC_HOLDOFF", 0):
            _reply(entry, 0x04, bytes([0x32]))

    send.side_effect = _reply_during_send
    await hass.services.async_call(
        "light",
        "turn_on",
        {ATTR_ENTITY_ID: LIGHT, ATTR_BRIGHTNESS: 201, ATTR_COLOR_TEMP_KELVIN: 4000},
        blocking=True,
    )
    _reply(entry, 0x04, bytes([0x32]))  # already on its way when the command was sent
    _reply(entry, 0x05, RED)
    _advance(hass, light_module.POWER_SYNC_HOLDOFF + 1)  # the re-check must not bring them back
    await hass.async_block_till_done()
    state = hass.states.get(LIGHT)
    assert state.attributes[ATTR_BRIGHTNESS] == 201
    assert state.attributes[ATTR_COLOR_TEMP_KELVIN] == 4000

    with patch.object(light_module, "POWER_SYNC_HOLDOFF", 0):
        _reply(entry, 0x04, bytes([0x4F]))  # 201 on the lamp's 0-100 scale: stays as commanded
        assert hass.states.get(LIGHT).attributes[ATTR_BRIGHTNESS] == 201
        _reply(entry, 0x04, bytes([0x10]))  # dimmed with the lamp's button
        assert hass.states.get(LIGHT).attributes[ATTR_BRIGHTNESS] == 41


async def test_failed_command_goes_back_to_what_was_read(hass: HomeAssistant, setup_lamp):
    entry, send, _stop = setup_lamp
    _reply(entry, 0x01, bytes([0x01, 0x00, 0x5C]))
    _reply(entry, 0x04, bytes([0x32]))
    send.side_effect = ConnectionError("no link")
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "light", "turn_on", {ATTR_ENTITY_ID: LIGHT, ATTR_BRIGHTNESS: 204}, blocking=True
        )
    assert hass.states.get(LIGHT).attributes[ATTR_BRIGHTNESS] == 128


AURORA = SCENES["H6058"]["Aurora"]


async def _turn_on(hass: HomeAssistant, **data) -> None:
    await hass.services.async_call(
        "light", "turn_on", {ATTR_ENTITY_ID: LIGHT, **data}, blocking=True
    )


async def test_scene_and_back_to_the_colour_before(hass: HomeAssistant, setup_lamp):
    _entry, send, _stop = setup_lamp
    await _turn_on(hass, rgb_color=(255, 140, 0))
    await _turn_on(hass, effect="Aurora", brightness=128)
    assert send.await_args.args[0] == [
        power_frame(True),
        brightness_frame(128, 100),
        *scene_frames(AURORA.code, AURORA.params),
    ]
    state = hass.states.get(LIGHT)
    assert state.attributes["effect"] == "Aurora"
    assert state.attributes[ATTR_COLOR_MODE] == ColorMode.BRIGHTNESS
    assert len(state.attributes["effect_list"]) == 49

    await _turn_on(hass, brightness=50)  # dimming keeps the scene
    assert hass.states.get(LIGHT).attributes["effect"] == "Aurora"

    await _turn_on(hass, effect="off")
    assert send.await_args.args[0] == [power_frame(True), rgb_frame(255, 140, 0)]
    state = hass.states.get(LIGHT)
    assert state.attributes["effect"] == "off"
    assert state.attributes[ATTR_RGB_COLOR] == (255, 140, 0)


async def test_scene_off_without_a_known_colour(hass: HomeAssistant, setup_lamp):
    _entry, send, _stop = setup_lamp
    await _turn_on(hass, effect="Aurora")
    await _turn_on(hass, effect="off")
    assert send.await_args.args[0] == [
        power_frame(True),
        color_temp_frame(light_module.DEFAULT_KELVIN),
    ]


async def test_colour_ends_a_scene(hass: HomeAssistant, setup_lamp):
    await _turn_on(hass, effect="Aurora")
    await _turn_on(hass, color_temp_kelvin=4000)
    state = hass.states.get(LIGHT)
    assert state.attributes["effect"] == "off"
    assert state.attributes[ATTR_COLOR_MODE] == ColorMode.COLOR_TEMP


async def test_scene_is_read_back(hass: HomeAssistant, setup_lamp):
    entry, _send, _stop = setup_lamp
    _reply(entry, 0x01, bytes([0x01, 0x00, 0x5C]))
    _reply(entry, 0x05, bytes([0x04]) + AURORA.code.to_bytes(2, "little"))
    assert hass.states.get(LIGHT).attributes["effect"] == "Aurora"
    _reply(entry, 0x05, bytes([0x04, 0xFF, 0x7F]))  # not in the list
    assert hass.states.get(LIGHT).attributes["effect"] == "Scene 32767"
    _reply(entry, 0x05, RED)
    state = hass.states.get(LIGHT)
    assert state.attributes["effect"] == "off"
    assert state.attributes[ATTR_RGB_COLOR] == (255, 0, 0)


async def test_failed_scene_keeps_the_colour(hass: HomeAssistant, setup_lamp):
    _entry, send, _stop = setup_lamp
    await _turn_on(hass, color_temp_kelvin=4000)
    send.side_effect = ConnectionError("no link")
    with pytest.raises(HomeAssistantError):
        await _turn_on(hass, effect="Aurora")
    state = hass.states.get(LIGHT)
    assert state.attributes["effect"] == "off"
    assert state.attributes[ATTR_COLOR_TEMP_KELVIN] == 4000


async def test_untested_models_have_no_scenes(hass: HomeAssistant, mock_link, ble_device):
    entry = make_entry(model="H613A", title="Strip")
    entry.add_to_hass(hass)
    with patch(FROM_ADDRESS, return_value=ble_device):
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
    _reply(entry, 0x01, bytes([0x01]))
    _reply(entry, 0x05, bytes([0x04, 0x01, 0x00]))  # a scene set in the app
    state = hass.states.get("light.strip")
    assert "effect_list" not in state.attributes
    assert state.attributes[ATTR_COLOR_MODE] == ColorMode.RGB


async def test_music_mode_and_sensitivity(hass: HomeAssistant, setup_lamp):
    entry, send, _stop = setup_lamp

    async def set_sensitivity(value: int) -> None:
        await hass.services.async_call(
            "number", "set_value", {ATTR_ENTITY_ID: SENSITIVITY, "value": value}, blocking=True
        )

    entry.runtime_data.handle_state(True)
    await set_sensitivity(60)  # kept for later, the lamp is not in music mode
    send.assert_not_awaited()
    await _turn_on(hass, effect="Music: Soft")
    assert send.await_args.args[0] == [power_frame(True), music_frame(60, soft=True)]
    assert hass.states.get(LIGHT).attributes["effect"] == "Music: Soft"
    await set_sensitivity(20)
    assert send.await_args.args[0] == (
        music_frame(20, soft=True),
        query_frame(0x05, [0x01]),
    )

    _reply(entry, 0x01, bytes([0x01, 0x00, 0x5C]))
    _reply(entry, 0x05, RED)  # late reply from before the command
    assert entry.runtime_data.music_soft is True
    with patch.object(light_module, "POWER_SYNC_HOLDOFF", 0):
        _reply(entry, 0x05, bytes([0x0F, 0x04, 0x3A, 0x00]))  # changed in the app
    await hass.async_block_till_done()
    assert hass.states.get(LIGHT).attributes["effect"] == "Music: Dynamic"
    assert hass.states.get(SENSITIVITY).state == "58"

    await _turn_on(hass, rgb_color=(255, 0, 0))
    send.reset_mock()
    await set_sensitivity(80)
    send.assert_not_awaited()


async def test_sleep_timer(hass: HomeAssistant, setup_lamp):
    entry, send, _stop = setup_lamp
    entry.runtime_data.handle_state(True)
    await hass.async_block_till_done()
    assert hass.states.get(SLEEP).state == STATE_UNAVAILABLE
    _reply(entry, 0x04, bytes([0x32]))
    _reply(entry, 0x11, bytes([0x00, 0x1E, 0x0F, 0x0F]))
    await hass.async_block_till_done()
    assert hass.states.get(SLEEP).state == STATE_OFF
    assert hass.states.get(SLEEP_DURATION).state == "15"

    await hass.services.async_call("switch", "turn_on", {ATTR_ENTITY_ID: SLEEP}, blocking=True)
    # Dims from the current brightness, not from the one stored with the timer.
    assert send.await_args.args[0] == (SleepTimer(True, 50, 15).frame(), query_frame(CMD_SLEEP))
    await hass.services.async_call(
        "number", "set_value", {ATTR_ENTITY_ID: SLEEP_DURATION, "value": 130}, blocking=True
    )
    assert send.await_args.args[0][0] == SleepTimer(False, 30, 130).frame()


async def test_wake_up_timer(hass: HomeAssistant, setup_lamp):
    entry, send, _stop = setup_lamp
    entry.runtime_data.handle_state(True)
    _reply(entry, 0x12, bytes([0xFF, 0x64, 0x00, 0x00, 0x80, 0x0A]))
    await hass.async_block_till_done()
    assert hass.states.get(WAKE_UP).state == STATE_OFF
    assert hass.states.get(WAKE_UP_TIME).state == "00:00:00"

    now = dt_util.now()
    with patch.object(dt_util, "now", return_value=now):
        await hass.services.async_call(
            "time", "set_value", {ATTR_ENTITY_ID: WAKE_UP_TIME, "time": "19:05:00"}, blocking=True
        )
    timer = WakeUpTimer(False, 100, 19, 5, 0x80, 10)
    assert send.await_args.args[0] == (clock_frame(now), timer.frame(), query_frame(CMD_WAKE_UP))
    _reply(entry, 0x12, timer.frame()[2:19])
    await hass.services.async_call("switch", "turn_on", {ATTR_ENTITY_ID: WAKE_UP}, blocking=True)
    assert send.await_args.args[0][1] == WakeUpTimer(True, 100, 19, 5, 0x80, 10).frame()
    await hass.services.async_call(
        "number",
        "set_value",
        {ATTR_ENTITY_ID: "number.desk_lamp_wake_up_fade", "value": 12},
        blocking=True,
    )
    assert send.await_args.args[0][0] == WakeUpTimer(False, 100, 19, 5, 0x80, 12).frame()


async def test_diagnostics_redacts_the_address(hass: HomeAssistant, setup_lamp):
    entry, _send, _stop = setup_lamp
    _reply(entry, 0x01, bytes([0x01, 0x00, 0x5C]))
    data = await async_get_config_entry_diagnostics(hass, entry)
    assert ADDRESS not in str(data)
    assert data["model"]["model"] == "H6058"
    assert data["status"]["battery"] == 100
    assert data["status"]["charge_state"] == "full"


async def test_unload_stops_the_link(hass: HomeAssistant, setup_lamp):
    entry, _send, stop = setup_lamp
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.NOT_LOADED
    stop.assert_awaited_once()


async def test_unload_removes_platforms_before_stopping_the_link(hass: HomeAssistant, setup_lamp):
    entry, _send, stop = setup_lamp
    unload_platforms = hass.config_entries.async_unload_platforms

    async def _unload(*args):
        stop.assert_not_awaited()
        return await unload_platforms(*args)

    with patch.object(hass.config_entries, "async_unload_platforms", side_effect=_unload):
        assert await hass.config_entries.async_unload(entry.entry_id)
    stop.assert_awaited_once()


async def test_failed_platform_unload_keeps_the_link(hass: HomeAssistant, setup_lamp):
    entry, _send, stop = setup_lamp
    unload_platforms = hass.config_entries.async_unload_platforms
    with patch.object(hass.config_entries, "async_unload_platforms", AsyncMock(return_value=False)):
        assert not await hass.config_entries.async_unload(entry.entry_id)
    assert entry.state is ConfigEntryState.FAILED_UNLOAD
    stop.assert_not_awaited()
    assert hass.states.get(LIGHT) is not None

    # A failed unload keeps the entities until Home Assistant restarts. Remove them here, as
    # the restart would, so the light's availability timer does not outlive the test.
    assert await unload_platforms(entry, PLATFORMS)
