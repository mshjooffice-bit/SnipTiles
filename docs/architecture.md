# Architecture

The desktop owns source selection and the decision to share. The default receiver can display pixels, acknowledge them and leave. A separate desktop grant can enable input during whole-screen sharing on an explicitly trusted LAN with HTTP or optional HTTPS. Commands and grants use the authenticated WebRTC channel in both cases. Adding a new capture backend should require no change to the wire format. Adding a delivery method should require no native window handles.

```mermaid
flowchart LR
    A[Local GTK editor] --> B[Layout and selected sources]
    C[X11, Win32 or generated source] --> B
    B --> D[Engine checks each crop]
    D --> E[Session permission and delivery]
    E --> F[Local WebRTC adapter]
    C --> J[Explicit whole surface]
    J --> E
    F --> G[Phone browser]
    G -->|authorized commands| K[Control gate]
    K --> L[XTEST or Win32 adapter]
    G -->|receipt or heartbeat| F
    D -. optional crop observation .-> H[Detector]
    H -. event metadata .-> I[Local sink]
```

## Ownership and boundaries

| Boundary | Current code | Contract |
| --- | --- | --- |
| Selection | [desktop.py](../sniptiles/desktop.py), [canvas.py](../sniptiles/canvas.py) | A catalog callable returns choices with a stable `key`, a local `title` and `open()`. Opening yields a `Source`. The editor never stores the key on disk. The sample source requires no capture access. |
| Capture | [engine.py](../sniptiles/engine.py), [x11.py](../sniptiles/x11.py), [wincapture.py](../sniptiles/wincapture.py) | `probe()` returns state, native size and a generation. `read(box)` returns tightly packed BGRX/BGRA bytes. `close()` releases native resources. Report changes and permission revocation immediately. |
| Geometry | [model.py](../sniptiles/model.py) | Integer left and top or bottom margins, fixed pixel width and height. Enforce size limits before reading. Do not silently clamp a restored crop into a different area. |
| Observations | [events.py](../sniptiles/events.py) | Only confirmed crop samples reach opt-in detectors. Event sinks receive a slot number, event kind and monotonic time. Exceptions retire the affected observer. No automatic discovery or executable plug-in loading. |
| Consent | [pairing.py](../sniptiles/pairing.py), [session.py](../sniptiles/session.py) | `Session` consumes a narrow `Board` protocol. `packets()` returns no media until live. Approval revalidates the board. Stop revokes access, resets the observation history and discards the delivery queue. |
| Delivery | [stream.py](../sniptiles/stream.py), [lan.py](../sniptiles/lan.py) | `Flow` frames cropped images and state without sockets. `LAN` implements the web assets, signalling, peer lifecycle, timeout and output buffer checks. |
| Whole surfaces | [surface.py](../sniptiles/surface.py) | A one-source board replaces the tile board only for this session. The screen path is separate from the XComposite window implementation. |
| Input | [control.py](../sniptiles/control.py), [xinput.py](../sniptiles/xinput.py), [wininput.py](../sniptiles/wininput.py), [control.js](../sniptiles/web/control.js) | Validate a one-grant capability and ordered typed events before translating them to XTEST or SendInput. Only the local desktop creates permission. A verified return can reuse that permission with a fresh token. |
| Presentation | [viewer.js](../sniptiles/web/viewer.js), [tiles.js](../sniptiles/web/tiles.js) | Keep bearer tokens in the viewer tab. [return.js](../sniptiles/web/return.js) handles browser certificate continuity. The board owns decoding, image lifetime, layout and zoom. A hidden page blanks every tile and releases its peer. |

These are code boundaries inside one trusted desktop process. An in-process extension has the same OS permissions as its host. Keep built-in extensions reviewed and small.

## Cost and correctness

The editor downsamples a selected window in bands, keeping at most a 1,024 × 660 preview while preserving source coordinates. In tile mode, the live X11 path reads only the requested rectangles. The X server owns the backing store, which has its own cost outside the application process. A fresh named pixmap is required across remapping. See [XCompositeNameWindowPixmap](https://man.archlinux.org/man/XCompositeNameWindowPixmap.3.en).

Each sample checks the view before and after reading all crops of one source. A mismatch discards that source’s entire batch. Resizing latches a review state even if the window returns to its old size. Minimization clears history. Restore at the same geometry produces a fresh frame. Movement alone does not invalidate a crop. [Local review](../sniptiles/review.py) binds an updated preview to a single source and commits its rectangles together only if identity, generation, status and bounds are still valid.

Only changed bytes trigger PNG encoding. The encoder writes RGB without the alpha/padding channel or image metadata. The live loop sleeps 500 ms after processing. A slow machine can therefore deliver fewer than two updates per second. The sender keeps at most one unacknowledged image and one newest waiting image per slot. A stalled image after six seconds, a missing heartbeat after 4.5 seconds, or a queue above 4,000,000 bytes suspends a granted session. The browser checks for stale state once per second and blanks the board after around 4.4 seconds of silence, subject to timer scheduling.

The X11 catalog and the native open path both exclude system surfaces, including docks and panels. Capture follows MapNotify, UnmapNotify, ICCCM state, [EWMH visibility hints](https://specifications.freedesktop.org/wm/latest-single/), window identity and destruction. A hidden state clears the named pixmap even if the window remains mapped. A source lost mid-read is checked again before deciding whether to pause, close or require review.

Whole views send a JPEG at up to 1280 × 800. One full image establishes the base. A changed band can follow with an eight-byte prefix, ASCII `ST` and three network-order unsigned 16-bit fields for canvas width, canvas height and top offset. Bands span the width and use 32-row comparison blocks. Acknowledgement gates the next capture. Lost state, a new geometry or a fresh channel requires a full image. The phone decodes and draws each patch before sending the receipt. The GTK input display uses normalized coordinates, correcting for letterboxing, scrolling and zoom. The active input loop targets 110 ms while receiving commands, 320 ms after two quiet seconds and 500 ms in regular viewing. Bandwidth and CPU can increase sharply for full-screen motion.

### Windows 11

The same GTK editor runs on the native Windows asyncio event loop. A bounded GLib iteration drains GTK and Win32 messages. The app listens for session lock, disconnect and suspend events and checks whether its desktop is receiving input. A lock clears the sources. F8 is registered only while a control grant is active or awaiting authenticated recovery.

[Window capture](../sniptiles/wincapture.py) uses PrintWindow with client-only rendering on a worker. A timeout discards late results. Up to two workers may be outstanding. Each selected window needs one temporary 32-bit native bitmap per sample, at most 36 MB. All its selected rectangles are extracted in one pass. Tile state is rechecked after the read. A minimized window pauses, and a detected size or DPI change requires local review for tiles. Whole-window sharing follows resize. Some applications do not render into a PrintWindow target.

The screen path copies the virtual desktop using GDI StretchBlt directly into a bounded bitmap. It tracks the virtual origin as well as the dimensions. The input adapter uses the same virtual coordinate space. The phone's touch gestures become pointer operations through the existing viewer. Text uses UTF-16 SendInput events, including surrogate pairs. No keyboard remapping or clipboard access is required.

## Session and wire format

`waiting → connecting → verify → live ⇄ paused`. Every phase can transition to `closed`. Stop on the desktop invalidates all grants, including a paused one. A closed session requires a fresh invitation. See [the security policy](../SECURITY.md) for the network trust model.

1. The single-use fragment has two independent parts. `POST /offer` takes an admission header and one application-only SDP description. A data channel named `sniptiles` must be ordered and reliable. The desktop sends `authenticate`. The viewer presents the second value via `auth:` inside WebRTC. Successful authentication permits `verify`, a six-digit code displayed on the phone.
2. Approval checks the source geometry again. The first `grant` carries a different admission ticket, private proof and revocation-only value for this session. The viewer keeps them in memory. These bearer credentials never go to disk in application code. A separate browser identity supports a newly opened tab.
3. A `board` message contains the ordered states of one to three tiles whenever they change and about once per second otherwise. Each binary fragment has a nine-byte network-order header. The fields are sequence (32 bits), zero-based tile (8), fragment index (16) and fragment count (16). Payloads are at most 12 KiB. The viewer acknowledges the first five header bytes only after successful decoding. Late receipts for invalidated frames never extend liveness.
4. The client sends `alive` while visible. A [visibility change](https://developer.mozilla.org/en-US/docs/Web/API/Document/visibilitychange_event), network loss or stalled transport drops the peer. The viewer clears partial images and releases wake aids. `pause` signals a planned interruption. The sender also detects missing peers and discards its image history, queues and receipts. No tile sampling takes place while paused.
5. The same tab may issue `POST /resume` with its ticket from the same IP. A busy transport can answer 409 until cleanup finishes. The sender requires the private proof over the new encrypted channel before making a new frame. Callbacks from detached peers are ignored. Failed offers do not extend the 120-second deadline. Visible retries use backoff capped at five seconds. A fresh board begins with a full image for each valid source. Pausing invalidates the input token, releases drag and keeps the F8 stop binding while the desktop approval is pending. The host can issue a new input token only after the new channel authenticates, acknowledges a fresh screen, and passes the display and deadline checks. A viewer can prefix its proof with `view:` to discard pending control. This flag cannot create permission.
6. [WebRTC certificate continuity](https://www.w3.org/TR/webrtc/#dom-rtcconfiguration-certificates) allows reusing a browser certificate across peer connections. A new tab checks the public label at `/status`, retrieves its own certificate from IndexedDB and proposes `POST /return` on the same origin. The public label selects the session. The server verifies the source IP, paused state, grace deadline and original SDP fingerprint. aiortc verifies the matching peer certificate before opening the data channel. After the handshake and an explicit return message the desktop rotates all bearer credentials. A pending desktop approval can resume after a fresh screen receipt within the original deadline. The viewer sends `view:reopen` to discard pending control if the control preference for this session is absent. Browsers that cannot store a certificate retain same-tab recovery. The page sends a best-effort pause on hiding or closing. [Mobile page lifecycle events are not guaranteed](https://developer.mozilla.org/en-US/docs/Web/API/Window/pagehide_event), so the host also detects missing heartbeats.
7. Manual disconnect sends `POST /leave` with a separate revocation-only credential and also sends `bye` when the channel is open. The first signal to arrive revokes the session. The second may see an already closed endpoint. Desktop stop sends `ended` when possible. If the network has already disappeared the phone can clear only its own state. Always use desktop Stop to revoke immediately. The protocol is internal to the bundled viewer.

## Evolution without expanding default access

1. **Native capture.** Evaluate Windows Graphics Capture for applications with incomplete PrintWindow support and implement macOS ScreenCaptureKit behind the source contract. Use OS pickers, handle scale and rotation changes, revoke stale frames and test minimize and occlusion independently. Wayland needs a portal-mediated ScreenCast session and PipeWire buffers. Its asynchronous consent dialog needs a native selection path in the shell. Never bypass a declined portal by capturing a root surface. Packaging, desktop integration and lock handling must be tested separately for each OS.
2. **Smart alerts.** The [tested stillness example](../examples/stillness.py) sees repeated samples even when no frame was sent. A progress detector, color threshold or cursor mask can follow the same contract. Reset on interruption. Add rate limits and explicit per-tile opt-in before enabling notifications. Keep event kinds fixed and omit raw pixels and titles from sinks. Heavy work needs a bounded worker and a cancellation path.
3. **Remote monitoring.** Add a separately enabled adapter around the reviewed board and session interface, with its own consent surface. Keep the local HTTP server private. Remote use requires authenticated signalling, verified peer identity, encrypted channels, revocable short-lived invitations, abuse controls, relay privacy review and visible connection status. Do not silently fall back to a public relay or charge for services. A new threat model and network tests must precede an implementation.
4. **Other encodings.** Keep PNG as the compatibility baseline. A differential codec would need negotiated capabilities, base-frame identifiers, loss recovery, a forced refresh after pauses and new browser memory measurements. Compare CPU, bytes per second and legibility on identical workloads.

The default installation activates only the local path. No detector, notification service, internet account or platform-specific background daemon starts with it.
