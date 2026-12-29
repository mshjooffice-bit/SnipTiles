# SnipTiles

**Keep the parts of your desktop you care about in view on your phone.**

Put your editor over a running build and watch the last two terminal lines, a job queue and an export bar side by side on your phone. SnipTiles streams those regions to one browser on your local network. You can also share a window or your entire screen and give the phone mouse and keyboard control.

**[v0.1.0-beta.3](https://github.com/mshjooffice-bit/SnipTiles/releases/tag/v0.1.0-beta.3) · Windows 11 (x64) and Linux/X11 · [MIT](LICENSE)**

<table>
  <tr>
    <td width="74%"><img src="docs/images/desktop.png" alt="SnipTiles editor with two regions selected in sample window A and a third in window B"></td>
    <td width="26%"><img src="docs/images/viewer.png" alt="The phone browser showing the three live tiles for tests, a queue and export progress"></td>
  </tr>
</table>

Both screenshots use the built-in demo. The desktop starts offline and every session starts **view only**. The phone needs a browser, with no app, account, subscription or cloud service. After installation, sharing works without internet access.

## Requirements

- **Windows:** Windows 11 x64 in an unlocked interactive desktop session. Run as a regular user. F8 must be free to enable control.
- **Linux:** An X11 session with XComposite and an EWMH-compatible window manager. The tested setup is Debian 13. Native Wayland sessions are unsupported.
- **macOS:** An [experimental offline editor demo](docs/macos.md) uses synthetic data only. Screen capture, phone sharing and remote control are unavailable.
- **Linux desktop packages:** Python 3.11+, GTK 3, PyGObject 3.50+ and Cairo. Optional control requires the XTEST extension and an available F8 key.
- **Phone:** A browser that supports WebRTC data channels, such as Safari or Chrome. Features such as fullscreen and keeping the display awake depend on the browser.
- **Network:** Both devices on the same trusted private IPv4 subnet, with direct TCP and UDP connectivity. Guest Wi-Fi with device isolation can prevent pairing.

## Install and try the demo

### Windows 11

**Before pairing, set the Windows network profile to Private.** Open **Settings → Network & internet**, select **Wi-Fi** and the connected network’s properties or select **Ethernet**, then choose **Private** under **Network profile type**. Only do this on a network you trust. Keep public and guest networks set to **Public**.

**Easy install (x64)** — Download [SnipTiles-Setup.exe](https://github.com/mshjooffice-bit/SnipTiles/releases/download/v0.1.0-beta.3/SnipTiles-Setup.exe) and [SHA256SUMS.txt](https://github.com/mshjooffice-bit/SnipTiles/releases/download/v0.1.0-beta.3/SHA256SUMS.txt). Verify the checksum, then run the installer and choose **Install**. Open **SnipTiles** from your desktop or Start menu. The installer includes the runtime, works offline and installs only for your Windows user. No terminal or administrator account is required. The installer is unsigned. Only use files from the official project.

Close SnipTiles before installing an update. To remove it, open **Settings → Apps → Installed apps → SnipTiles → Uninstall**. Your saved layout stays in `%LOCALAPPDATA%\SnipTiles`.

**Source installation** — Use these steps when the release has no installer or you want to run from source.

Download the [v0.1.0-beta.3 source ZIP](https://github.com/mshjooffice-bit/SnipTiles/archive/refs/tags/v0.1.0-beta.3.zip), extract it to a writable folder and open the extracted project folder.

1. Double-click **setup.cmd** once. It downloads a private Python interpreter, GTK 3 and the pinned application dependencies into `.windows`. No system Python, compiler, administrator access or PATH changes are required. The initial download is about 380 MB, mostly the GTK build archive. Setup extracts the runtime components and omits the development kit.
2. Double-click **run.cmd** for normal use. Keep the console open until you close the editor. To check the installation or start with synthetic data, use PowerShell in the project folder.

```powershell
.\run.cmd --doctor
.\run.cmd --demo
```

The same sharing steps below apply. Use `.\run.cmd` for the Windows equivalents of the Linux commands. Saved layout positions go to `%LOCALAPPDATA%\SnipTiles\layout.json`. SnipTiles does not install services or change Windows Firewall rules. If Windows blocks the listener, pairing can fail even when the diagnostics find an adapter.

### Linux/X11

On Debian 13, install any missing system packages once.

```sh
sudo apt install git python3 python3-venv python3-gi python3-gi-cairo python3-cairo gir1.2-gtk-3.0 librsvg2-common fonts-dejavu-core
```

Run the following as your regular desktop user in an X11 session.

```sh
git clone --branch v0.1.0-beta.3 --depth 1 https://github.com/mshjooffice-bit/SnipTiles.git
cd SnipTiles
./setup.sh
./run.sh --doctor
./run.sh --demo
```

Setup downloads Python dependencies into a project-local `.venv` with access to the system GTK bindings. The demo generates all three tiles without capturing any of your windows. Choose **Connect phone** to try it. For normal use, start **`./run.sh`**.

## Choose what to share

| Mode | On the computer | What the phone sees |
| --- | --- | --- |
| Tiles | Choose a window in slot **A**, drag on the snapshot and click **Add tile**. Repeat in A or B, then click **Connect phone**. | Up to three live regions from two windows. Tap a tile to zoom, drag to read it and tap again to return. |
| Window | Select a window, choose **Share window…** and confirm the scope. | Its whole client area, including new content after resizing. Separate dialogs and menus may be outside the captured window. |
| Screen | Choose **Share entire screen** in the top bar. | All monitors on the Windows virtual desktop or X11 screen, including notifications and other visible apps. Only this mode supports control. |

Use **Pin to bottom edge** for the tail of a terminal. **Save layout** stores the positions locally. **Load layout** asks you to select the windows again. See [sample workflows](examples/README.md).

## Connect your phone

1. Select the computer's **Network address** on the phone's network. Check **I trust this network** and choose **Create QR code**.
2. Scan the QR code within two minutes. Open the page on your phone and tap **Get pairing code**.
3. Enter the six digits shown on your own phone in SnipTiles within one minute. Choose **Start sharing**. No image is sent before that approval.
4. To end the session, choose **Disconnect** on the phone (**Leave** in desktop view) or **Stop sharing** on the computer. If the phone is offline, stop sharing on the computer to revoke access immediately.

**Use a trusted network.** WebRTC encrypts the stream and control commands. The default HTTP page and pairing exchange can be read or modified in transit. For HTTPS, supply a certificate trusted by the phone and valid for the selected IP address with `./run.sh --cert chain.pem --key private-key.pem`. Keep your key outside the checkout. Read the [security and privacy notes](SECURITY.md) before sharing sensitive content.

## Control the desktop

After the first full-screen image arrives, check **Allow this viewer to operate the whole desktop** on the computer and click **Enable mouse and keyboard**. This gives the phone access to any application you can operate on that desktop.

| Action | Gesture or button |
| --- | --- |
| Click, double-click or right-click | Tap once, tap twice, or hold and lift |
| Drag or scroll | Hold and slide to drag. Slide two fingers together to scroll. |
| Zoom or pan | Pinch or spread, then slide one finger to pan. Tap the zoom indicator to fit. |
| Type or use shortcuts | Tap the target field, then **Type** for the phone keyboard or **Keys** for shortcuts. |
| Return to view only | Press **F8** on the computer or choose **Stop control** on either device. |

English and Arabic text can be entered from the phone. On Windows, committed text is sent as Unicode to the focused field without changing the clipboard or keyboard layout. Elevated apps, secure desktops and fields that ignore Unicode input events may not accept control. On Linux, characters unavailable on the active X11 layout may replace the desktop clipboard and use Ctrl+V automatically. The receiving application must accept paste. Avoid typing secrets.

## Beta limitations and troubleshooting

- **Windows capture.** Window and tile modes use the selected window's client area. Windows that do not support printing their content may appear black, incomplete or stale. Check the local preview. There is no desktop fallback for these modes. A change in display size or origin requires pairing again. The existing image limits apply to the combined display area.
- **Window state.** A covered window can keep updating if the app continues to draw. Minimizing pauses its tiles. After a resize, use **Review window** on the computer to check or redraw the regions. A closed source needs a new selection. Some accelerated or protected windows may appear blank.
- **Image quality.** Tile mode sends lossless changes at up to two checks per second. A tile must be at least 32 × 16 pixels, with at most 360,000 pixels and a longest side of 1,920. Whole views scale to fit 1280 × 800 and use JPEG. Source windows and screens are limited to 9 megapixels and 8,192 pixels per side. Large, fast-moving scenes cost more CPU and bandwidth. Pair again if the screen dimensions change.
- **Interrupted sessions.** Return within two minutes from the same browser and Wi-Fi address. The same tab can resume automatically. A reopened tab needs its saved WebRTC certificate. Previously approved control can resume only after authentication and a fresh screen, unless stopped or expired. Two minutes of connected input inactivity ends control while viewing continues.
- **Screen sleep.** Optional **Keep screen awake** uses the browser wake lock where available. Its silent-video fallback runs for up to 15 minutes, may interrupt audio and cannot guarantee the phone stays awake.
- **Connection problems.** Run `./run.sh --doctor` in the graphical session. Check the selected adapter, browser permission for local networking and Wi-Fi isolation. Only one phone can connect at a time. Stop sharing before switching devices.

## Feedback and contributions

[Report a bug](https://github.com/mshjooffice-bit/SnipTiles/issues/new?template=bug.yml) with the version, desktop environment, browser, steps to reproduce and expected behavior. Try to reproduce it with the demo. Remove private screen content, network addresses, QR codes and pairing digits. Follow [SECURITY.md](SECURITY.md) for sensitive reports.

See [Contributing](CONTRIBUTING.md) for setup and isolated tests, [Architecture](docs/architecture.md) for the capture and session design, and the [Changelog](CHANGELOG.md) for release history.
