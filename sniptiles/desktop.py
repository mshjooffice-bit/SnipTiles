"""Local controls. Viewer traffic cannot select windows or change crops."""

import asyncio
import time
from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gtk

from . import platforms
from .canvas import Canvas
from .demo import Demo
from .engine import CaptureError, Engine, WindowState
from .lan import LAN, networks
from .model import Crop, Layout, Tile
from .pairing import Phase
from .widgets import box, button, css, empty, label, put, qr_image

ROOT = Path(__file__).parent
DEMO_NOTICE = "Sample data only. Screen capture and phone sharing are unavailable."


class Desktop(Gtk.Window):
    def __init__(self, profile, tls=None, preferred=None, *, catalog=None):
        # Apply the English layout to every GTK child, including later popovers.
        Gtk.Widget.set_default_direction(Gtk.TextDirection.LTR)
        super().__init__(title="SnipTiles")
        self.demo_only = platforms.MACOS
        self.catalog = platforms.windows if catalog is None else catalog
        self.profile = profile
        self.tls = tls
        self.preferred = preferred
        display = self.get_display()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        area = monitor.get_workarea()
        self.set_default_size(min(984, area.width - 30), min(648, area.height - 48))
        self.set_position(Gtk.WindowPosition.CENTER)
        self.set_icon_from_file(str(ROOT / "web/mark.svg"))
        css(self, "snip")
        style = Gtk.CssProvider()
        style.load_from_path(str(ROOT / "desktop.css"))
        Gtk.StyleContext.add_provider_for_screen(
            self.get_screen(), style, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )
        self._style = style
        self.finished = asyncio.Event()
        self.connect("destroy", self._destroy)
        self.connect("key-press-event", self._key)
        self.layout = Layout()
        self.sources = {}
        self.choices = {}
        self.index = 0
        self.session = None
        self.starting = False
        self.pairing = False
        self.surface = self.review = None
        self._last_phase = None
        self._last_states = None
        self._picker = None
        self._build()
        self.show_all()
        self.render()

    def _build(self):
        root = box()
        self.add(root)
        top = put(put(root, box(style="boardhead")), box(False, 10, 14))
        icon = GdkPixbuf.Pixbuf.new_from_file_at_scale(str(ROOT / "web/mark.svg"), 32, 32, True)
        put(top, Gtk.Image.new_from_pixbuf(icon))
        put(top, label("SnipTiles", "title"))
        self.badge = put(top, label("Offline demo" if self.demo_only else "Offline", "idle"))
        put(top, box(), True)
        self.actions = put(top, box(False, 7))
        self.clear = put(self.actions, button("New board", self.new, "quiet"))
        self.load = put(self.actions, button("Load layout", self.restore))
        self.save = put(self.actions, button("Save layout", self.persist))
        self.screen = put(
            self.actions, button("Share entire screen", lambda: self.whole("screen"), "primary")
        )
        self.screen.set_tooltip_text("All monitors, apps and notifications. Review before sharing.")
        body = put(root, box(False), True)
        self.rail = put(body, box(style="side"))
        self.side = put(self.rail, box(True, 9, 14), True)
        self.side.set_size_request(266, -1)
        put(self.side, label("Samples" if self.demo_only else "Windows", "eyebrow"))
        self.pick = []
        for i in range(2):
            bar = put(self.side, box(False, 6))
            select = put(
                bar, button("Choose window", lambda i=i: self.focus_source(i), "source"), True
            )
            select.get_child().set_max_width_chars(20)
            select.get_child().set_ellipsize(3)
            select.get_child().set_xalign(0)
            if not self.demo_only:
                change = put(bar, button("⋯", lambda i=i: self.picker(i), "source"))
                change.set_tooltip_text("Choose another window")
            self.pick.append(select)
        put(self.side, Gtk.Separator())
        tileshead = put(self.side, box(False, 8))
        put(tileshead, label("Tiles", "eyebrow"), True)
        self.count = put(tileshead, label("0/3", "counter"))
        self.slots = put(self.side, box(True, 8), True)
        self.sample = put(self.side, button("Try demo", self.examples))
        self.stack = put(body, Gtk.Stack(), True)
        self.stack.set_homogeneous(False)
        self.editor = box(True, 10, 16)
        self.stack.add_named(self.editor, "edit")
        row = put(self.editor, box(False, 8))
        headings = put(row, box(True, 4), True)
        self.title_text = put(headings, label("Create a tile", "title", width=36))
        self.detail = put(headings, label("", "fine", width=64))
        self.snap = put(row, button("Refresh", self.resnapshot))
        self.first = put(row, button("Choose window", lambda: self.picker(self.index)))
        stage = put(self.editor, box(True, 0, 0, "stage"), True)
        self.draw = put(stage, Canvas(self.update_selection), True)
        self.selection = put(self.editor, label("", "muted", width=75))
        row = put(self.editor, box(False, 10))
        self.bottom = put(row, Gtk.CheckButton(label="Pin to bottom edge"))
        self.bottom.set_tooltip_text("Keep the same distance from the bottom after resizing.")
        put(row, box(), True)
        self.whole_window = put(row, button("Share window…", lambda: self.whole("window")))
        self.whole_window.set_tooltip_text(
            "Share the entire selected window instead of your tiles."
        )
        self.add = put(row, button("+  Add tile", self.add_tile, "primary"))
        self.panel = box(True, 12, 20, "paircard")
        self.panel.set_size_request(438, -1)
        self.panel.set_halign(Gtk.Align.CENTER)
        self.panel.set_valign(Gtk.Align.CENTER)
        self.sheet = Gtk.ScrolledWindow()
        self.sheet.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.sheet.add(self.panel)
        self.stack.add_named(self.sheet, "pair")
        self.stack.set_visible_child_name("edit")
        footer = put(put(root, box(style="boardfoot")), box(False, 10, 14))
        self.info = put(
            footer,
            label("Nothing is shared. Your preview stays on this computer.", "fine", width=76),
            True,
        )
        self.buttons = put(footer, Gtk.Stack())
        self.buttons.set_homogeneous(False)
        self.share = button("Connect phone", self.prepare, "primary")
        self.buttons.add_named(self.share, "share")
        self.halt = put(top, button("Stop control  ·  F8", self.halt_control, "danger"))
        self.halt.set_no_show_all(True)
        self.stop = button("Cancel", self.cancel, "danger")
        self.buttons.add_named(self.stop, "stop")
        self.buttons.set_visible_child_name("share")
        if self.demo_only:
            self.sample.set_label("Reset demo")
            self.first.set_label("Use sample")
            for widget in (self.screen, self.whole_window, self.share, self.buttons):
                widget.set_no_show_all(True)
                widget.set_sensitive(False)
            self.note(DEMO_NOTICE)

    def _destroy(self, *_):
        Gtk.StyleContext.remove_provider_for_screen(self.get_screen(), self._style)
        if self.session:
            self.session.stop()
        if self.review:
            self.review.drop()
        self.release_surface()
        self.release()
        self.finished.set()

    def _key(self, _, event):
        if (
            event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter)
            and not self.pairing
            and self.add.is_sensitive()
            and self.draw.pending
            and not (self._picker and self._picker.get_visible())
        ):
            self.add_tile()
            return True
        if event.keyval != Gdk.KEY_Escape:
            return False
        if self.pairing:
            self.cancel()
        else:
            self.draw.pending = self.draw.origin = None
            self.draw.queue_draw()
            self.update_selection()
        return True

    def note(self, text):
        self.info.set_text(text)
        self.info.set_tooltip_text(text)

    def release(self):
        for source, _ in self.sources.values():
            source.close()
        self.sources.clear()
        self.choices.clear()
        self.draw.reset()

    def new(self):
        self.release()
        self.index = 0
        self.layout = Layout()
        self.render()
        self.note("Board cleared. Any saved layout is unchanged.")

    def examples(self):
        self.new()
        self.layout = Layout(
            (
                Tile(0, Crop(0, 4, 575, 100)),
                Tile(1, Crop(0, 54, 590, 105)),
                Tile(0, Crop(0, 18, 625, 88, True)),
            )
        )
        self.choose(1, None)
        self.choose(0, None)
        if not self.demo_only:
            self.note("Sample data only. Connect phone to see the numbers change.")

    def persist(self):
        try:
            self.layout.save(self.profile)
        except OSError:
            self.note("Could not save the layout. Check your configuration folder.")
            return
        self.note("Layout saved locally. Only crop positions and source slots were saved.")
        self.load.set_sensitive(True)

    def restore(self):
        try:
            saved = Layout.load(self.profile)
        except (OSError, ValueError):
            self.note("Could not read the layout. Check the file or save a new one.")
            return
        self.new()
        self.layout = saved
        self.render()
        self.note("Select each source again. Window identities are never saved.")

    def picker(self, index):
        if self.demo_only:
            return self.choose(index, None)
        if self._picker:
            self._picker.destroy()
        picker = self._picker = css(Gtk.Popover.new(self.pick[index]), "snip", "picker")
        content = box(True, 7, 11)
        picker.add(content)
        put(content, label(f"Select source {'AB'[index]}", "subtitle"))
        search = put(content, Gtk.SearchEntry())
        search.set_placeholder_text("Find a window")
        scroll = put(content, Gtk.ScrolledWindow())
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_size_request(325, 206)
        options = box(True, 4)
        scroll.add(options)

        def select(item):
            picker.popdown()
            self.choose(index, item)

        try:
            items = self.catalog()
        except Exception:
            self.note("Window list unavailable. Check your desktop connection.")
            items = []

        def filter_list(*_):
            empty(options)
            for item in items:
                if search.get_text().casefold() not in item.title.casefold():
                    continue
                b = put(options, button(item.title, lambda item=item: select(item)))
                b.get_child().set_xalign(0)
                b.get_child().set_max_width_chars(31)
                b.get_child().set_ellipsize(3)
                b.set_tooltip_text(item.title)
            if not options.get_children():
                put(options, label("No matching visible windows", "muted"))
            options.show_all()

        def first_match(*_):
            first = next((b for b in options.get_children() if isinstance(b, Gtk.Button)), None)
            if first:
                first.clicked()

        search.connect("changed", filter_list)
        search.connect("activate", first_match)
        filter_list()
        put(content, button("Use sample source", lambda: select(None)))
        if index in self.sources:
            put(
                content,
                button("Remove source", lambda: (picker.popdown(), self.unbind(index)), "quiet"),
            )
        picker.show_all()
        picker.popup()
        search.grab_focus()

    def unbind(self, index):
        if index in self.sources:
            self.sources.pop(index)[0].close()
        self.choices.pop(index, None)
        if self.index == index:
            self.draw.reset()
        self.render()

    def focus_source(self, index):
        if index not in self.sources or self.sources[index][0].probe().state in (
            WindowState.CLOSED,
            WindowState.REVIEW,
        ):
            return self.picker(index)
        self.index = index
        self._refresh()
        self.render()

    def choose(self, index, item):
        if self.pairing or (self.demo_only and item is not None):
            return
        if item is not None and any(
            other != index and choice and choice.key == item.key
            for other, choice in self.choices.items()
        ):
            self.note("That window is already assigned. Select its source to add a second tile.")
            return
        try:
            source = item.open() if item else Demo(index)
        except CaptureError as e:
            self.note(str(e))
            return
        if index in self.sources:
            self.sources.pop(index)[0].close()
        self.choices[index] = item
        self.sources[index] = (source, source.probe().size)
        self.index = index
        self._refresh()
        self.render()

    def resnapshot(self):
        if self.index not in self.sources:
            return
        state = self.sources[self.index][0].probe().state
        if state != WindowState.LIVE or not self.draw.snapshot:
            self.picker(self.index)
        else:
            self._refresh()
            self.render()

    def _refresh(self):
        self.draw.reset()
        if self.index not in self.sources:
            return
        src, size = self.sources[self.index]
        try:
            view = src.probe()
            if view.state != WindowState.LIVE or view.size != size:
                raise CaptureError
            self.draw.preview(src, view)
            self.note(
                DEMO_NOTICE
                if self.demo_only
                else "Local preview only. Check every outlined region before pairing."
            )
        except CaptureError:
            state = src.probe().state
            message = {
                WindowState.MINIMIZED: "Window minimized · Restore to resume",
                WindowState.CLOSED: "Window closed · Choose a replacement",
            }.get(state, "Review needed · Reselect this window")
            self.draw.reset(message)
            self.note(message)

    def current(self):
        return Engine(self.layout, self.sources)

    def render(self):
        self._last_states = self.health()
        choose = "Choose a sample" if self.demo_only else "Choose a window"
        for i, b in enumerate(self.pick):
            ctx = b.get_style_context()
            ctx.remove_class("selected")
            if i == self.index and i in self.sources:
                ctx.add_class("selected")
            item = self.choices.get(i)
            if i in self.sources:
                name = item.title if item else "Sample window"
            else:
                name = "Use sample" if self.demo_only else "Choose window"
            b.set_label(f"{'AB'[i]}    {name}")
            b.set_tooltip_text(name)
        idx = self.index
        active = idx in self.sources
        self.whole_window.set_visible(not self.demo_only and bool(active and self.draw.snapshot))
        self.snap.set_visible(active)
        self.first.set_visible(not active)
        self.snap.set_label("Reselect" if active and not self.draw.snapshot else "Refresh")
        if active:
            title = ("Sample " if self.demo_only else "Window ") + "AB"[idx]
        else:
            title = choose if self.sources or self.demo_only else "Select a window"
        self.title_text.set_text(title)
        if active:
            size = self.sources[idx][1]
            self.detail.set_text(
                f"{size[0]} × {size[1]}   ·   Local snapshot   ·   Drag to select a region"
            )
        else:
            self.detail.set_text("Drag to select a region.")
        empty(self.slots)
        self.draw.boxes = []
        self.count.set_text(f"{len(self.layout.tiles)}/3")
        valid = True
        for i, tile in enumerate(self.layout.tiles):
            c = tile.crop
            state = WindowState.MISSING
            ready = False
            if tile.source in self.sources:
                try:
                    rect = c.box(self.sources[tile.source][1])
                    if tile.source == idx and self.draw.snapshot:
                        self.draw.boxes.append((i + 1, rect))
                    state = self.sources[tile.source][0].probe().state
                    ready = state == WindowState.LIVE
                except ValueError:
                    pass
            valid = valid and ready
            card = put(put(self.slots, box(style="card")), box(False, 4, 9))
            description = put(card, box(True, 3, 2), True)
            put(description, label(f"0{i + 1}   ·   Source {'AB'[tile.source]}", "subtitle"))
            if ready:
                msg = f"{c.width} × {c.height}   ·   " + ("Bottom" if c.bottom else "Top")
            else:
                msg = {
                    WindowState.MINIMIZED: "Minimized",
                    WindowState.CLOSED: "Closed · Reselect",
                    WindowState.REVIEW: "Size changed",
                }.get(state, "Redraw this tile" if tile.source in self.sources else choose)
            put(description, label(msg, "muted" if ready else "warning", width=22))
            if i:
                up = put(card, button("↑", lambda i=i: self.move_up(i), "quiet"))
                up.set_tooltip_text("Move up")
            remove = put(card, button("×", lambda i=i: self.remove(i), "quiet"))
            remove.set_tooltip_text("Remove tile")
        self.slots.show_all()
        self.draw.queue_draw()
        self.load.set_sensitive(self.profile.is_file())
        self.save.set_sensitive(bool(self.layout.tiles))
        self.share.set_sensitive(not self.demo_only and valid and self.current().ready())
        self.bottom.set_sensitive(active)
        self.update_selection()

    def update_selection(self):
        self.add.set_sensitive(False)
        if self.draw.snapshot is None:
            self.selection.set_text(self.draw.message)
            return
        if len(self.layout.tiles) == 3:
            self.selection.set_text("Board full. Remove a tile to draw a new region.")
            return
        try:
            c = self.draw.crop(self.bottom.get_active())
        except ValueError as exc:
            self.selection.set_text(
                str(exc)
                if self.draw.pending
                else "Draw on the snapshot. Press Esc to cancel the selection."
            )
            return
        self.selection.set_text(
            f"{c.width} × {c.height} px    ·    Enter to add    ·    Esc to clear"
        )
        self.add.set_sensitive(True)

    def add_tile(self):
        if self.index not in self.sources:
            return
        src, size = self.sources[self.index]
        if src.probe().state != WindowState.LIVE or self.draw.dimensions() != size:
            self.resnapshot()
            return
        try:
            tile = Tile(self.index, self.draw.crop(self.bottom.get_active()))
            self.layout = Layout((*self.layout.tiles, tile))
        except ValueError as exc:
            self.note(str(exc))
            return
        self.draw.pending = None
        self.render()
        self.note(
            "Tile added."
            if self.demo_only
            else "Tile added. Connect phone when your board is ready."
        )

    def remove(self, i):
        self.layout = Layout(self.layout.tiles[:i] + self.layout.tiles[i + 1 :])
        self.render()

    def move_up(self, i):
        tiles = list(self.layout.tiles)
        tiles[i - 1], tiles[i] = tiles[i], tiles[i - 1]
        self.layout = Layout(tuple(tiles))
        self.render()

    def health(self):
        return tuple((i, src.probe()) for i, (src, _) in sorted(self.sources.items()))

    def whole(self, kind):
        if self.demo_only or self.pairing or self.starting:
            return
        from .surface import SurfaceBoard

        try:
            if kind == "screen":
                source = platforms.screen()
                self.surface_name = "Entire screen"
            else:
                if self.index not in self.sources or not self.draw.snapshot:
                    self.note("Select a visible application first.")
                    return
                item = self.choices[self.index]
                source = item.open() if item else Demo(self.index)
                if hasattr(source, "follow_resize"):
                    source.follow_resize = True
                self.surface_name = "Entire window " + "AB"[self.index]
            self.surface = SurfaceBoard(source, kind)
            self.prepare()
            if not self.pairing:
                self.release_surface()
        except (CaptureError, ValueError, OSError) as exc:
            self.release_surface()
            self.note(str(exc))

    def release_surface(self):
        if self.surface:
            self.surface.source.close()
            self.surface = None

    def start_review(self, index):
        if not self.session or self.surface or self.review or self.session.gate.phase != Phase.LIVE:
            return
        if self.session.engine.blocked.get(index) != WindowState.REVIEW:
            return
        from .review import Review

        self.review = Review(self, self.session, index)
        self.stack.add_named(self.review.page, "review")
        self.review.page.show_all()
        self.stack.set_visible_child_name("review")

    def end_review(self):
        if self.review:
            self.stack.set_visible_child_name("pair")
            self.review.drop()
            self.review.page.destroy()
            self.review = None

    def halt_control(self):
        if self.session and (self.session.control or self.session.control_paused):
            self.session.revoke_control("Control stopped locally. Viewer can still watch.")
            self.halt.hide()
            self.status()

    def grant_control(self):
        s = self.session
        if (
            self.demo_only
            or not s
            or not self.surface
            or not s.supports_control
            or not self.consent.get_active()
            or self._last_phase != Phase.LIVE
            or self._active_channel is not s.channel
        ):
            return
        self.consent.set_active(False)
        if s.allow_control():
            self.halt.show()
        self.status()

    def prepare(self):
        if self.demo_only:
            return
        if self.starting:
            self.note("The previous connection is closing. Please try again in a moment.")
            return
        if self.pairing or not (self.surface or self.current()).ready():
            return
        self.pairing = True
        self.rail.hide()
        self.actions.hide()
        self.draw.reset()
        self.side.set_sensitive(False)
        self.actions.set_sensitive(False)
        self.buttons.set_visible_child_name("stop")
        self.stop.set_label("Cancel")
        empty(self.panel)
        put(self.panel, label("STEP 1 OF 3", "eyebrow"))
        screen = self.surface is not None and self.surface.kind == "screen"
        title = self.surface_name if self.surface else "Pair one screen"
        put(self.panel, label("Share screen" if screen else title, "title"))
        if self.surface:
            warning = (
                "All screens and visible notifications will be shared. Remote control is off by default."
                if screen
                else "Shares the whole window, including new content after resizing. Your tile board is unchanged."
            )
            put(self.panel, label(warning, "warning", True, 50))
        put(self.panel, label("Network address", "fine", True))
        self.interfaces = networks()
        control = put(self.panel, Gtk.ComboBoxText())
        for iface in self.interfaces:
            control.append_text(str(iface.ip))
        if self.interfaces:
            control.set_active(
                next(
                    (
                        i
                        for i, iface in enumerate(self.interfaces)
                        if str(iface.ip) == self.preferred
                    ),
                    0,
                )
            )
        self.trust = put(self.panel, Gtk.CheckButton(label="I trust this network"))
        notice = (
            "HTTPS pairing · Use a certificate your phone trusts."
            if self.tls
            else "Streaming and controls are encrypted. HTTP pairing is not protected from tampering."
        )
        put(self.panel, label(notice, "fine", True, 51))
        # The dedicated full-screen button already chose this scope explicitly.
        self.confirm_surface = None
        if self.surface and not screen:
            self.confirm_surface = put(
                self.panel,
                Gtk.CheckButton(
                    label="Share the " + self.surface_name.lower() + " instead of tiles"
                ),
            )
            self.confirm_surface.connect("toggled", lambda *_: self.check_consent())
        self.listen = put(
            self.panel,
            button("Create QR code", lambda: self.begin(control.get_active()), "primary"),
        )
        self.listen.set_sensitive(False)
        self.trust.connect("toggled", lambda *_: self.check_consent())
        self.stack.set_visible_child_name("pair")
        self.panel.show_all()
        self.note(
            "Nothing is shared yet."
            if self.interfaces
            else "No private IPv4 adapter. Connect to a private Wi-Fi network and try again."
        )

    def check_consent(self):
        if self.demo_only:
            return False
        allowed = (
            self.trust.get_active()
            and bool(self.interfaces)
            and (self.confirm_surface is None or self.confirm_surface.get_active())
        )
        self.listen.set_sensitive(allowed and not self.starting and not self.session)
        return allowed

    def begin(self, chosen):
        if self.session or self.starting or chosen < 0 or not self.check_consent():
            return
        self.starting = True
        self.listen.set_label("Preparing connection…")
        self.note("Preparing the local viewer. No images are shared.")
        self.listen.set_sensitive(False)
        self.trust.set_sensitive(False)
        if self.confirm_surface is not None:
            self.confirm_surface.set_sensitive(False)
        self.session = LAN(
            self.surface or self.current(),
            self.interfaces[chosen],
            trust_lan=self.trust.get_active(),
            tls=self.tls,
        )
        self._start_task = asyncio.create_task(self._start(self.session))

    async def _start(self, session):
        if self.demo_only:
            return
        try:
            await session.start()
            if self.session is session and not self.finished.is_set():
                self._last_phase = None
                self.status()
            else:
                await session.close()
        except (OSError, ValueError, RuntimeError, ImportError) as err:
            session.stop()
            if not self.finished.is_set() and self.session is session:
                self.cancel(str(err))
        finally:
            self.starting = False

    def confirm(self):
        s = self.session
        if not s or s.gate.phase != Phase.VERIFY:
            return
        if not s.approve(self.pin.get_text().strip()):
            self.pin.set_text("")
            left = 3 - s.gate.attempts
            self.pin_hint.set_text(
                f"Code did not match. {left} {'attempt' if left == 1 else 'attempts'} left."
            )
            self.pin_hint.show()
            self.pin.grab_focus()
            if left == 0:
                s.stop("Too many incorrect codes. Create a new invitation.")
        self.status()

    def status(self):
        s = self.session
        if not s:
            return
        phase = s.gate.phase
        if phase == Phase.CLOSED:
            self.cancel(s.reason or "Invitation closed.")
            return
        if phase != self._last_phase or (
            phase == Phase.LIVE
            and getattr(s, "channel", None) is not getattr(self, "_active_channel", None)
        ):
            self.end_review()
            self.halt.hide()
            self._active_channel = getattr(s, "channel", None)
            self._last_phase = phase
            self.sheet.get_vadjustment().set_value(0)
            empty(self.panel)
            phase_info = {
                Phase.WAITING: ("STEP 2 OF 3    ·    SCAN", "Pairing", "active"),
                Phase.CONNECTING: ("STEP 2 OF 3    ·    CONNECT", "Pairing", "active"),
                Phase.VERIFY: ("STEP 3 OF 3    ·    VERIFY", "Pairing", "active"),
                Phase.PAUSED: ("PRIVATE SESSION", "Paused", "paused"),
                Phase.LIVE: ("LOCAL CONNECTION", "Live", "active"),
            }
            heading, badge, style = phase_info[phase]
            put(self.panel, label(heading, "eyebrow"))
            self.badge.set_text(badge)
            for name in ("active", "idle", "paused"):
                self.badge.get_style_context().remove_class(name)
            css(self.badge, style)
            if phase == Phase.PAUSED:
                put(self.panel, label("Waiting for your phone", "title"))
                put(
                    self.panel,
                    label(
                        "Reopen this link in the same browser on the same Wi-Fi within two minutes.",
                        "fine",
                        True,
                        48,
                    ),
                )
                put(
                    self.panel,
                    label(
                        "No images are being sent. Stop sharing to revoke access now.",
                        "warning",
                        True,
                        48,
                    ),
                )
                self.pause_help = put(self.panel, label("", "muted", True, 48))
                if getattr(s, "origin", ""):
                    put(self.panel, label(s.origin + "/", "fine")).set_selectable(True)
                self.stop.set_label("Stop sharing")
            elif phase == Phase.WAITING:
                put(self.panel, label("Scan with your phone", "title"))
                put(
                    self.panel,
                    label(
                        "Open the camera, scan the QR code and tap Get pairing code in the browser.",
                        "fine",
                        True,
                    ),
                )
                put(self.panel, qr_image(s.url)).set_halign(Gtk.Align.CENTER)
                put(
                    self.panel,
                    label(
                        "Keep the code private. Sharing starts only after your approval.",
                        "muted",
                        True,
                    ),
                )
            elif phase == Phase.CONNECTING:
                put(self.panel, label("Connecting to viewer…", "title"))
            elif phase == Phase.VERIFY:
                put(self.panel, label("Enter pairing code", "title"))
                if self.surface:
                    put(self.panel, label(self.surface_name + "   ·   View only", "warning"))
                put(
                    self.panel,
                    label(
                        f"Device at {s.remote} is waiting. Enter the code shown on your phone. Cancel if you did not request this.",
                        "fine",
                        True,
                    ),
                )
                self.pin_hint = put(self.panel, label("", "muted"))
                self.pin_hint.set_no_show_all(True)
                self.pin = put(self.panel, css(Gtk.Entry(), "code"))
                self.pin.set_alignment(0.5)
                self.pin.set_max_length(6)
                self.pin.set_input_purpose(Gtk.InputPurpose.DIGITS)
                self.pin.set_placeholder_text("000000")
                self.pin.connect("activate", lambda *_: self.confirm())
                self.allow = put(self.panel, button("Start sharing", self.confirm, "primary"))
                self.allow.set_sensitive(False)
                self.pin.connect(
                    "changed",
                    lambda p: self.allow.set_sensitive(
                        len(p.get_text()) == 6 and p.get_text().isascii() and p.get_text().isdigit()
                    ),
                )
            else:
                put(
                    self.panel,
                    label(
                        self.surface_name if self.surface else "Sharing with one viewer", "title"
                    ),
                )
                self.access = put(self.panel, label("", "fine"))
                self.stats = put(self.panel, label("", "subtitle"))
                self.state_labels = []
                self.reviews = {}
                for _ in range(1 if self.surface else len(self.layout.tiles)):
                    self.state_labels.append(put(self.panel, label("", "fine")))
                if not self.surface:
                    for idx in sorted({t.source for t in self.layout.tiles}):
                        self.reviews[idx] = put(
                            self.panel,
                            button(
                                "Review window " + "AB"[idx] + "…",
                                lambda idx=idx: self.start_review(idx),
                            ),
                        )
                    put(
                        self.panel,
                        label(
                            "Restore a minimized window to resume. Review changed areas here without disconnecting.",
                            "muted",
                            True,
                            48,
                        ),
                    )
                elif s.supports_control:
                    self.control_help = put(self.panel, label("", "fine", True, 48))
                    self.consent = put(
                        self.panel,
                        Gtk.CheckButton(label="Allow this viewer to operate the whole desktop"),
                    )
                    self.authorize = put(
                        self.panel, button("Enable mouse and keyboard", self.grant_control)
                    )
                    self.authorize.set_sensitive(False)
                    self.consent.connect(
                        "toggled",
                        lambda b: self.authorize.set_sensitive(
                            b.get_active() and s.flow.delivered > 0 and s.flow.states == ("live",)
                        ),
                    )
                self.stop.set_label("Stop sharing")
            self.panel.show_all()
            if phase == Phase.VERIFY:
                self.pin.grab_focus()
        pending = getattr(s, "control_paused", False)
        active = bool(getattr(s, "control", None))
        self.halt.set_visible(active or pending)
        if phase == Phase.PAUSED:
            self.pause_help.set_text(
                "Control can resume in this browser. Press F8 to cancel."
                if pending
                else "Control is off."
            )
            self.pause_help.set_visible(bool(self.surface and s.supports_control))
        if phase == Phase.LIVE:
            self.access.set_text(
                f"{s.remote}   ·   WebRTC   ·   " + ("Full control" if active else "View only")
            )
            for idx, b in self.reviews.items():
                b.set_visible(s.engine.blocked.get(idx) == WindowState.REVIEW)
            if self.surface and s.supports_control:
                self.consent.set_visible(not (active or pending))
                self.authorize.set_visible(not (active or pending))
                self.authorize.set_sensitive(
                    self.consent.get_active()
                    and bool(s.flow.delivered)
                    and s.flow.states == ("live",)
                )
                self.control_help.set_text(
                    "Control is on. F8 stops it, even while the phone is away."
                    if active
                    else "Waiting for a fresh screen before resuming control."
                    if pending
                    else s.control_note
                    or "The phone can click and type in any app. Control can resume in this browser for up to 2 minutes. F8 stops it."
                )
            self.stats.set_text(
                ("Interactive" if active else "All displays   ·   Up to 2 updates/s")
                if s.kind == "screen"
                else f"{s.confirmed_before_pause + s.flow.delivered:,} images confirmed   ·   Up to 2 updates/s"
            )
            for i, state in enumerate(s.flow.states):
                message = {
                    WindowState.LIVE: "Live",
                    WindowState.CLOSED: "Window closed · Choose another window",
                    WindowState.MINIMIZED: "Minimized · Restore to resume",
                    WindowState.REVIEW: "Review the new size below"
                    if not self.surface
                    else (
                        "Display changed · Pair again"
                        if s.kind == "screen"
                        else "Window changing · Waiting for a fresh image"
                    ),
                    WindowState.MISSING: "No source selected",
                }[state]
                self.state_labels[i].set_text(
                    message if self.surface else f"Tile 0{i + 1}    ·    {message}"
                )
            self.badge.set_text(
                "Live" if not s.flow.states or WindowState.LIVE in s.flow.states else "Tiles paused"
            )
            self.note(
                "Press F8 anywhere to stop control."
                if active
                else "Press Esc here to stop sharing and invalidate the connection."
            )
        else:
            remaining = max(0, round(s.gate.deadline - time.monotonic()))
            prompt = {
                Phase.WAITING: "Scan the QR code",
                Phase.CONNECTING: "Connecting securely to the viewer"
                if self.tls
                else "Connecting to the viewer",
                Phase.VERIFY: "Enter the six digits",
                Phase.PAUSED: "Return to your phone to resume",
            }[phase]
            self.note(f"{prompt}    ·    {remaining}s left")

    def cancel(self, reason="Sharing stopped."):
        if not self.pairing:
            return
        if self.session:
            s, self.session = self.session, None
            s.stop(reason)
            self._cleanup_task = asyncio.create_task(s.close())
        self.end_review()
        self._active_channel = None
        self.release_surface()
        self.halt.hide()
        self.pairing = False
        self.badge.get_style_context().remove_class("active")
        self.badge.get_style_context().remove_class("paused")
        css(self.badge, "idle")
        self.badge.set_text("Offline")
        self._last_phase = None
        self.rail.show()
        self.actions.show()
        self.side.set_sensitive(True)
        self.actions.set_sensitive(True)
        self.buttons.set_visible_child_name("share")
        self.stack.set_visible_child_name("edit")
        empty(self.panel)
        self._refresh()
        self.render()
        self.note(reason)

    async def run(self):
        try:
            while not self.finished.is_set():
                if self.session and not self.starting:
                    self.status()
                elif not self.pairing and self.health() != self._last_states:
                    self._refresh()
                    self.render()
                await asyncio.sleep(0.3 if self.session else 0.7)
        finally:
            if self.session:
                await self.session.close()
            for name in ("_start_task", "_cleanup_task"):
                task = getattr(self, name, None)
                if task:
                    await asyncio.gather(task, return_exceptions=True)
            self.release()

    def on_lock(self):
        self.end_review()
        self.release()
        if self._picker:
            self._picker.destroy()
            self._picker = None
        if self.pairing:
            self.cancel()
        self.render()
        self.note("Desktop locked. Sources were cleared for privacy. Select them again.")
