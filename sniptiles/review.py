"""Local-only reapproval for all affected rectangles of one resized source."""

from gi.repository import Gtk

from .canvas import Canvas
from .engine import CaptureError, WindowState
from .widgets import box, button, label, put


class Review:
    def __init__(self, ui, session, index):
        self.ui, self.session, self.index = ui, session, index
        self.page = box(True, 10, 16)
        self.source = None
        self.crops = {
            i: tile.crop
            for i, tile in enumerate(session.engine.layout.tiles)
            if tile.source == index
        }
        put(self.page, label(f"Review window {'AB'[index]}", "title"))
        put(
            self.page,
            label(
                "Only the outlined areas will resume. Select a tile to redraw it, or approve all outlines as shown.",
                "fine",
                True,
                82,
            ),
        )
        row = put(self.page, box(False, 10))
        self.menu = put(row, Gtk.ComboBoxText())
        for i in self.crops:
            self.menu.append(str(i), f"Tile {i + 1:02d}")
        self.bottom = put(row, Gtk.CheckButton(label="Pin to bottom edge"))
        put(row, box(), True)
        put(row, button("Refresh preview", self.preview))
        self.draw = put(self.page, Canvas(self.update), True)
        self.draw.completed = self.release
        self.info = put(self.page, label("", "warning", True, 75))
        row = put(self.page, box(False, 8))
        put(row, button("Keep paused", ui.end_review))
        put(row, box(), True)
        self.apply = put(row, button("Approve these areas", self.commit, "primary"))
        self.menu.connect("changed", self.select)
        self.preview()

    def preview(self):
        self.drop()
        self.apply.set_sensitive(False)
        try:
            item = self.ui.choices.get(self.index)
            self.source = item.open() if item else self.ui.sources[self.index][0]
            self.view = self.source.probe()
            if self.view.state != WindowState.LIVE:
                raise CaptureError
            self.draw.preview(self.source, self.view)
            self.menu.set_active_id(str(next(iter(self.crops))))
            self.select()
            self.update()
        except (CaptureError, ValueError, OSError):
            self.drop()
            self.info.set_text(
                "Source unavailable. Restore the original window and refresh the preview."
            )

    def drop(self):
        if self.source and self.source is not self.ui.sources.get(self.index, (None,))[0]:
            self.source.close()
        self.source = None
        self.draw.reset("Local preview unavailable")

    def select(self, *_):
        self.draw.pending = self.draw.origin = None
        if self.menu.get_active_id() is not None:
            self.bottom.set_active(self.crops[int(self.menu.get_active_id())].bottom)
        self.update()

    def release(self, *_):
        if not self.draw.pending:
            return False
        try:
            crop = self.draw.crop(self.bottom.get_active())
        except ValueError as exc:
            self.info.set_text(str(exc))
        else:
            self.crops[int(self.menu.get_active_id())] = crop
            self.draw.pending = None
            self.update()
        return False

    def update(self):
        self.apply.set_sensitive(False)
        if not self.draw.snapshot:
            return
        invalid = []
        self.draw.boxes = []
        for slot, crop in self.crops.items():
            try:
                self.draw.boxes.append((slot + 1, crop.box(self.view.size)))
            except ValueError:
                invalid.append(str(slot + 1))
        self.draw.queue_draw()
        if invalid:
            self.info.set_text("Redraw tile " + ", ".join(invalid) + " to fit the new size.")
        elif self.draw.pending or self.draw.origin:
            self.info.set_text("Finish drawing a valid area to replace this tile.")
        else:
            self.apply.set_sensitive(True)
            self.info.set_text("Paused until you approve. Check every numbered outline.")

    def commit(self):
        if (
            self.ui.session is not self.session
            or not self.apply.is_sensitive()
            or self.session.gate.phase != "live"
            or not self.source
        ):
            return
        try:
            self.session.engine.review(self.index, self.source, self.view, self.crops)
        except ValueError as exc:
            self.apply.set_sensitive(False)
            self.info.set_text(str(exc))
            return
        old = self.ui.sources[self.index][0]
        self.ui.sources[self.index] = (self.source, self.view.size)
        if self.source is not old:
            old.close()
        self.ui.layout = self.session.engine.layout
        self.ui.end_review()
