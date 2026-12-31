"""Govee BLE frame format and command builders. No Home Assistant imports.

Every frame is 20 bytes: a head byte (0x33 command, 0xAA query/reply), a command byte, the
payload, zero padding and an XOR checksum over the first 19 bytes.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
import math

HEAD_COMMAND = 0x33
HEAD_QUERY = 0xAA
HEAD_UPLOAD = 0xA3

CMD_POWER = 0x01
CMD_BRIGHTNESS = 0x04
CMD_COLOR = 0x05
CMD_FIRMWARE = 0x06
CMD_VERSIONS = 0x07
CMD_CLOCK = 0x09
CMD_SLEEP = 0x11
CMD_WAKE_UP = 0x12
CMD_BATTERY_SAVER = 0x16

# The battery level in the status byte runs from 0 to this.
BATTERY_LEVELS = 5

# Colour mode "manual 2" of the RGBWW lamps: RGB and colour temperature in one command.
MODE_RGBWW = 0x0D
# Colour mode "scene": an animation of the Govee app, selected by its code.
MODE_SCENE = 0x04
# Colour mode "music": the lamp follows its microphone.
MODE_MUSIC = 0x0F
MUSIC_SENSITIVITY_MAX = 99

# Selector of the 0xAA 0x07 query.
VERSION_HARDWARE = 0x03


def checksum(data: Iterable[int]) -> int:
    """XOR of all bytes."""
    value = 0
    for byte in data:
        value ^= byte
    return value & 0xFF


def build_frame(head: int, cmd: int, payload: Iterable[int] = ()) -> bytes:
    """Build a 20-byte frame: head, cmd, payload, zero padding, XOR checksum."""
    body = bytes([head & 0xFF, cmd & 0xFF]) + bytes(payload)
    if len(body) > 19:
        raise ValueError("payload too long")
    body += bytes(19 - len(body))
    return body + bytes([checksum(body)])


def parse_frame(data: bytes) -> tuple[int, bytes] | None:
    """Return (cmd, 17-byte payload) for a valid 0xAA reply, else None."""
    if len(data) != 20 or data[0] != HEAD_QUERY:
        return None
    if checksum(data[:19]) != data[19]:
        return None
    return data[1], bytes(data[2:19])


def query_frame(cmd: int, payload: Iterable[int] = ()) -> bytes:
    """Read-only query; the lamp answers with a 0xAA frame of the same command."""
    return build_frame(HEAD_QUERY, cmd, payload)


def power_frame(on: bool) -> bytes:
    """Switch the lamp on or off."""
    return build_frame(HEAD_COMMAND, CMD_POWER, [0x01 if on else 0x00])


def battery_saver_frame(on: bool) -> bytes:
    """Switch the battery saver mode on or off (H6058, captured from the Govee app)."""
    return build_frame(HEAD_COMMAND, CMD_BATTERY_SAVER, [0x01 if on else 0x00])


def lamp_brightness(brightness: int, brightness_max: int) -> int:
    """Brightness from Home Assistant's 1-255 scale to the lamp's 1-`brightness_max` scale.

    Never 0, so the lowest Home Assistant brightness stays the lamp's lowest step.
    """
    brightness = max(0, min(255, int(brightness)))
    return max(1, min(brightness_max, round(brightness / 255 * brightness_max)))


def brightness_frame(brightness: int, brightness_max: int) -> bytes:
    """Set the brightness, given on Home Assistant's 1-255 scale."""
    return build_frame(HEAD_COMMAND, CMD_BRIGHTNESS, [lamp_brightness(brightness, brightness_max)])


def rgb_frame(red: int, green: int, blue: int) -> bytes:
    """RGB colour in mode 0x0D."""
    return build_frame(HEAD_COMMAND, CMD_COLOR, [MODE_RGBWW, red & 0xFF, green & 0xFF, blue & 0xFF])


def kelvin_to_rgb(kelvin: int) -> tuple[int, int, int]:
    """Approximate RGB of a colour temperature (Tanner Helland's algorithm)."""
    temp = max(1000, min(40000, kelvin)) / 100.0

    if temp <= 66:
        red = 255.0
        green = 99.4708025861 * math.log(temp) - 161.1195681661
    else:
        red = 329.698727446 * ((temp - 60) ** -0.1332047592)
        green = 288.1221695283 * ((temp - 60) ** -0.0755148492)

    if temp >= 66:
        blue = 255.0
    elif temp <= 19:
        blue = 0.0
    else:
        blue = 138.5177312231 * math.log(temp - 10) - 305.0447927307

    return tuple(int(max(0, min(255, c))) for c in (red, green, blue))  # type: ignore[return-value]


def color_temp_frame(kelvin: int) -> bytes:
    """White at a colour temperature in mode 0x0D.

    Layout: RGB forced to white, Kelvin as two bytes (big endian), then the white tone as RGB.
    """
    kelvin = max(0, min(0xFFFF, int(kelvin)))
    white = kelvin_to_rgb(kelvin)
    return build_frame(
        HEAD_COMMAND,
        CMD_COLOR,
        [MODE_RGBWW, 0xFF, 0xFF, 0xFF, (kelvin >> 8) & 0xFF, kelvin & 0xFF, *white],
    )


def scene_frames(code: int, params: bytes) -> list[bytes]:
    """Upload the animation of a scene and select it.

    The upload is split over 0xA3 frames: a sequence number (0xFF on the last one) and 17 bytes
    of data, which start with 0x01, the number of frames (at least 2) and the upload type 0x01.
    Other Govee models use type 0x02; the H6058 stops responding after that one.
    """
    count = max(2, -(-(len(params) + 3) // 17))
    data = bytes([0x01, count, 0x01]) + params
    frames = [
        build_frame(HEAD_UPLOAD, 0xFF if i == count - 1 else i, data[i * 17 : (i + 1) * 17])
        for i in range(count)
    ]
    frames.append(build_frame(HEAD_COMMAND, CMD_COLOR, [MODE_SCENE, code & 0xFF, code >> 8]))
    return frames


def is_upload_end(frame: bytes) -> bool:
    """The last frame of an upload; the lamp confirms the upload after it."""
    return frame[0] == HEAD_UPLOAD and frame[1] == 0xFF


def is_upload_ack(data: bytes) -> bool:
    """The lamp's confirmation of an upload."""
    return bytes(data) == build_frame(HEAD_UPLOAD, 0x01)


def music_frame(sensitivity: int, soft: bool) -> bytes:
    """Music mode, soft or dynamic, with a microphone sensitivity of 0-99."""
    sensitivity = max(0, min(MUSIC_SENSITIVITY_MAX, sensitivity))
    return build_frame(HEAD_COMMAND, CMD_COLOR, [MODE_MUSIC, 0x04, sensitivity, int(soft)])


def clock_frame(now: datetime) -> bytes:
    """Set the lamp's clock, which the wake-up timer runs on. `now` needs a time zone."""
    offset = int(now.utcoffset().total_seconds()) // 60  # type: ignore[union-attr]
    return build_frame(
        HEAD_COMMAND,
        CMD_CLOCK,
        [
            *(now.hour, now.minute, now.second, now.isoweekday(), 0x01),
            *(int(offset / 60) & 0xFF, abs(offset) % 60, now.day, now.month),
            *now.year.to_bytes(2, "little"),
            *int(now.timestamp()).to_bytes(4, "little"),
        ],
    )


@dataclass(frozen=True)
class SleepTimer:
    """Sleep timer: dims from `brightness` (percent) to off over `minutes`."""

    on: bool
    brightness: int
    minutes: int

    def frame(self) -> bytes:
        """Command that sets the timer; the minutes left start at the full time."""
        return build_frame(
            HEAD_COMMAND, CMD_SLEEP, [int(self.on), self.brightness, self.minutes, self.minutes]
        )


def decode_sleep(payload: bytes) -> SleepTimer:
    """Decode the payload of a 0xAA 0x11 reply."""
    return SleepTimer(payload[0] == 1, payload[1], payload[2])


@dataclass(frozen=True)
class WakeUpTimer:
    """Wake-up timer: brightens to `brightness` (percent) over `fade` minutes."""

    on: bool
    brightness: int
    hour: int
    minute: int
    repeat: int  # kept as the lamp reports it; 0x80 is "never"
    fade: int

    def frame(self) -> bytes:
        """Command that sets the timer."""
        return build_frame(
            HEAD_COMMAND,
            CMD_WAKE_UP,
            [int(self.on), self.brightness, self.hour, self.minute, self.repeat, self.fade],
        )


def decode_wake_up(payload: bytes) -> WakeUpTimer | None:
    """Decode the payload of a 0xAA 0x12 reply. A never used timer has 0xFF as its state."""
    timer = WakeUpTimer(payload[0] == 1, *payload[1:6])
    return timer if timer.hour < 24 and timer.minute < 60 else None


@dataclass(frozen=True)
class StatusReading:
    """Decoded reply to the 0xAA 0x01 query."""

    power: bool | None
    # Third payload byte, only meaningful on battery lamps (H6058).
    status_byte: int
    battery: int | None
    charging: bool
    plugged: bool
    # Fourth payload byte, only meaningful on battery lamps (H6058).
    battery_saver: bool | None

    @property
    def charge_state(self) -> str:
        """'charging', 'full' (plugged in, not charging) or 'unplugged'."""
        if self.charging:
            return "charging"
        return "full" if self.plugged else "unplugged"


def decode_status(payload: bytes) -> StatusReading:
    """Decode the payload of a 0xAA 0x01 reply.

    Byte 0 is the power state (1 on, 0 off). On the H6058 byte 2 is a status byte, measured
    on a real lamp: bit 7 = charging, bits 4-6 = battery level 0-5, bit 3 = full, bit 2 =
    external power connected. A nearly empty lamp on the charger counts up 0x84, 0x94, 0xA4 and
    a full one reads 0x5C. The H1741 lamp uses the same layout (krobipd/ioBroker.govee-smart).
    Byte 3 is the battery saver mode (1 on, 0 off).
    """
    power = bool(payload[0]) if payload[0] in (0, 1) else None
    status = payload[2]
    level = (status >> 4) & 0x07
    return StatusReading(
        power=power,
        status_byte=status,
        battery=level * 100 // BATTERY_LEVELS if level <= BATTERY_LEVELS else None,
        charging=bool(status & 0x80),
        plugged=bool(status & 0x04),
        battery_saver=bool(payload[3]) if payload[3] in (0, 1) else None,
    )


def decode_brightness(payload: bytes) -> int | None:
    """Brightness of a 0xAA 0x04 reply, on the lamp's own 0-brightness_max scale.

    Payload byte 0 carries the value (confirmed on real lamps for this model class: 54 %
    reads back as 0x36, 100 % as 0x64). None when the reply is empty.
    """
    return payload[0] if payload else None


@dataclass(frozen=True)
class ColorReading:
    """Decoded reply to the 0xAA 0x05 query, colour mode 0x0D layout."""

    rgb: tuple[int, int, int]
    kelvin: int


def decode_color(payload: bytes) -> ColorReading | None:
    """Decode the payload of a 0xAA 0x05 reply.

    Byte 0 must be the 0x0D colour mode, bytes 1-3 carry the RGB colour and bytes 4-5 the
    colour temperature in Kelvin (big endian) -- the same layout `color_temp_frame()`
    writes. An all-zero reply (lamp off, or no colour set yet) is not a reading.
    """
    if len(payload) < 6 or payload[0] != MODE_RGBWW:
        return None
    rgb = (payload[1], payload[2], payload[3])
    kelvin = (payload[4] << 8) | payload[5]
    if rgb == (0, 0, 0) and kelvin == 0:
        return None
    return ColorReading(rgb=rgb, kelvin=kelvin)


@dataclass(frozen=True)
class SceneReading:
    """Decoded reply to the 0xAA 0x05 query while the lamp shows a scene."""

    code: int


def decode_scene(payload: bytes) -> SceneReading | None:
    """Decode the payload of a 0xAA 0x05 reply in scene mode: the code, little endian."""
    if len(payload) < 3 or payload[0] != MODE_SCENE:
        return None
    return SceneReading(payload[1] | payload[2] << 8)


@dataclass(frozen=True)
class MusicReading:
    """Decoded reply to the 0xAA 0x05 query in music mode."""

    sensitivity: int
    soft: bool


def decode_music(payload: bytes) -> MusicReading | None:
    """Decode the payload of a 0xAA 0x05 reply in music mode."""
    if len(payload) < 4 or payload[0] != MODE_MUSIC:
        return None
    return MusicReading(payload[2], payload[3] == 1)


def decode_hardware(payload: bytes) -> str | None:
    """Hardware version of a 0xAA 0x07 0x03 reply, for example '3.02.02'."""
    return decode_firmware(payload[1:]) if payload[:1] == bytes([VERSION_HARDWARE]) else None


def decode_firmware(payload: bytes) -> str | None:
    """ASCII version string of a 0xAA 0x06 reply, for example '1.01.11'."""
    text = bytes(payload).split(b"\x00")[0].decode("ascii", errors="ignore").strip()
    return text if text and text.isprintable() else None
