# Govee BLE H6058 for Home Assistant

[![Validate](https://github.com/ak111pro/ha-govee-ble-h6058/actions/workflows/validate.yml/badge.svg)](https://github.com/ak111pro/ha-govee-ble-h6058/actions/workflows/validate.yml)
[![Tests](https://github.com/ak111pro/ha-govee-ble-h6058/actions/workflows/tests.yml/badge.svg)](https://github.com/ak111pro/ha-govee-ble-h6058/actions/workflows/tests.yml)
[![HACS Custom](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://hacs.xyz)

> [!NOTE]
> **AI-generated.** This integration was written by an AI assistant (Claude, by Anthropic) for
> its owner [@ak111pro](https://github.com/ak111pro). It has been in daily use with a Govee
> H6058 on a real Home Assistant installation since 2026-09-30 (as a private integration, then
> published as this one). Please report problems as issues.

This integration was built specifically for the **Govee H6058** (StarPal Pro portable table
lamp). That model has **no Govee "LAN control" / local API option**, and the cloud route
(govee2mqtt and the Govee cloud API) was too slow for daily use. So this integration talks to
the lamp **directly over Bluetooth**, fully local, and was tuned for this model to work
reliably: it keeps **one persistent connection** open with a small keep-alive query, so
commands reach the lamp at once instead of after the 4-10 s it took to connect for every
command.

## Features

- Set up in the UI: **Bluetooth discovery**, a list of discovered lamps, or a **manual MAC
  address**; one config entry (and device) per lamp, several lamps supported
- **Light** with on/off, brightness, **RGB colour** and **colour temperature** (2200-6500 K)
- H6058 only: the 46 **scenes** of the Govee app and its **music mode** (soft and dynamic, with
  sensitivity) as light effects
- H6058 only: **sleep timer** and **wake-up timer**, stored in the lamp like in the Govee app
- **Persistent BLE link** with a keep-alive every 3 s and automatic reconnect with back-off
  (the H6058 closes an idle connection after about 8-11 s)
- The light **follows the lamp's real power state** (physical button, after a restart); after
  a command the commanded state is held for a few seconds, so a reply already in flight cannot
  flip it back
- The light turns **unavailable** when the BLE link has been down for 45 s (short reconnects
  do not make it flap) and available again as soon as the link is back
- H6058 only: **battery**, **charging** and **plugged in** sensors (diagnostic), read from the
  same keep-alive reply
- H6058 only: **battery saver** switch, the same setting as in the Govee app
- **Firmware and hardware version** on the device page
- English and German translations, diagnostics download (MAC address redacted)

## Supported models

| Model | Status | Notes |
| --- | --- | --- |
| H6058 | **Tested** | Daily use by the maintainer; light, battery, charging, plugged in |
| H6008 | Untested | Same colour mode (0x0D) and 0-100 brightness per the reference projects |
| H613A | Untested | Same colour mode (0x0D) and 0-100 brightness per the reference projects |
| H613D | Untested | Same colour mode (0x0D) and 0-100 brightness per the reference projects |
| H6159 | Untested | 0x0D colour mode is documented for the second hardware revision ("H6159r2"), with 0-255 brightness; the first revision may need a different colour mode |

The untested models use exactly the same code path as the H6058 (except the brightness scale
listed above). They are mains-powered, so they get only the light, no battery entities.

**Please report how your lamp behaves**, whether it works or not: open a
[Device report](https://github.com/ak111pro/ha-govee-ble-h6058/issues/new?template=device_report.yml)
with the model, firmware, what works and what fails, and a debug log. Reports decide which
models get marked as supported. Other Govee models are not discovered and not offered; if you
have one that uses the same protocol, a device report is welcome too.

## Installation

### Marketplace (custom repository)

1. In the Marketplace (formerly HACS) open the three-dot menu, choose **Custom repositories**.
2. Add `https://github.com/ak111pro/ha-govee-ble-h6058` with category **Integration**.
3. Search for **Govee BLE H6058**, download it and restart Home Assistant.

### Manual

Copy the folder `custom_components/govee_ble_h6058` of this repository into the
`custom_components` folder of your Home Assistant configuration and restart Home Assistant.

Requires Home Assistant 2026.12.0 or newer.

## Setup

- **Discovery:** once the lamp is in Bluetooth range, Home Assistant shows a discovered
  *Govee_H6058_XXXX* card under **Settings > Devices & services**. Click **Add** and confirm.
- **By hand:** **Settings > Devices & services > Add integration > Govee BLE H6058**. Pick one
  of the discovered lamps, or enter the MAC address and choose the model. The last four
  characters of the advertised name are the end of the MAC address.

Close the Govee app first: the lamp accepts only one Bluetooth connection at a time.

The device is named like the lamp's advertisement (for example *Govee H6058 E5F6*); rename it
on the device page and Home Assistant offers to rename the entity ids as well.

## Bluetooth requirements

- A **local Bluetooth adapter** of the Home Assistant host, or an **ESPHome Bluetooth proxy
  with active connections** (`bluetooth_proxy: active: true`) in range of the lamp. Passive
  proxies only see the advertisements and cannot control the lamp.
- The integration holds **one connection slot** of that adapter or proxy permanently.
- Because the lamp is connected the whole time, it **stops advertising**: it does not show up
  on Home Assistant's Bluetooth advertisement monitor or map while the integration runs. That
  is expected and not a fault.

## Entities

| Entity | Type | Description |
| --- | --- | --- |
| *(device name)* | light | On/off, brightness, RGB, colour temperature; H6058 also scenes and music mode (effects) |
| Battery | sensor (diagnostic) | H6058 only. Level in steps of 20 %: the lamp reports only six levels (0-5), like the coarse icon in the Govee app. Attributes `raw_status_byte`, `charge_state` (`charging` / `full` / `unplugged`), `charging` |
| Charging | binary sensor (diagnostic) | H6058 only. Matches the Govee app's charging icon |
| Plugged in | binary sensor (diagnostic) | H6058 only. External power connected; plugged in and not charging means full |
| Bluetooth connection | switch (configuration) | Off releases the lamp, so the Govee app can connect. Any command from Home Assistant turns it on again. Stays off after a restart |
| Battery saver | switch (configuration) | H6058 only. The Govee app's battery saver mode; shows the setting the lamp reports |
| Music sensitivity | number (configuration) | H6058 only. 0-99; used at once in music mode, otherwise the next time it starts |
| Sleep timer | switch | H6058 only. Dims the lamp from its current brightness to off |
| Sleep timer duration | number (configuration) | H6058 only. In minutes |
| Wake-up timer | switch | H6058 only. Brightens the lamp up to the wake-up time; repeat days can only be set in the Govee app |
| Wake-up time, fade, brightness | time and numbers (configuration) | H6058 only. Settings of the wake-up timer. The fade (10 minutes or more) ends at the wake-up time, so set the timer at least that far ahead. The lamp's clock is set on every connection and then hourly |

Everything except *Battery* and *Bluetooth connection* turns unavailable when the lamp has been out of reach for 45 seconds.
*Battery* keeps the last level, so you can still see it when the lamp has run empty.

Brightness, colour and scene are read back from the lamp while it is on, right after connecting
and then about every 9 seconds. So they are also right after a restart, or when they were changed with the
lamp's button. Tested on the H6058 only; a lamp that does not answer these queries keeps showing
the last values Home Assistant set.

## Limitations

- **One controller at a time.** While Home Assistant holds the connection, the Govee app
  cannot connect to the lamp over Bluetooth (and vice versa). Turn off *Bluetooth
  connection* when you need the app.
- **Responsiveness over battery runtime** (H6058 on battery): the lamp stays connected all the
  time so every command lands at once. That keeps its Bluetooth radio busy, so the battery runs
  down somewhat faster than on an unconnected lamp. This is a deliberate choice.
- No segment control, no own (DIY) scenes. The scene list is built in; scenes Govee adds later
  show up as *Scene* and their number.
- The battery value moves in steps of 20 %, because the lamp reports only six levels.

## Privacy

Everything stays local between Home Assistant and the lamp. The integration contacts no
external service and has no telemetry or analytics. You can block the lamp's internet access
in your router; Bluetooth control keeps working.

## Development

```bash
python3.14 -m venv .venv && . .venv/bin/activate
pip install -r requirements_test.txt
pytest
ruff check custom_components tests && ruff format --check custom_components tests
```

The test harness runs on Home Assistant 2026.12.3, which needs Python 3.14. The tests use a
mocked Bluetooth link and never connect to a real lamp.

## Credits

Thank you to the people whose work made this possible:

- **[Beshelmek/govee_ble_lights](https://github.com/Beshelmek/govee_ble_lights)** (MIT,
  Copyright (c) 2021 Vladimir Votyakov). This integration started as a fork of it. Taken: the
  20-byte frame format with XOR checksum, the command bytes for power, brightness and colour,
  the GATT characteristic and the structure of the original Home Assistant integration. It was
  then rewritten for a single model class (persistent link, colour temperature, battery).
- **[hardcpp/GoveeBleMqttServer](https://github.com/hardcpp/GoveeBleMqttServer)** (MIT,
  Copyright (c) 2022 HardCPP). Taken: colour mode **0x0D** for RGBWW lamps with its payload
  layout (RGB, Kelvin as two bytes, white RGB), the 0-100 brightness scale of this model class
  and the list of models that use this mode (H6008, H613A, H613D, H6159r2). The white tone is
  computed with Tanner Helland's Kelvin-to-RGB algorithm, which that project uses as well.
- **[gilcu3/govee-btled-H613B](https://github.com/gilcu3/govee-btled-H613B)** (Apache-2.0).
  Independently confirmed mode 0x0D and the colour-temperature frame from captured app
  traffic, and documented the 0xAA status queries and replies (power state, brightness,
  colour, firmware) used for the keep-alive. No code was copied.

The battery, charging and plugged-in decoding of the H6058 status byte and the lamp's idle
timeout were measured on a real lamp for this project.

## Disclaimer

This project is AI-generated (see the notice at the top). It is not affiliated with, endorsed
by or connected to Govee or Shenzhen Intellirocks Tech. Co., Ltd. Govee is a trademark of its
owner. Use at your own risk.

## License

[MIT](LICENSE). The original MIT notices of the projects this one is based on are kept in the
license file.
