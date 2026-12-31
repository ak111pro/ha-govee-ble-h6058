"""Frame building, checksums and reply decoding."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from custom_components.govee_ble_h6058.const import MODELS, model_from_name
from custom_components.govee_ble_h6058.protocol import (
    ColorReading,
    MusicReading,
    SceneReading,
    SleepTimer,
    WakeUpTimer,
    battery_saver_frame,
    brightness_frame,
    build_frame,
    checksum,
    clock_frame,
    color_temp_frame,
    decode_brightness,
    decode_color,
    decode_firmware,
    decode_hardware,
    decode_music,
    decode_scene,
    decode_sleep,
    decode_status,
    decode_wake_up,
    kelvin_to_rgb,
    music_frame,
    parse_frame,
    power_frame,
    query_frame,
    rgb_frame,
    scene_frames,
)
from custom_components.govee_ble_h6058.scenes import SCENES


def test_frame_is_20_bytes_with_xor_checksum():
    frame = build_frame(0x33, 0x01, [0x01])
    assert len(frame) == 20
    assert frame[:3] == bytes([0x33, 0x01, 0x01])
    assert frame[3:19] == bytes(16)
    assert frame[19] == checksum(frame[:19]) == 0x33 ^ 0x01 ^ 0x01


def test_payload_too_long():
    with pytest.raises(ValueError):
        build_frame(0x33, 0x05, range(18))


@pytest.mark.parametrize(
    ("on", "expected"),
    [
        (True, "3301010000000000000000000000000000000033"),
        (False, "3301000000000000000000000000000000000032"),
    ],
)
def test_power(on, expected):
    assert power_frame(on).hex() == expected


@pytest.mark.parametrize(
    ("ha", "maximum", "lamp"),
    [
        (255, 100, 100),
        (128, 100, 50),  # verified on the H6058: 50 % on the lamp
        (26, 100, 10),
        (51, 100, 20),
        (1, 100, 1),  # never 0
        (0, 100, 1),
        (255, 255, 255),
        (128, 255, 128),
    ],
)
def test_brightness_scaling(ha, maximum, lamp):
    frame = brightness_frame(ha, maximum)
    assert frame[:2] == bytes([0x33, 0x04])
    assert frame[2] == lamp
    assert frame[19] == checksum(frame[:19])


def test_rgb_red_matches_the_frame_verified_on_the_lamp():
    assert rgb_frame(255, 0, 0).hex().upper() == "33050DFF000000000000000000000000000000C4"


def test_color_temp_layout():
    frame = color_temp_frame(4000)
    assert frame[:6] == bytes([0x33, 0x05, 0x0D, 0xFF, 0xFF, 0xFF])
    assert frame[6:8] == (4000).to_bytes(2, "big")
    assert tuple(frame[8:11]) == kelvin_to_rgb(4000)
    assert frame[19] == checksum(frame[:19])


def test_color_temp_2700():
    # Warm white as sent to the H6058 (2700 K = 0x0A8C).
    assert color_temp_frame(2700).hex().upper() == "33050DFFFFFF0A8CFFA65700000000000000004C"


@pytest.mark.parametrize(
    ("kelvin", "expected"),
    [
        (6600, (255, 255, 255)),
        (6500, (255, 254, 250)),
        (4000, (255, 205, 166)),
        (2700, (255, 166, 87)),
        (2200, (255, 146, 39)),
        (1000, (255, 67, 0)),
    ],
)
def test_kelvin_to_rgb(kelvin, expected):
    # Same values as the integration this one was built from (Tanner Helland's algorithm).
    assert kelvin_to_rgb(kelvin) == expected


def test_kelvin_to_rgb_warm_is_redder_than_cold():
    warm, cold = kelvin_to_rgb(2200), kelvin_to_rgb(6500)
    assert warm[2] < cold[2]
    assert all(0 <= c <= 255 for c in warm + cold)


def test_query_and_parse_roundtrip():
    assert query_frame(0x01).hex() == "aa010000000000000000000000000000000000ab"
    reply = build_frame(0xAA, 0x01, [0x01, 0x00, 0x5C])
    assert parse_frame(reply) == (0x01, bytes([0x01, 0x00, 0x5C]) + bytes(14))


def test_parse_rejects_bad_frames():
    good = build_frame(0xAA, 0x01, [0x01])
    assert parse_frame(good[:19]) is None
    assert parse_frame(build_frame(0x33, 0x01, [0x01])) is None
    assert parse_frame(good[:19] + bytes([good[19] ^ 0xFF])) is None


@pytest.mark.parametrize(
    ("raw", "power", "battery", "charging", "plugged", "state"),
    [
        # Readings taken on a real H6058.
        ("00005c", False, 100, False, True, "full"),
        ("010050", True, 100, False, False, "unplugged"),
        ("0100d4", True, 100, True, True, "charging"),
        ("010040", True, 80, False, False, "unplugged"),
        # Another H6058, charging from nearly empty.
        ("000084", False, 0, True, True, "charging"),
        ("000094", False, 20, True, True, "charging"),
        ("0000a4", False, 40, True, True, "charging"),
    ],
)
def test_decode_status(raw, power, battery, charging, plugged, state):
    status = decode_status(bytes.fromhex(raw) + bytes(14))
    assert status.power is power
    assert status.battery == battery
    assert status.charging is charging
    assert status.plugged is plugged
    assert status.charge_state == state


def test_battery_saver_frames_match_the_app():
    """Captured from the Govee app on an H6058 (firmware 1.01.11)."""
    assert battery_saver_frame(True) == bytes.fromhex("331601" + "00" * 16 + "24")
    assert battery_saver_frame(False) == bytes.fromhex("331600" + "00" * 16 + "25")


@pytest.mark.parametrize(
    ("raw", "saver"), [("00009401", True), ("00009400", False), ("00009407", None)]
)
def test_decode_battery_saver(raw, saver):
    assert decode_status(bytes.fromhex(raw) + bytes(13)).battery_saver is saver


def test_decode_status_unknown_values():
    status = decode_status(bytes([0x07, 0x00, 0x7F]) + bytes(14))
    assert status.power is None
    assert status.battery is None


def test_decode_brightness():
    assert decode_brightness(bytes.fromhex("32") + bytes(16)) == 50
    assert decode_brightness(b"") is None


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # Replies captured from an H6058 (firmware 1.01.11).
        ("0dffffff0960ffa23c", ColorReading((255, 255, 255), 2400)),
        ("0dffffff0fa0ffcda6", ColorReading((255, 255, 255), 4000)),
        ("0dff00000000", ColorReading((255, 0, 0), 0)),
        # Not a reading: nothing set, another colour mode, too short.
        ("0d0000000000", None),
        ("05ff00000000", None),
        ("0dff00", None),
    ],
)
def test_decode_color(raw, expected):
    assert decode_color(bytes.fromhex(raw)) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        # Recorded from the Govee app with an H6058 (firmware 1.01.11).
        (
            "Aurora",
            [
                "a3000102018301ffecff28000432ff3200ffff1c",
                "a3ff0064ff9696ff000000000000000000000038",
                "3305046d0400000000000000000000000000005b",
            ],
        ),
        (  # fits in one frame, but the app sends two
            "Reading",
            [
                "a3000102018301ff00ff000001ff96640000002f",
                "a3ff00000000000000000000000000000000005c",
                "3305045e04000000000000000000000000000068",
            ],
        ),
    ],
)
def test_scene_frames(name, expected):
    scene = SCENES["H6058"][name]
    assert [frame.hex() for frame in scene_frames(scene.code, scene.params)] == expected


def test_long_scene_frames():
    """First, second and last upload frame of the app's Fireworks scene."""
    scene = SCENES["H6058"]["Fireworks"]
    frames = [frame.hex() for frame in scene_frames(scene.code, scene.params)]
    assert len(frames) == 12
    assert frames[0] == "a300010b019512fff0006400ffffff0000ffffbb"
    assert frames[1] == "a301960200ffffff0000fff7ff0100ffffff00c0"
    assert frames[10] == "a3ff8b00ff0000ffff1e02008b00ff0000000040"
    assert frames[11] == "3305045d0400000000000000000000000000006b"


def test_music_frames():
    assert music_frame(99, soft=True).hex() == "33050f046301000000000000000000000000005f"
    assert music_frame(99, soft=False).hex() == "33050f046300000000000000000000000000005e"
    assert music_frame(10, soft=False).hex() == "33050f040a000000000000000000000000000037"
    assert music_frame(150, soft=False) == music_frame(99, soft=False)
    assert decode_music(music_frame(58, soft=True)[2:19]) == MusicReading(58, True)
    assert decode_music(bytes.fromhex("0dffffff0960")) is None


def test_sleep_timer():
    timer = SleepTimer(on=True, brightness=100, minutes=130)
    assert timer.frame().hex() == "3311016482820000000000000000000000000047"
    assert decode_sleep(timer.frame()[2:19]) == timer
    assert decode_sleep(bytes.fromhex("001e0f0f")) == SleepTimer(False, 30, 15)


def test_wake_up_timer():
    timer = WakeUpTimer(on=True, brightness=100, hour=19, minute=5, repeat=0x80, fade=12)
    assert timer.frame().hex() == "331201641305800c0000000000000000000000de"
    assert decode_wake_up(timer.frame()[2:19]) == timer
    # Never used: 0xFF as the state.
    unused = decode_wake_up(bytes.fromhex("ff640000800a"))
    assert unused == WakeUpTimer(False, 100, 0, 0, 0x80, 10)
    assert decode_wake_up(bytes.fromhex("ff64ffff800a")) is None


def test_clock_frame():
    now = datetime(2026, 12, 31, 0, 22, 16, tzinfo=timezone(timedelta(hours=-6)))
    assert clock_frame(now).hex() == "33090016100401fa001f0cea0798f4356b00000f"


def test_every_scene_is_unique_and_can_be_sent():
    scenes = SCENES["H6058"]
    assert len(scenes) == len({scene.code for scene in scenes.values()}) == 46
    for scene in scenes.values():
        *upload, select = scene_frames(scene.code, scene.params)
        data = b"".join(frame[2:19] for frame in upload)
        assert data[:3] == bytes([0x01, len(upload), 0x01])
        assert len(upload) >= 2
        assert data[3:].startswith(scene.params) and not any(data[3 + len(scene.params) :])
        assert upload[-1][1] == 0xFF
        assert decode_scene(select[2:19]) == SceneReading(scene.code)


def test_decode_scene_ignores_other_modes():
    assert decode_scene(bytes.fromhex("0dffffff0960")) is None
    assert decode_scene(b"\x04") is None


def test_decode_hardware():
    assert decode_hardware(b"\x033.02.02" + bytes(9)) == "3.02.02"
    assert decode_hardware(b"\x063.02.02" + bytes(9)) is None


def test_decode_firmware():
    assert decode_firmware(b"1.01.11" + bytes(10)) == "1.01.11"
    assert decode_firmware(bytes(17)) is None


@pytest.mark.parametrize(
    ("name", "model"),
    [
        ("Govee_H6058_E5F6", "H6058"),
        ("ihoment_H6159_1A2B", "H6159"),
        ("GBK_H613A_0001", "H613A"),
        ("govee_h613d_0001", "H613D"),
        ("Govee_H617C_AABB", None),
        ("Govee_H60580_1234", None),
        ("H6058", None),
        (None, None),
    ],
)
def test_model_from_name(name, model):
    assert model_from_name(name) == model


def test_only_h6058_is_tested_and_has_a_battery():
    assert [m for m, info in MODELS.items() if info.tested] == ["H6058"]
    assert [m for m, info in MODELS.items() if info.has_battery] == ["H6058"]
