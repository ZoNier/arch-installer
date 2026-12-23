"""Consistent terminal palette and small layout helpers for the Urwid UI."""
import urwid

PALETTE = [
    ("background", "light gray", "black"),
    ("header", "white,bold", "dark blue"),
    ("header_sub", "light cyan", "dark blue"),
    ("accent", "light cyan,bold", "black"),
    ("muted", "dark gray", "black"),
    ("selected", "black,bold", "light cyan"),
    ("step_done", "light green,bold", "black"),
    ("step_active", "black,bold", "light cyan"),
    ("step_pending", "dark gray", "black"),
    ("control", "light gray", "black"),
    ("control_focus", "white,bold", "dark blue"),
    ("button", "white,bold", "dark blue"),
    ("button_focus", "black,bold", "light cyan"),
    ("danger", "light red,bold", "black"),
    ("success", "light green,bold", "black"),
    ("warning", "yellow,bold", "black"),
    ("edit", "white", "dark blue"),
    ("edit_focus", "white,bold", "dark cyan"),
    ("progress", "black", "light cyan"),
    ("progress_empty", "dark gray", "black"),
    ("log", "light gray", "black"),
    ("component", "white,bold", "black"),
]


def section(text: str):
    return urwid.AttrMap(urwid.Text(f"◆  {text.upper()}"), "accent")


def muted(text: str):
    return urwid.AttrMap(urwid.Text(text), "muted")


def control(widget):
    """Give selectable controls a consistent focused appearance."""
    return urwid.AttrMap(widget, "control", "control_focus")
