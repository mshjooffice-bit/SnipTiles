# Changelog

## [v0.1.0-beta.3](https://github.com/mshjooffice-bit/SnipTiles/releases/tag/v0.1.0-beta.3) — 2026-12-26

- Install SnipTiles offline on Windows 11 x64 with a per-user installer and desktop and Start menu shortcuts. The release includes a SHA-256 checksum.
- Document the Private network profile required for pairing on trusted Windows networks.

## [v0.1.0-beta.2](https://github.com/mshjooffice-bit/SnipTiles/releases/tag/v0.1.0-beta.2) — 2026-12-24

This beta adds native Windows 11 x64 support alongside Linux/X11. On Windows, run **setup.cmd** once and **run.cmd** to launch.

- Share selected regions, one window or the entire desktop. Full-screen control supports touch gestures, mouse actions, shortcuts and English and Arabic typing.
- Keep the connection alive while waiting for a slow frame. If an input send fails, the viewer reconnects without replaying the missed action.
- Resume previously approved control within two minutes after an interruption, including after reopening a supported browser. The same browser must authenticate from the same IP address and acknowledge a fresh screen. F8, Stop control, Stop sharing, Leave and expiration cancel approval.
- Use more of the phone's landscape viewport while preserving the desktop aspect ratio and touch mapping after rotation and zoom.
- Load connection libraries in the background on Windows while the user selects a source. Cold starts can still be slow on mechanical disks.

Manual testing passed on Windows 11 with a physical iPhone. Windows regression tests also covered a minimized editor, delayed frames, reconnection and control revocation. Linux/X11 was not retested for this beta. See the [installation guide and limitations](README.md) and [security notes](SECURITY.md).

## [v0.1.0-beta.1](https://github.com/mshjooffice-bit/SnipTiles/releases/tag/v0.1.0-beta.1) — 2026-12-24

First public beta for Linux desktops running X11.

- Share up to three live regions from two windows, one application window or the entire X11 screen with a single browser on the same LAN.
- Try a generated demo board, pin a region to the bottom of a window and save the layout locally. Reopen layouts by selecting the sources again.
- Pause tiles when a window is minimized and review their boundaries after a resize.
- Pair by QR code and six digits. Start in view-only mode and resume an interrupted session for up to two minutes.
- Grant optional full-screen control from the computer. Use touch gestures, the phone keyboard and shortcuts. Press F8 on the computer to stop control.

See the [installation guide and known limitations](README.md) and [security notes](SECURITY.md) before sharing.
