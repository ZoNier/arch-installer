"""Central Urwid palette and styling helpers."""
import urwid

PALETTE = [
    ("background", "light gray", "black"),
    ("header", "light cyan,bold", "dark blue"),
    ("accent", "light cyan,bold", "black"),
    ("muted", "dark gray", "black"),
    ("selected", "black", "light cyan"),
    ("selected_focus", "white,bold", "dark cyan"),
    ("button", "light cyan,bold", "dark blue"),
    ("button_focus", "black,bold", "light cyan"),
    ("danger", "light red,bold", "black"),
    ("success", "light green,bold", "black"),
    ("warning", "yellow", "black"),
    ("edit", "white", "dark blue"),
    ("edit_focus", "white,bold", "dark cyan"),
    ("progress", "black", "light cyan"),
    ("progress_empty", "dark gray", "black"),
    ("log", "light gray", "black"),
]

def section(text: str):
    return urwid.AttrMap(urwid.Text(text), "accent")

def muted(text: str):
    return urwid.AttrMap(urwid.Text(text), "muted")
