# Changelog

## Unreleased

### Added

- **Bluetooth connection** switch: off releases the lamp for the Govee app, and the next command
  from Home Assistant connects again.
- H6058 only: **Battery saver** switch for the battery saver mode of the Govee app. It shows the
  setting the lamp reports, so it also follows a change made in the app.
- H6058 only: the 46 **scenes** of the Govee app as light effects. The effect *off* goes back to the
  colour from before the scene.
- H6058 only: **music mode** (soft and dynamic) as light effects, with a **Music sensitivity**
  setting.
- H6058 only: **sleep timer** and **wake-up timer** with their settings. The lamp's clock follows Home
  Assistant's time: it is set on every connection and then hourly.
- **Hardware version** on the device page.

### Fixed

- **Battery** showed the raw status bits as a percentage, for example 4 % and 20 % on neighbouring
  levels and 92 % when full. It now shows the level the lamp reports, in steps of 20 %: a full
  battery reads 100 %.

## 0.2.0 – 2026-12-22

### Added

- Brightness and colour are read back from the lamp, so they are right after a restart and follow
  the lamp's own button (#3, by @henniiiing).

### Changed

- Requires Home Assistant 2026.12.0 or newer. On an older version, stay on the current release.
- *Charging* and *Plugged in* now turn unavailable, like the light, when the lamp has been out of
  reach for 45 s, instead of keeping their last value forever. *Battery* keeps the last level.

### Fixed

- A command that had to wait for a reconnect no longer shows the light in its old on/off state
  for a few seconds after it reached the lamp.
- A failed command no longer leaves the light on a brightness or colour that never reached the
  lamp.
- When the lamp drops the connection right after connecting, the pause between attempts now grows
  from 1 s to 10 s instead of staying at 1 s.

## 0.1.1 – 2026-12-01

### Fixed

- The light now turns **unavailable** when the BLE link to the lamp has been down for 45 s,
  instead of keeping its last (assumed) state forever. It becomes available again as soon as the
  link is back; reconnects shorter than 45 s do not change it.
- A config entry with an unsupported model now fails permanently with a clear message instead of
  retrying setup forever.
- Unloading removes the entities first and closes the BLE link only when that succeeded.

## 0.1.0 – 2026-10-28

First public release. Built from a private single-lamp integration that has controlled a Govee
H6058 on a Home Assistant 2026.9/2026.10 installation since 2026-09-30, and on this integration
since 2026-10-28.

### Added

- Local Bluetooth control of the **Govee H6058**: on/off, brightness (0-100 scale of the lamp),
  RGB colour and colour temperature (2200-6500 K) in colour mode 0x0D.
- **Persistent BLE link**: one connection with a read-only keep-alive every 3 s and automatic
  reconnect with back-off, so commands are instant (the lamp closes idle connections after
  about 8-11 s).
- The light follows the lamp's reported power state (physical button, restarts); the commanded
  state is held for 3.5 s after each command so a stale reply cannot flip it back.
- H6058 only: **Battery**, **Charging** and **Plugged in** diagnostic entities decoded from the
  status reply.
- Firmware version on the device page (looked up within the config entry on HA 2026.10+, where the
  old lookup by identifier is deprecated).
- Config flow with **Bluetooth discovery** (`Govee_`, `ihoment_` and `GBK_` names of the
  supported models), a list of discovered lamps and **manual MAC entry**; one entry per lamp,
  unique id = MAC address.
- **Untested** models H6008, H613A, H613D and H6159 on the same code path, with a *Device
  report* issue template to report results.
- English and German translations, diagnostics download (MAC address redacted), brand icons.

### Changed (compared with the private integration)

- New domain `govee_ble_h6058` (was `govee_ble_lights`); nothing is hardcoded any more (address,
  name, area).
- Scenes/effects removed: the H6058 has no scene data, so the effect list was always empty.
