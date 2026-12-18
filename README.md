<div align="center">
  <img src="assets/app_icon.png" width="112" alt="KK3 MAX Flow application icon">
  <h1>KK3 MAX Flow</h1>
  <p><strong>A focused Windows companion for the GuliKit KK3 Max.</strong></p>
  <p>Configure supported controller settings, preview lighting changes and apply your setup from one desktop interface.</p>
  <p>
    <a href="https://github.com/MasterOfNoob/KK3-MAX-Flow/actions/workflows/tests.yml"><img src="https://img.shields.io/github/actions/workflow/status/MasterOfNoob/KK3-MAX-Flow/tests.yml?branch=main&label=tests" alt="Automated tests"></a>
    <a href="LICENSE">
      <img src="https://img.shields.io/github/license/MasterOfNoob/KK3-MAX-Flow?label=license"
          alt="MIT License">
    </a>
    <img src="https://img.shields.io/badge/platform-Windows%2010%20%7C%2011-444444" alt="Windows 10 and 11">
    <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB" alt="Python 3.10 or newer">
  </p>
  <p>
    <a href="#quick-start">Quick start</a> ·
    <a href="#features">Features</a> ·
    <a href="#build">Build</a> ·
    <a href="#tests">Tests</a> ·
    <a href="#project-links">Project links</a>
  </p>
</div>

---

KK3 MAX Flow is a Windows desktop application for configuring supported settings on the **GuliKit KK3 Max (NS39)** through **XInput**. It brings controller connection, lighting, input options and local profiles into one place, with a pending-changes view so you can review a setup before applying it.

The application communicates with the controller through its supported XInput interface. It is not a firmware updater and does not flash or patch controller firmware.

## Features

### Controller and connection

- Detects the connected XInput slot automatically, with manual slot selection when needed.
- Shows connection state and provides controller diagnostics.
- Keeps configuration actions organised in a pending-changes list before they are applied.

### Lighting

- Configure the controller logo and left/right stick-ring lighting.
- Choose from built-in lighting effects and preview colour choices.
- View the selected ring effect and preview changes before applying them.

### Controls and response

- Configure rapid-fire options, shoulder-key modes and rear-paddle assignments.
- Adjust left and right stick sensitivity and inner dead zones.
- Select D-pad behaviour and Switch/PC layout options.
- Configure motor mode and strength, with a motor test function.

### Profiles and interface

- Save and load local controller profiles.
- Review pending settings and apply the selected changes together.
- Switch between light and dark appearances with four curated palettes: **Onyx, Alloy, Ivory and Dune**.
- Use animated previews, page transitions and a branded startup sequence.
- Enable or mute the bundled interface sounds.

## Quick start

### Requirements

- Windows 10 or Windows 11.
- Python 3.10 or newer, available through the Windows `py` launcher.
- A GuliKit KK3 Max / NS39 connected in a supported XInput mode.

### Install and run

1. Clone the repository, or download the [latest source ZIP](https://github.com/MasterOfNoob/KK3-MAX-Flow/archive/refs/heads/main.zip).

   ```powershell
   git clone https://github.com/MasterOfNoob/KK3-MAX-Flow.git
   cd KK3-MAX-Flow
   ```

2. Open the project folder in File Explorer or Command Prompt.
3. Install the Python dependencies:

   ```bat
   install_requirements.bat
   ```

4. Start the application:

   ```bat
   run.bat
   ```

To start directly in the notification area, use `run_in_tray.bat`.

### Run from a terminal

The same steps can be run manually from the project directory:

```powershell
py -3 -m pip install -r requirements.txt
py -3 prepare_sounds.py
py -3 main.py
```

<<<<<<< HEAD
`run.bat` starts the application. `run_in_tray.bat` starts it in the notification area.

=======
>>>>>>> 4ea386a (docs: refresh project overview and navigation)
## Build

To create a standalone Windows application bundle, run:

```bat
build_exe.bat
```

The output is written to `dist/KK3 MAX Flow/`. The build requires the dependencies in `requirements.txt` and PyInstaller.

## Tests

Run the automated test suite with:

```powershell
py -3 -m unittest discover -s tests -v
```

The test suite covers protocol behaviour, audio handling and GUI asset references. Protocol tests use a simulated XInput interface; passing them does not prove that a command works on a physical controller. Changes involving the Qt interface or controller communication should also be checked on Windows with a controller connected.

The [GitHub Actions workflow](https://github.com/MasterOfNoob/KK3-MAX-Flow/actions/workflows/tests.yml) runs the compile and test checks on Windows and Ubuntu with Python 3.11 and 3.12.

## Data and privacy

Settings, profiles and diagnostic logs are stored in the current user's application-data directory rather than the project folder. Local profiles and diagnostics remain on the device unless you choose to share them.

## Project links

| Resource | Description |
| --- | --- |
| [Source code](https://github.com/MasterOfNoob/KK3-MAX-Flow) | Browse the application source and assets. |
| [Issues](https://github.com/MasterOfNoob/KK3-MAX-Flow/issues) | Report a bug or follow an existing issue. |
| [Bug report](https://github.com/MasterOfNoob/KK3-MAX-Flow/issues/new?template=bug_report.yml) | Submit a reproducible problem. |
| [Feature request](https://github.com/MasterOfNoob/KK3-MAX-Flow/issues/new?template=feature_request.yml) | Propose an improvement. |
| [Actions](https://github.com/MasterOfNoob/KK3-MAX-Flow/actions) | View automated test runs. |
| [Releases](https://github.com/MasterOfNoob/KK3-MAX-Flow/releases) | Download tagged project releases when published. |
| [Contributing](CONTRIBUTING.md) | Development setup and pull-request guidance. |
| [Security](SECURITY.md) | Report a security concern responsibly. |
| [Asset credits](ASSET_CREDITS.md) | Third-party assets, notices and licensing details. |
| [License](LICENSE) | Licence for the original application source. |

## Licensing

KK3 MAX Flow is licensed under the **MIT License** for its original application source code. See [LICENSE](LICENSE) for the full licence text.

Third-party assets are not covered by this project's MIT licence and remain subject to their respective licensing terms and ownership rights.

- **GuliKit artwork and branding:** Controller illustrations, product images and wordmarks remain the property of GuliKit or their respective rights holders.
- **Inter typeface:** Distributed under its own licence.
- **Lucide-derived icons:** Distributed under their respective licence terms.

See [ASSET_CREDITS.md](ASSET_CREDITS.md) for asset sources, acknowledgements and additional licensing information.

---

<p align="center">
  <a href="https://github.com/MasterOfNoob/KK3-MAX-Flow">Repository</a> ·
  <a href="https://github.com/MasterOfNoob/KK3-MAX-Flow/issues">Issues</a> ·
  <a href="https://github.com/MasterOfNoob/KK3-MAX-Flow/releases">Releases</a> ·
  <a href="https://github.com/MasterOfNoob/KK3-MAX-Flow/blob/main/CONTRIBUTING.md">Contributing</a>
</p>
