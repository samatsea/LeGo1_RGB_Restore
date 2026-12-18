# LeGo1 RGB Restore

A small [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader) plugin that brings the **first-generation Lenovo Legion Go's** joystick ring lighting back after sleep on **Bazzite**.

## The problem

On a Legion Go (1st gen) running Bazzite with InputPlumber, the joystick rings come back dark after sleep. They stay dark until you move the brightness slider in **Steam Settings → Customization**.

Here's what happens:

1. Just before sleep, Steam fades the rings to brightness 0 and the controller stores that 0.
2. On wake, the controller reconnects over USB and the kernel recreates the ring LED.
3. Nothing writes your brightness back.

Bazzite used to manage the controller with HHD, which kept a virtual controller alive across sleep. That's why the rings used to come back on their own.

## What this plugin does

After each wake, it waits for the recreated LED to become writable, about 2.5 seconds after wake. Then it writes back **the brightness you saved in Steam's Customization settings**, once.

- It writes only the ring **brightness**. It never changes colour, effect or mode, and Steam stays in charge of your lighting.
- It writes only if the rings are dark after a wake. If they're already lit, it does nothing.
- If ring lighting is turned off in Steam, it leaves the rings off.
- It runs as your normal user. Decky's root flag isn't needed.
- On any other device it does nothing.

The panel in Decky's Quick Access tab just confirms the plugin is active. There are no settings: change your lighting in Steam as usual.

## Supported setup

This is the only setup it has been tested on:

| | Tested |
|---|---|
| Device | Lenovo Legion Go, 1st generation (DMI product `83E1`) |
| OS | Bazzite 45.20261217 (`bazzite-deck`, Gaming Mode) |
| Kernel | 7.3.9-ogc1 (`hid-lenovo-go` driver) |
| Controller service | InputPlumber 0.86.1 |
| Decky Loader | 4.0.0 |

It relies on two things Bazzite ships:

- **The `hid-lenovo-go` kernel driver.** It provides `/sys/class/leds/go:rgb:joystick_rings`.
- **Bazzite's `70-steam-jupiter-leds.rules`.** It makes that LED writable by your user, which is the same thing Steam's own slider needs.

**Not supported:** other distributions, including SteamOS (untested), the Legion Go S or Go 2, and setups using HHD, where the rings already come back on their own. If you try it on SteamOS with a 1st-gen Go, please open an issue saying whether `/sys/class/leds/go:rgb:joystick_rings` exists.

It may conflict with lighting plugins that manage the rings themselves, such as HueSync. Use one or the other.

## Install

You need Decky Loader with **developer mode** turned on (Decky settings → General → Developer mode).

1. Download `lego1-rgb-restore.zip` from the [Releases](https://github.com/samatsea/LeGo1_RGB_Restore/releases) page.
2. In Decky settings → Developer → **Install Plugin from ZIP**, pick the zip.
3. Make sure your rings are lit in Steam Settings → Customization, then sleep and wake to check.

To remove it, uninstall it from Decky's plugin list.

## Checking what it did

The plugin logs one line per wake to `~/homebrew/logs/lego1-rgb-restore/`, and its last result is in `~/homebrew/data/lego1-rgb-restore/status.json`. A successful wake looks like this:

```json
{"result": "restored", "value": 21, "wanted": 21, "source": "steam", "seconds": 2.41, "write": 1}
```

Other results are `skipped` (with a reason), `timeout` (the LED never became writable within 20 s) and `failed` (with an error number). The logs contain brightness values and timings only.

## Known issue that is not caused by this plugin

On Bazzite's current image (InputPlumber 0.86.1, kernel 7.3.9), Steam sometimes opens the highlighted game's options menu right after wake. It also happened on wakes where this plugin wrote nothing. It looks related to the controller reconnecting, but the cause isn't confirmed.

## How it works

- **Detecting wake:** the plugin compares `CLOCK_BOOTTIME` with `CLOCK_MONOTONIC`. The first keeps counting during suspend and the second doesn't, so the gap between them jumps by the length of the sleep.
- **Choosing the brightness:** Steam saves the slider (0–1) in `localconfig.vdf` under `LEDManager`. Steam sends the driver `floor(100 × slider^2.2)`. For example, a slider at 0.5 sends 21, measured on the device. If no Steam setting is found, the plugin falls back to the brightness it saw a few seconds before sleep.
- **Waiting, not sleeping:** it polls every 100 ms for the new LED to appear, become writable and report lighting enabled, for up to 20 s. Then it writes once.

Tests run on any OS with Python 3.8+:

```
python3 -m unittest discover -s tests
```

## Build the zip

```
python3 scripts/build_zip.py
```

This writes `build/lego1-rgb-restore.zip`.

## Disclosure

This plugin was written with substantial help from an AI coding assistant (Claude). The author directed the work and ran the hardware tests on a real Legion Go. Please report problems through GitHub issues.

## License

GPL-3.0. See [LICENSE](LICENSE).
