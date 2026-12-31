"""The persistent BLE link against a fake Bleak client (no Bluetooth needed)."""

from __future__ import annotations

import asyncio
from unittest.mock import patch

from bleak.backends.device import BLEDevice
import pytest

from custom_components.govee_ble_h6058 import ble
from custom_components.govee_ble_h6058.protocol import (
    build_frame,
    power_frame,
    query_frame,
    scene_frames,
)


class FakeClient:
    """Records writes; answers the status query like an H6058."""

    def __init__(self, disconnected_callback):
        self.is_connected = True
        self.writes: list[bytes] = []
        self._notify = None
        self._disconnected_callback = disconnected_callback

    async def start_notify(self, _uuid, callback):
        self._notify = callback

    async def write_gatt_char(self, uuid, data, response):
        assert uuid == ble.UUID_WRITE
        self.writes.append(bytes(data))
        if self._notify and bytes(data) == query_frame(0x01):
            self._notify(None, bytearray(build_frame(0xAA, 0x01, [0x01, 0x00, 0x5C])))

    async def disconnect(self):
        self.is_connected = False

    def drop(self):
        self.is_connected = False
        self._disconnected_callback(self)


@pytest.fixture
def fast_keepalive():
    with patch.object(ble, "KEEPALIVE_INTERVAL", 0.05):
        yield


async def _start(frames, states, **kwargs):
    clients: list[FakeClient] = []

    async def fake_establish(_cls, _device, _name, disconnected_callback, **_kwargs):
        client = FakeClient(disconnected_callback)
        clients.append(client)
        return client

    link = ble.GoveeBleLink(
        "Test lamp",
        lambda: BLEDevice("A1:B2:C3:D4:E5:F6", "Govee_H6058_E5F6", None),
        on_frame=lambda cmd, payload: frames.append((cmd, payload)),
        on_state=states.append,
        **kwargs,
    )
    patcher = patch.object(ble, "establish_connection", fake_establish)
    patcher.start()
    task = asyncio.create_task(link.run())
    for _ in range(100):
        if link.connected:
            break
        await asyncio.sleep(0.01)
    return link, task, clients, patcher


async def _stop(link, task, patcher):
    await link.async_stop()
    await asyncio.wait_for(task, 2)
    patcher.stop()


async def test_connects_queries_and_parses_replies(fast_keepalive):
    frames, states = [], []
    link, task, clients, patcher = await _start(frames, states)
    try:
        assert link.connected
        assert states == [True]
        await asyncio.sleep(0.2)
        writes = clients[0].writes
        assert writes[0] == query_frame(0x06)  # firmware first
        assert writes[1:4] == [query_frame(0x01), query_frame(0x04), query_frame(0x05, [0x01])]
        assert writes[4] == query_frame(0x07, [0x03])  # hardware version
        assert writes.count(query_frame(0x01)) >= 3  # keep-alive keeps querying
        assert frames[0] == (0x01, bytes([0x01, 0x00, 0x5C]) + bytes(14))
    finally:
        await _stop(link, task, patcher)
    assert states[-1] is False


async def test_brightness_and_colour_are_queried_every_third_keep_alive():
    with patch.object(ble, "KEEPALIVE_INTERVAL", 0.01):
        link, task, clients, patcher = await _start([], [])
        try:
            for _ in range(200):
                if clients[0].writes.count(query_frame(0x04)) == 3:
                    break
                await asyncio.sleep(0.01)
            commands = [write[1] for write in clients[0].writes]
            assert commands[5:15] == [0x01, 0x01, 0x01, 0x04, 0x05] * 2
        finally:
            await _stop(link, task, patcher)


async def test_send_writes_frames(fast_keepalive):
    link, task, clients, patcher = await _start([], [])
    try:
        await link.send([power_frame(True)], gap=0)
        assert power_frame(True) in clients[0].writes
    finally:
        await _stop(link, task, patcher)


async def test_reconnects_after_the_lamp_drops_the_link(fast_keepalive):
    states: list[bool] = []
    with patch.object(ble, "MIN_STABLE_SESSION", 0):
        link, task, clients, patcher = await _start([], states)
        try:
            await asyncio.sleep(0.1)
            clients[0].drop()
            for _ in range(200):
                if len(clients) == 2 and link.connected:
                    break
                await asyncio.sleep(0.01)
            assert len(clients) == 2
            assert link.connected
            assert states[:3] == [True, False, True]
            await link.send([power_frame(False)], gap=0)
            assert power_frame(False) in clients[1].writes
        finally:
            await _stop(link, task, patcher)


async def test_short_sessions_back_off_and_a_stable_one_resets():
    delays: list[int] = []
    link = ble.GoveeBleLink(
        "Test lamp", lambda: BLEDevice("A1:B2:C3:D4:E5:F6", "Govee_H6058_E5F6", None)
    )

    sessions = 0

    async def dropped_at_once(*_args, **_kwargs):
        nonlocal sessions
        sessions += 1
        ble.MIN_STABLE_SESSION = 0 if sessions == 7 else 3.0  # the seventh counts as stable
        client = FakeClient(None)
        client.is_connected = False
        return client

    async def backoff(failures):
        delays.append(ble.RECONNECT_DELAYS[failures - 1])
        if len(delays) == 8:
            await link.async_stop()

    with (
        patch.object(ble, "establish_connection", dropped_at_once),
        patch.object(ble, "MIN_STABLE_SESSION", 3.0),
        patch.object(link, "_backoff", backoff),
    ):
        await asyncio.wait_for(link.run(), 5)
    assert delays == [1, 3, 5, 10, 10, 10, 1, 3]


async def test_send_fails_when_the_lamp_stays_unreachable():
    link = ble.GoveeBleLink("Test lamp", lambda: None)
    with patch.object(ble, "CONNECT_WAIT", 0.05), pytest.raises(ConnectionError):
        await link.send([power_frame(True)])


@pytest.mark.parametrize("confirms", [True, False])
async def test_scene_is_only_selected_after_the_lamp_confirmed_the_upload(
    fast_keepalive, confirms: bool
):
    link, task, clients, patcher = await _start([], [])
    try:
        client = clients[0]
        upload_1, upload_2, select = scene_frames(1133, bytes(20))
        write = client.write_gatt_char

        async def answer(uuid, data, response):
            await write(uuid, data, response)
            if confirms and bytes(data) == upload_2:
                client._notify(None, bytearray(build_frame(0xA3, 0x01)))

        client.write_gatt_char = answer
        with patch.object(ble, "UPLOAD_ACK_WAIT", 0.05):
            if confirms:
                await link.send([upload_1, upload_2, select], gap=0)
            else:
                with pytest.raises(ConnectionError):
                    await link.send([upload_1, upload_2, select], gap=0)
        assert client.writes.count(upload_1) == 1  # not sent again
        assert (select in client.writes) is confirms
        assert link.connected
    finally:
        await _stop(link, task, patcher)


async def test_clock_is_set_on_connect_and_again_later(fast_keepalive):
    count = 0

    def clock() -> bytes:
        nonlocal count
        count += 1
        return build_frame(0x33, 0x09, [count])

    with patch.object(ble, "CLOCK_SYNC_INTERVAL", 0.2):
        link, task, clients, patcher = await _start([], [], clock=clock)
        try:
            await asyncio.sleep(0.1)
            assert clients[0].writes.count(build_frame(0x33, 0x09, [1])) == 1
            assert count == 1
            await asyncio.sleep(0.25)
            assert build_frame(0x33, 0x09, [2]) in clients[0].writes  # built anew
        finally:
            await _stop(link, task, patcher)


async def test_no_clock_for_models_without_timers(fast_keepalive):
    link, task, clients, patcher = await _start([], [])
    try:
        await asyncio.sleep(0.1)
        assert all(write[:2] != b"\x33\x09" for write in clients[0].writes)
    finally:
        await _stop(link, task, patcher)


async def test_release_disconnects_until_the_next_command(fast_keepalive):
    changes = []
    link, task, clients, patcher = await _start([], [], on_released=lambda: changes.append(1))
    try:
        link.release()
        await asyncio.sleep(0.5)
        assert link.released and not link.connected
        assert len(clients) == 1 and not clients[0].is_connected  # does not reconnect

        await asyncio.wait_for(link.send([power_frame(True)], gap=0), 2)
        assert link.connected and not link.released
        assert len(clients) == 2 and power_frame(True) in clients[1].writes
        assert len(changes) == 2

        link.release()
        await asyncio.sleep(0.5)
        link.resume()
        await asyncio.sleep(0.2)
        assert link.connected and len(clients) == 3
    finally:
        await _stop(link, task, patcher)


async def test_stop_while_released(fast_keepalive):
    link, task, _clients, patcher = await _start([], [])
    link.release()
    await asyncio.sleep(0.4)
    await _stop(link, task, patcher)
    assert task.done()
