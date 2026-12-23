"""Small GTK building blocks shared by the board and pairing sheet."""

import cairo
import qrcode
from gi.repository import Gtk, Pango


def css(widget, *names):
    for name in names:
        widget.get_style_context().add_class(name)
    return widget


def box(vertical=True, spacing=0, margin=0, style=None):
    w = Gtk.Box(
        orientation=Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL,
        spacing=spacing,
    )
    w.set_border_width(margin)
    return css(w, style) if style else w


def put(parent, child, expand=False):
    parent.pack_start(child, expand, expand, 0)
    return child


def label(text, style=None, wrap=False, width=0):
    w = Gtk.Label(label=text, xalign=0)
    if wrap:
        w.set_line_wrap(True)
        w.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        w.set_max_width_chars(width or 55)
    elif width:
        w.set_max_width_chars(width)
        w.set_ellipsize(Pango.EllipsizeMode.END)
    return css(w, style) if style else w


def button(text, handler, style=None):
    w = Gtk.Button(label=text)
    w.connect("clicked", lambda _: handler())
    return css(w, style) if style else w


def empty(container):
    for c in container.get_children():
        c.destroy()


def qr_image(data):
    qr = qrcode.QRCode(border=4, error_correction=qrcode.constants.ERROR_CORRECT_M)
    qr.add_data(data)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    factor = max(3, 235 // len(matrix))
    size = factor * len(matrix)
    surface = cairo.ImageSurface(cairo.FORMAT_RGB24, size, size)
    ctx = cairo.Context(surface)
    ctx.set_source_rgb(1, 1, 1)
    ctx.paint()
    ctx.set_source_rgb(0.025, 0.069, 0.08)
    for y, row in enumerate(matrix):
        for x, on in enumerate(row):
            if on:
                ctx.rectangle(x * factor, y * factor, factor, factor)
    ctx.fill()
    return css(Gtk.Image.new_from_surface(surface), "qrcode")
