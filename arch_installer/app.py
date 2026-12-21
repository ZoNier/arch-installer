"""Textual user interface entry point."""
from __future__ import annotations
import json
import logging
import os
from pathlib import Path
from textual.app import App, ComposeResult
from textual.containers import Horizontal, Vertical, ScrollableContainer
from textual.widgets import Header, Footer, Static, Button, Select, Input, Checkbox, DataTable
from .hardware import inventory, suggest_profile
from .models import InstallPlan, DiskSelection, PROFILES, KERNELS, FILESYSTEMS
from .planner import load_catalog, default_components, resolve_packages

RUN_DIR = Path("/run/arch-installer")
PLAN_PATH = RUN_DIR / "plan.json"


class InstallerApp(App):
    TITLE = "Arch Linux Installer"
    CSS = """
    Screen { padding: 1 2; }
    #content { height: 1fr; }
    #summary { border: round $accent; padding: 1; height: auto; }
    #actions { height: 3; align: right middle; }
    .wide { width: 1fr; }
    """

    def __init__(self):
        super().__init__()
        self.hw = inventory()
        self.catalog = load_catalog()
        self.profile = suggest_profile(self.hw)
        self.disk_choices: list[DiskSelection] = []
        self.component_checks: dict[str, Checkbox] = {}
        self.default_selected = set(default_components(self.profile, self.catalog))

    def compose(self) -> ComposeResult:
        yield Header()
        with ScrollableContainer(id="content"):
            yield Static(self._hardware_text(), id="hardware")
            yield Static("Installation profile")
            yield Select([(p, p) for p in PROFILES], value=self.profile, id="profile")
            yield Static("System settings")
            with Horizontal():
                yield Input("archlinux", placeholder="Hostname", id="hostname", classes="wide")
                yield Input("user", placeholder="Username", id="username", classes="wide")
            with Horizontal():
                yield Select([(k, k) for k in KERNELS], value="linux", id="kernel")
                yield Select([(f, f) for f in FILESYSTEMS], value="ext4", id="filesystem")
            yield Static("Select the system disk (all data on selected disks will be erased):")
            table = DataTable(id="disks")
            table.add_columns("Select", "Device", "Model", "Size", "Stable ID", "Mounted")
            for d in self.hw["disks"]:
                size = f"{d['size'] / (1024**3):.1f} GiB"
                table.add_row("☐", d["path"], d["model"], size, d["stable_id"], ", ".join(filter(None, d["mountpoints"])), key=d["path"])
            yield table
            yield Static("Components")
            for item in self.catalog["components"]:
                cb = Checkbox(f"{item['name']} ({item['id']})", value=item["id"] in self.default_selected, id=f"component-{item['id']}")
                self.component_checks[item["id"]] = cb
                yield cb
            yield Static("This initial build is a plan editor. Destructive disk/install execution remains disabled until storage and target configuration stages are complete.", id="summary")
        with Horizontal(id="actions"):
            yield Button("Save plan", id="save", variant="primary")
            yield Button("Quit", id="quit")
        yield Footer()

    def _hardware_text(self) -> str:
        return (
            f"Hardware: {self.hw['cpu']} | CPU vendor: {self.hw['cpu_vendor']} | "
            f"RAM: {self.hw['memory_kib'] // 1024} MiB | UEFI: {self.hw['uefi']} | "
            f"VM: {self.hw['virtual_machine']} | GPU: {', '.join(self.hw['gpus']) or 'Unknown'}"
        )

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        device = str(event.row_key.value)
        existing = next((d for d in self.disk_choices if d.device == device), None)
        if existing:
            self.disk_choices.remove(existing)
        else:
            found = next((d for d in self.hw["disks"] if d["path"] == device), None)
            if found:
                self.disk_choices = [d for d in self.disk_choices if d.role != "system"]
                self.disk_choices.append(DiskSelection(device=device, stable_id=found["stable_id"], role="system"))
        table = self.query_one("#disks", DataTable)
        for d in self.hw["disks"]:
            row = table.get_row(d["path"])
            table.update_cell(d["path"], "Select", "☑" if any(x.device == d["path"] for x in self.disk_choices) else "☐")

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "quit":
            self.exit()
        elif event.button.id == "save":
            self.save_plan()

    def save_plan(self) -> None:
        profile = str(self.query_one("#profile", Select).value)
        components = [key for key, cb in self.component_checks.items() if cb.value]
        packages, errors = resolve_packages(components, self.catalog)
        plan = InstallPlan(
            profile=profile, disks=self.disk_choices,
            hostname=self.query_one("#hostname", Input).value.strip(),
            username=self.query_one("#username", Input).value.strip(),
            kernel=str(self.query_one("#kernel", Select).value),
            filesystem=str(self.query_one("#filesystem", Select).value),
            components=components, packages=packages,
        )
        errors.extend(plan.validate())
        if errors:
            self.notify("\n".join(errors), title="Plan is invalid", severity="error", timeout=8)
            return
        plan.save(PLAN_PATH)
        self.notify(f"Plan saved to {PLAN_PATH}", title="Ready", severity="information")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if os.geteuid() != 0:
        raise SystemExit("Run the installer as root from the official Arch ISO.")
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    InstallerApp().run()


if __name__ == "__main__":
    main()
