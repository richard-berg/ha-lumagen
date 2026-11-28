# Product

`ha-lumagen` is a Home Assistant custom integration for a Lumagen Radiance Pro video processor.

## Scope

A thin wrapper over [`aiolumagen`](../aiolumagen). All Lumagen protocol work — parsing, command formatting, state tracking, polling, reconnection — lives in the library. This integration owns:

- Home Assistant lifecycle (`async_setup_entry`, platform forwarding, unload)
- Config flow (port selection from HA's serial dropdown, device-info validation via `ZQS01`)
- Coordinator (wraps `aiolumagen.LumagenClient`, surfaces state to entities)
- Entities: media player, remote, binary sensors, sensors, buttons, selects, switches, numbers, update
- Services and translations/strings

## Topology

```
Home Assistant              Lumagen Radiance Pro
  │                              ▲
  │  (HA's native serial_proxy)  │
  ▼                              │
ESPHome integration ─── esphome://host:6053/?port_name=Lumagen&key=...
  │                              │
  ▼                              │
esphome-lumagen firmware         │
  │                              │
  └── USB host → USB-B ──────────┘
      (ESP32-S3 drives the FT232R inside the Lumagen)
```

Direct serial from the HA host also works — either a USB-B cable to the same FT232R, or RS-232 to the DB9. Same dropdown, same flow.

## Requirements

- **Home Assistant 2026.5+** (required for native `serial_proxy` surfacing in the `usb` integration — older versions won't show the proxied port in the dropdown)
- Either the `esphome-lumagen` bridge (adopted in HA's ESPHome integration) **or** a direct cable from the HA host to the Lumagen's USB-B or DB9 port

## Exposed Entities

- **Media player**: Power on/standby and source selection (the media player's source list, inputs 1–8 with configured labels). Shows the live source → output signal path and HDR/colorspace while powered on.
- **Remote**: `remote.send_command` with friendly names or raw tokens for OSD navigation, input/aspect/memory keys and misc commands. Save and show-aspect are buttons because they require a CR terminator.
- **Binary sensors**: Power, HDR active, Non-linear stretch (diagnostic), Display supports Rec.2020 (diagnostic), Serial connected (diagnostic)
- **Diagnostic sensors**: Model, Firmware, Physical input, Detected source/content aspect, Active outputs, Output CMS, Output style, Input config, Auto aspect status, HDR source max/min luminance, HDR source MaxCLL
- **Primary sensors**: Current input, Input memory, Source/Output resolution (short and full with scan mode), Source/Output refresh rate (Hz), Source/Content/Output aspect, Colorspace (enum), HDR status (enum), Input status (enum), Source mode (enum: Interlaced / Progressive / No input), Output mode (enum)
- **Buttons**: Power on/Standby, OSD nav (Menu/Exit/OK/Up/Down/Left/Right), Redetect aspect, Test pattern, OSD on/off, Show aspect on screen, Clear OSD message, Restart all inputs, Restart outputs, Save to NVRAM (configuration), Query status (diagnostic). Input, aspect-preset and memory selection live on the media player and selects; the remote covers the remaining one-shot navigation keys.
- **Selects**: Aspect ratio (13 options: 4:3, Letterbox, 16:9, 16:9 NZ, 1.85, 1.90, 2.00, 2.10, 2.20, 2.35, 2.40, 2.55, 2.76), Memory (A–D), Sharpness sensitivity (Normal/High), Subtitle shift (Off/Small/Large), HDR gamma mode (Auto/HDR/SDR)
- **Switches**: Sharpness, Game mode, Auto aspect detection
- **Numbers**: Sharpness level (0–7), Minimum fan speed (1–10), HDR mapping max nits (0 to disable; 50–10000 to set display peak)
- **Update**: Firmware — checks lumagen.com daily and installs from HA. Channel option: Beta (default; Lumagen rarely posts Production builds) or Production. Auto power-on with a settle delay when in standby; power restored afterwards. The post-update power-off is expected. Exercised on hardware from HA: scratch-only section-0 runs and one real 112325 → 030326 upgrade (on a 4242); a real install started from standby has not yet been run.

## Status

Alpha. HACS quality scale: bronze. Not yet in the HACS default store.
