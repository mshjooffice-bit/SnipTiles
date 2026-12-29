# macOS dependency checks

SnipTiles beta.3 supports Windows 11 x64 and Linux/X11. The macOS experiment
checks whether the existing Python stack and the proposed Apple bindings can
coexist. The desktop still assumes X11 outside Windows.

## Baseline before porting

Reference commit [10dbb0a](https://github.com/mshjooffice-bit/SnipTiles/commit/10dbb0ad4e578210718b04c6225b3d21efe1cde0)
matches the v0.1.0-beta.3 tag. The [Tests run](https://github.com/mshjooffice-bit/SnipTiles/actions/runs/52020516807)
at that commit recorded 159 passed and one Windows module skipped on Debian 13
with Xvfb/Openbox. Windows recorded 149 passed, five Linux/X11 skips and one
PyGObject asyncio policy deprecation warning. Compare the skip reasons as
well as the totals when changing platform selection.

Keep these checks in addition to the macOS dependency jobs.

| Area | Acceptance criteria for later ports |
| --- | --- |
| Launch | Offline startup, synthetic demo without capture permission, diagnostics without reading pixels or opening a listener. |
| Sources | Up to three crops from two windows, bottom anchoring and geometry-only save/load. Discard stale frames, pause on minimize, review resized crops, never fall back to a screen. |
| Sharing | Window and full desktop scopes, PNG tiles, bounded JPEG updates, QR pairing with local approval, HTTP on trusted LAN and optional TLS, one viewer, authenticated recovery and revocation. |
| Control | View only by default. Require a fresh full-screen receipt, separate approval and a working F8 stop. Check pointer, drag, scroll, shortcuts and Arabic/English input. Revoke on lock, sleep or permission loss. |
| Viewer | Mobile layout, touch, zoom, blanking on hide, reconnection and wake behavior. Test the actual phone lifecycle separately. |

## Running the probe

[macos.yml](../.github/workflows/macos.yml) uses standard GitHub-hosted
macOS 15 and 26 runners on both arm64 and x86_64, plus the arm64-only
`xcode-27` image for macOS 27. A job that never acquires a runner provides
no test result. Check each job independently for executed steps. Changes to
the probe or package inputs on `ci/macos-dependencies` trigger a run.
Once the workflow is on the default branch it can also be dispatched from
Actions. The existing Tests workflow can be dispatched on the same ref for
Windows and Linux. No tag, release, signing key or uploaded package is needed.

Each job checks the host and Python architectures, verifies the micromamba
download, installs native packages from conda-forge and uses the project's
constraints for pip. The wheel is built and installed in the temporary
environment. The workflow regenerates the GdkPixbuf loader cache after
installing librsvg so it includes the SVG loader. Isolated Python checks
the installed resources and modules.
The five shared pytest modules run against the checkout using synthetic data.
Inspect the resolved package lists in the job logs when comparing runs.

The macOS 26 Intel job also resolves a conda plan for osx-arm64, downloads
macOS arm64-compatible wheels and checks their native libraries with
`lipo -verify_arch arm64`. This is a static check. Only a job that actually
runs on arm64 can verify loading and running those packages.

The Intel job uses a downstream conda-forge build of cryptography 51.0.1.
[Upstream dropped macOS x86_64 support in 49.0.0](https://cryptography.io/en/51.0.1/changelog/).
A successful job cannot establish future maintenance or security support
for Intel. Review the dependency chain again before distribution.

[The probe](../tools/check_macos.py) loads the icon, encodes a synthetic JPEG,
resolves ScreenCaptureKit and Quartz symbols and creates a local WebRTC offer.
It never opens a screen picker, posts input or exchanges SDP with a peer.
Interactive GTK integration, permissions, real capture, input, Retina and
multiple displays, phone pairing and app packaging remain unverified.
