# KK3 MAX Flow

A Windows desktop application for configuring supported settings on the GuliKit KK3 Max (NS39) through XInput.

## Features

- Automatic XInput slot detection and manual slot selection.
- Logo and left/right stick-ring lighting configuration, including built-in effects.
- Rapid-fire settings, shoulder-key modes and rear-paddle assignments.
- Stick sensitivity, inner dead-zone, D-pad and Switch/PC layout controls.
- Motor mode and strength settings, local profiles, diagnostics and motor testing.
- Dark and light appearances with four curated palettes.
- Animated lighting previews, page transitions and a branded startup sequence.
- Optional interface audio for startup, button clicks, toggles and dropdown selection. Button clicks use the same cue as the appearance and sound switches.
- Pending-change review with a single action to apply the selected settings.

## Requirements

- Windows 10 or Windows 11.
- Python 3.10 or newer.
- GuliKit KK3 Max / NS39 connected in a supported XInput mode.

## Run

```powershell
py -3 -m pip install -r requirements.txt
py -3 main.py
```

`run.bat` starts the application. `run_in_tray.bat` starts it in the notification area.

## Build

Run `build_exe.bat` to create a Windows application bundle in `dist/KK3 MAX Flow/`.

## Tests

```powershell
py -3 -m unittest discover -s tests -v
```

The protocol tests use a simulated XInput interface. The Qt interface and controller operation should be verified on Windows with a controller connected.

## Data storage

Settings, profiles and diagnostic logs are stored in the current user's application-data directory. They are not written into the project directory.

## Licensing

The MIT licence applies to the original application source code. Third-party asset terms are listed in [ASSET_CREDITS.md](ASSET_CREDITS.md). GuliKit product artwork and brand assets remain the property of GuliKit or their respective rights holders.
