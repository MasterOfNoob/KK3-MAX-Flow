# Contributing

Thanks for considering a contribution to KK3 MAX Flow.

## Development setup

1. Use Windows 10/11 and Python 3.10 or newer for full application testing.
2. Run `install_requirements.bat`.
3. Run `run.bat` to launch the desktop application.
4. Run `py -3 -m unittest discover -s tests -v` before submitting a change.

The protocol tests inject a simulated XInput transport. They must not be interpreted as proof that a command works on a physical controller.

## Pull requests

- Keep changes focused and explain the user-visible result.
- Include or update tests when behaviour changes.
- Do not commit logs, local settings, controller profiles, build output or private diagnostic data.
- Do not add firmware flashing, patching or write operations to firmware storage.
- Preserve attribution and licence files for bundled third-party resources.
- Include Windows test results when a change affects the Qt interface or controller transport.

## Reporting a bug

Use the GitHub bug-report template. Include the Windows version, Python version, app version and a reproducible description. Remove serial numbers, account identifiers and other private information from logs before attaching them.
