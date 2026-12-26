# Contributing to SnipTiles

A useful first change is a reproducible fix for a window state, viewer layout, decoder, timeout or shutdown edge case. Start with one behavior and a failing test. Keep test data synthetic and do not attach real screen content.

## Development setup

Use the system dependencies in [README.md](README.md) on Debian 13. The checkout scripts use a virtual environment that can see the system GTK bindings.

```sh
sudo apt install make xvfb xauth openbox x11-utils xdotool xterm mousepad wmctrl
./setup.sh
.venv/bin/python -m pip install -c constraints.txt '.[dev]'
make lint
make test
```

The full test suite starts a private Xvfb display with Openbox and temporary XDG directories. Use `tools/test-display` for all GUI and window tests. The LAN integration tests open short-lived listeners on an eligible private IPv4 interface and connect back from this machine. Use an isolated or trusted test network. Missing capabilities may cause skipped tests. Review the summary and do not count skipped coverage as a pass.

```sh
.venv/bin/python -m pytest tests/test_model.py tests/test_engine.py tests/test_extensions.py tests/test_session.py tests/test_stream.py
.venv/bin/ruff format sniptiles tests examples tools
.venv/bin/ruff check sniptiles tests examples tools
```

## Windows 11 checks

After setup.cmd, use a trusted private network for integration tests. They open temporary listeners and connect back to this PC. These commands affect the checkout and the current PowerShell process only.

```powershell
.\.windows\python.exe -m pip install --only-binary=:all: -c constraints.txt pytest pytest-asyncio ruff
$env:SNIPTILES_WINTEST = "1"
.\.windows\python.exe -m pytest -q
.\.windows\Scripts\ruff.exe check sniptiles tests tools
```

The Windows flag enables GTK and native tests using disposable windows. The tests verify covered-window pixels, resize, minimize, closure, WebRTC decoding, and that control remains off for window and tile grants. Regular pytest records input events in memory.

For the optional live control check, save your work and let the test finish without touching the keyboard. Run `.\.windows\python.exe -m tools.check_windows --isolated` from an unlocked session. It briefly switches to a new Win32 desktop, creates a temporary edit field, pairs with a local WebRTC receiver, tests pointer input, mixed-language typing, reconnection and F8, then restores the original desktop. It refuses to inject test input without isolation. This test is separate from pytest.

For the browser checks below, use the Windows Python executable with `-m tools.check_desktop` and run `node tools/touch.cjs` with Chrome and Playwright available. The Linux X11 tests still require their own test display.

## Browser verification

Use a local Chrome or Chromium installation and a recent Node.js. The tested versions were Node 24 and Playwright 1.62.1. Browser tooling is optional for users and is never loaded by the application.

```sh
npm install --prefix .dev/browser --no-audit --no-fund --ignore-scripts playwright@1.62.1
export NODE_PATH="$PWD/.dev/browser/node_modules"
export CHROME="$(command -v google-chrome || command -v chromium)"
make browser
SNIPTILES_TEST_90S=1 make browser
```

This test drives the desktop controls and a real browser against a synthetic board. It checks screen layouts independently, simulates tab hiding, switches the browser context offline and closes a real WebRTC peer. The optional 90-second mode additionally observes browser image loads and video playback. It does not require a phone. Run `make verify` for lint, tests and the short browser run. For optional resource measurements, run `PATH="$PWD/.venv/bin:$PATH" tools/test-display python -m tools.soak 30 .dev/bench`. Keep generated logs local.

### Full-screen and input verification

Activate the virtual environment with `. .venv/bin/activate`, then run `tools/test-display python -u -m tools.check_control` with the browser environment above. The default check uses a temporary certificate and limits test trust to that public key in a disposable Chromium process. Use `SNIPTILES_TEST_HTTP=1 tools/test-display python -u -m tools.check_control` on a trusted private network for the HTTP path, including refusal of a separate browser profile. The harness checks for Xvfb before opening the test screen or issuing events. It switches real tabs in a temporary browser profile, types into an isolated GTK field and verifies grant renewal and revocation. It uses a loopback-only DevTools endpoint for that disposable profile. Never run an input test on a personal desktop. Set `SNIPTILES_MEASURE=.dev/control.json` to include two short resource samples. Create the output directory first.

Run `node tools/touch.cjs` or `node tools/touch.cjs webkit` with the corresponding Playwright browser available for offline layout, input and gesture fixtures. These use mobile viewports. A real iPhone is still needed for the iOS keyboard and app lifecycle.

## Optional XFCE check

On an existing XFCE development machine with `xfwm4`, `xfce4-panel`, `dbus-run-session`, `xterm` and the test tools above, run `PATH="$PWD/.venv/bin:$PATH" tools/check-xfce`. The script starts a temporary Xvfb display, a private session bus, an isolated home and a minimal panel with a real task button. It checks three minimize and restore cycles, including a task button click. Only use the wrapper. Never aim this test at a personal desktop.

## Design expectations

- Keep source selection local and explicit. A saved layout must never reconnect to a window by name, PID or position.
- Return no pixels when bounds, permissions, generation or identity are uncertain. Do not add a whole-screen fallback.
- Keep idle work small. Measure sender RSS, CPU, network traffic and readability on the same workload when changing a hot path.
- A new adapter should implement a boundary from [the architecture guide](docs/architecture.md). Include tests for revocation, stale frames, teardown and error recovery.
- Add no mandatory cloud service, analytics, downloaded viewer asset or unattended listener. Treat in-process detectors as trusted code. Prefer short local event metadata over screenshots.
- Keep messages direct and accessible. Check narrow portrait and landscape widths. Use text alongside color to describe state.
- Document visible behavior and trade-offs. Use synthetic screenshots. Exclude machine paths, addresses, tokens, names, keys and real logs.

## Submitting changes

Use a focused branch. Explain the observed problem and expected outcome. Include the commands you ran, environmental limitations and any before/after measurements. Keep commits reviewable and license contributions under [MIT](LICENSE). Discuss platform or protocol changes first. Report security issues privately as described in [SECURITY.md](SECURITY.md).

## Packaging

`make package` builds a source archive and a wheel locally. Test the extracted archive in a new directory and the installed wheel from outside the checkout. Check that viewer assets load, default startup has no listener, a stop invalidates the invite, and the archives contain no private configuration, credentials or local build caches. Packaging does not publish anything.

### Windows installer

Use a clean Windows x64 checkout with Python 3.11+ and Inno Setup 6. Run
`python packaging/windows/build.py`. The build runs setup.cmd in the checkout,
stages only runtime and application files, and writes the unsigned installer
and SHA-256 to `packaging/windows/out/`. Use a new checkout for every build.
The Windows installer workflow tests the result on a disposable runner.
Do not run verify.ps1 on your own desktop. It installs and uninstalls the app.
After checking the matching tag build and third-party notices, attach the EXE
and checksum from the successful workflow artifact to the release manually.
The workflow never publishes a release.
