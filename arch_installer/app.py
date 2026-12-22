"""Keyboard-driven Textual interface for the Arch Linux installer."""
from __future__ import annotations

import asyncio
import logging
import os
import queue
from logging import Handler
from pathlib import Path

from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, ScrollableContainer
from textual.widgets import (
    Header, Static, Button, Select, Input, Checkbox,
    DataTable, ProgressBar, ListView, ListItem, Label, RichLog,
)

from .hardware import inventory, suggest_profile
from .models import InstallPlan, DiskSelection, PROFILES, FILESYSTEMS
from .planner import load_catalog, default_components, resolve_packages
from .storage import StorageTarget, preflight, partition_and_mount
from .system import install_target, prepare_live_environment

RUN_DIR = Path("/run/arch-installer")
PLAN_PATH = RUN_DIR / "plan.json"
LOG_PATH = RUN_DIR / "installer.log"


class InstallerApp(App):
    TITLE = "Arch Linux Installer"
    SUB_TITLE = "Guided installation"
    BINDINGS = [
        Binding("escape", "go_back", "Back", show=False),
        Binding("f10", "quit", "Exit", show=False),
    ]

    NAVIGATION = (
        ("overview", "Overview"),
        ("profile", "Installation Profile"),
        ("storage", "Disk Configuration"),
        ("system", "System Settings"),
        ("components", "Software Selection"),
        ("summary", "Review & Install"),
    )

    CSS = """
    $bg: #091321;
    $surface: #0d1d30;
    $surface-raised: #132840;
    $line: #34445a;
    $text: #e8e6e2;
    $muted: #91a0b2;
    $cyan: #59f0d2;
    $purple: #d477f5;
    Screen { background: #20232a; color: $text; }
    Header { display: none; }
    Footer { display: none; }
    #window { height: 1fr; margin: 1 1; border: round #62666f; background: $surface; }
    #titlebar { height: 3; padding: 1 2; background: #292b30; color: $text; text-align: center; text-style: bold; }
    #traffic { width: 12; color: #ff625b; }
    #brand { width: 1fr; color: $cyan; text-style: bold; }
    #version { width: 1fr; color: $muted; }
    #workspace { height: 1fr; padding: 1; background: $surface; }
    #sidebar { width: 30; min-width: 25; height: 1fr; margin-right: 1; padding: 1; border: round #8e4cb4; background: $surface; }
    #sidebar-heading { height: 2; color: $purple; text-style: bold; padding: 0 1; }
    #nav { height: 1fr; background: $surface; border: none; }
    #nav > ListItem { height: 3; padding: 1; color: $muted; background: $surface; }
    #nav > ListItem.--highlight { color: #ffffff; background: #24435a; text-style: bold; }
    #nav:focus > ListItem.--highlight { color: #071a25; background: $cyan; text-style: bold; }
    #nav > ListItem.active { color: $cyan; background: #173b4b; text-style: bold; }
    #sidebar-hint { height: 3; color: $muted; border-top: solid $line; padding-top: 1; }
    #main { width: 1fr; height: 1fr; padding: 1 1 0 1; border: round #8e4cb4; background: $surface; }
    #workspace-header { height: 3; color: $purple; padding: 0 1; border-bottom: solid $line; text-style: bold; }
    ScrollableContainer { scrollbar-size-vertical: 0; scrollbar-size-horizontal: 0; }
    .page { height: 1fr; padding: 1; }
    .page-title { height: 2; color: $cyan; text-style: bold; }
    .hint { color: $muted; padding-bottom: 1; }
    .section-title { color: $purple; text-style: bold; padding-top: 1; }
    .field-row { height: auto; margin-bottom: 1; }
    .field-row Input, .field-row Select { width: 1fr; margin-right: 1; }
    #hardware, #summary { height: auto; padding: 1 2; background: $surface-raised; border: round $line; }
    #disks { height: 1fr; min-height: 8; background: $surface-raised; border: round $line; }
    #disks:focus { border: round $cyan; }
    #disks > .datatable--header { color: $cyan; background: #1b344b; text-style: bold; }
    #disks > .datatable--cursor { color: #071a25; background: $cyan; text-style: bold; }
    #disk-role-actions { height: 3; margin-bottom: 1; }
    #disk-role-actions Button { margin-right: 1; min-width: 14; }
    #disk-selection-status { height: 2; padding-top: 1; color: $muted; }
    #install-warning { height: auto; padding: 1; color: #ffdca0; background: #302719; border: round #80643b; }
    #progress { height: 1; margin: 1 0; }
    #install-view { height: 1fr; margin: 1; padding: 1 2; background: $surface; border: round $line; }
    #install-title { padding-bottom: 1; color: $cyan; text-style: bold; }
    #install-status { height: auto; padding-bottom: 1; color: $text; }
    #install-percent { height: 1; color: $cyan; text-style: bold; }
    #install-log { height: 1fr; padding: 0 1; background: #08111e; border: round $line; }
    #install-result { height: auto; padding-top: 1; }
    #key-help { height: 1; padding-left: 2; color: $muted; background: $surface; }
    #summary-actions { height: auto; margin-top: 1; }
    #summary-actions Button { margin-right: 1; }
    Button { min-height: 3; color: $text; background: #20364c; border: round #425a72; }
    Button:hover { color: #ffffff; background: #2b4c67; }
    Button:focus { color: #071a25; background: $cyan; border: round $cyan; text-style: bold; }
    Button.-primary { color: #071a25; background: $cyan; }
    Button.-error { color: #ffffff; background: #842f3a; border: round #a94753; }
    Select, Input { min-height: 3; color: $text; background: #0f1923; border: round $line; }
    Select { border: none; }
    Select > SelectCurrent { border: round $line; background: #0f1923; color: $text; }
    Select:focus > SelectCurrent,
    Select.-expanded > SelectCurrent { border: round $cyan; background: #14283a; color: #ffffff; text-style: bold; }
    Input:focus { color: #ffffff; background: #14283a; border: round $cyan; }
    SelectOverlay { color: $text; background: $surface-raised; }
    SelectOverlay > OptionList { color: $text; background: $surface-raised; scrollbar-size-vertical: 0; }
    OptionList > .option-list--option-highlighted { color: #071a25; background: $cyan; text-style: bold; }
    Checkbox { width: 1fr; height: 3; min-height: 3; margin: 0 0 1 0; padding: 0 1; color: $text; background: transparent; border: round transparent; }
    Checkbox > .checkbox--button { color: $muted; background: transparent; }
    Checkbox > .checkbox--label { width: 1fr; color: $text; }
    Checkbox:hover { background: #142433; }
    Checkbox:focus { color: #ffffff; background: #142d40; border: round $cyan; text-style: bold; }
    Checkbox:focus > .checkbox--button { color: $cyan; background: transparent; text-style: bold; }
    Checkbox:focus > .checkbox--label { color: #ffffff; text-style: bold; }
    Checkbox.-on { color: $cyan; }
    Checkbox.-on > .checkbox--button { color: $cyan; text-style: bold; }
    Checkbox.-on > .checkbox--label { color: $cyan; text-style: bold; }
    Checkbox.-on:focus { color: #ffffff; background: #164044; border: round $cyan; text-style: bold; }
    Checkbox.-on:focus > .checkbox--button { color: #ffffff; background: #087e78; text-style: bold; }
    Checkbox.-on:focus > .checkbox--label { color: #ffffff; text-style: bold; }
    """

    def __init__(self):
        super().__init__()
        self.hw = inventory()
        self.catalog = load_catalog()
        self.profile = suggest_profile(self.hw)
        self.disk_choices: list[DiskSelection] = []
        self.active_disk_path: str | None = None
        self.component_checks: dict[str, Checkbox] = {}
        self.default_selected = set(default_components(self.profile, self.catalog))
        self.current_plan: InstallPlan | None = None
        self.active_page = "overview"
        self.install_running = False
        self.install_active = False
        self.log_queue: queue.Queue[str] = queue.Queue()
        self.log_handler: Handler | None = None
        self.progress_timer = None

    def compose(self) -> ComposeResult:
        yield Header()
        with Vertical(id="window"):
            with Horizontal(id="titlebar"):
                yield Static("● ● ●", id="traffic")
                yield Static("ARCH LINUX INSTALLER", id="brand")
                yield Static("guided setup  •  2.4.0", id="version")
            with Horizontal(id="workspace"):
                with Vertical(id="sidebar"):
                    yield Static("INSTALLATION", id="sidebar-heading")
                    yield ListView(
                        *[
                            ListItem(Label(f"{index:02d}   {label}"), id=f"nav-{key}",
                                     classes="active" if key == self.active_page else "")
                            for index, (key, label) in enumerate(self.NAVIGATION, start=1)
                        ],
                        id="nav",
                    )
                    yield Static("↑ ↓ Navigate   ENTER Open", id="sidebar-hint")
                with Vertical(id="main"):
                    yield Static("01 / 06   HARDWARE OVERVIEW\nReview detected system components", id="workspace-header")
                    with ScrollableContainer(id="page-overview", classes="page"):
                        yield Static("Hardware Overview", classes="page-title")
                        yield Static(self._hardware_text(), id="hardware")
                        yield Static(
                            "Review the detected hardware before continuing. No disks or system settings are changed on this screen.",
                            classes="hint",
                        )

                    with ScrollableContainer(id="page-profile", classes="page"):
                        yield Static("Installation Profile", classes="page-title")
                        yield Static(
                            f"Recommended profile: {self.profile}. Select the profile that best matches this computer.",
                            classes="hint",
                        )
                        yield Select([(p, p) for p in PROFILES], value=self.profile, id="profile")

                    with ScrollableContainer(id="page-storage", classes="page"):
                        yield Static("Disk Configuration", classes="page-title")
                        yield Static(
                            "Choose the physical drive(s) that the installer may repartition. "
                            "Highlight a row, then use the role buttons below to assign its purpose. "
                            "Only drives with an assigned role will be erased.",
                            classes="hint",
                        )
                        yield Static("TARGET DISKS", classes="section-title")
                        table = DataTable(id="disks", cursor_type="row", zebra_stripes=True)
                        table.add_columns("Install role", "Device", "Model", "Capacity", "Bus", "Serial / WWN", "Existing partitions", "Mounted at")
                        for disk in self.hw["disks"]:
                            table.add_row(
                                "—",
                                disk["path"],
                                disk["model"] or "Unknown",
                                f"{disk['size'] / (1024**3):.1f} GiB",
                                disk.get("transport") or "—",
                                disk.get("serial") or disk.get("wwn") or "—",
                                ", ".join(self._disk_partitions(disk)) or "—",
                                ", ".join(self._disk_mountpoints(disk)) or "—",
                                key=disk["path"],
                            )
                        yield table
                        yield Static(
                            "No role assigned. Highlight a drive above to choose what it will be used for.",
                            id="disk-selection-status",
                            classes="hint",
                        )
                        with Horizontal(id="disk-role-actions"):
                            yield Button("Use as System", id="disk-role-system")
                            yield Button("Use as Home", id="disk-role-home")
                            yield Button("Use as Data", id="disk-role-data")
                            yield Button("Clear role", id="disk-role-clear")
                        yield Static(
                            "SYSTEM — Arch Linux, EFI boot and root filesystem.  HOME — optional separate /home.  "
                            "DATA — additional storage mounted under /data. Unassigned drives are not modified.",
                            classes="hint",
                        )
                        yield Static("Advanced storage options", classes="section-title")
                        yield Checkbox(
                            "Enable LUKS2 encryption for root and separate /home",
                            value=True,
                            id="encryption-enabled",
                        )
                        yield Input(
                            placeholder="LUKS2 passphrase (minimum 8 characters)",
                            password=True,
                            id="luks-passphrase",
                        )
                        yield Input(
                            placeholder="Confirm LUKS2 passphrase",
                            password=True,
                            id="luks-passphrase-confirm",
                        )
                        yield Static(
                            "Encryption protects data at rest. A separate Home disk is encrypted too; "
                            "otherwise /home is protected by root encryption. The passphrase is never saved or logged.",
                            classes="hint",
                        )

                    with ScrollableContainer(id="page-system", classes="page"):
                        yield Static("System Settings", classes="page-title")
                        yield Static("Set the computer name, user account and filesystem.", classes="hint")
                        with Horizontal(classes="field-row"):
                            yield Input("archlinux", placeholder="Hostname", id="hostname")
                            yield Input("user", placeholder="Username", id="username")
                        with Horizontal(classes="field-row"):
                            yield Static("Kernel: linux-zen", id="kernel-info")
                            yield Select([(fs, fs) for fs in FILESYSTEMS], value="ext4", id="filesystem")
                        yield Static("AUR helper", classes="section-title")
                        yield Select([("paru", "paru"), ("yay", "yay")], value="paru", id="aur-helper")
                        yield Static("User password", classes="section-title")
                        yield Input(placeholder="Enter password for the new user", password=True, id="password")
                        yield Input(placeholder="Confirm user password", password=True, id="password-confirm")
                        yield Static(
                            "The target system will use Europe/Kyiv, en_US.UTF-8 and uk_UA.UTF-8. "
                            "The password is never written to the installation plan or log.",
                            classes="hint",
                        )

                    with ScrollableContainer(id="page-components", classes="page"):
                        yield Static("Software Selection", classes="page-title")
                        yield Static(
                            "Select optional software. Recommended components are preselected for the chosen profile.",
                            classes="hint",
                        )
                        categories = list(dict.fromkeys(
                            self.catalog.get("categories", [])
                            + [item.get("category", "Other") for item in self.catalog["components"]]
                        ))
                        for category in categories:
                            yield Static(category, classes="section-title")
                            if category == "Virtualization":
                                yield Static(
                                    "GNOME Boxes is the recommended simple interface. Choose only one frontend.",
                                    classes="hint",
                                )
                                yield Checkbox("Enable virtualization tools", value=False, id="vm-enabled")
                                yield Select(
                                    [
                                        ("GNOME Boxes (recommended)", "vm-boxes"),
                                        ("Virtual Machine Manager", "vm-manager"),
                                        ("Cockpit Machines", "vm-cockpit"),
                                    ],
                                    value="vm-boxes",
                                    disabled=True,
                                    id="vm-frontend",
                                )
                                continue
                            category_items = [
                                item for item in self.catalog["components"]
                                if item.get("category", "Other") == category
                            ]
                            if not category_items:
                                yield Static("No verified packages in this category.", classes="muted")
                                continue
                            for item in category_items:
                                checkbox = Checkbox(
                                    f"{item['name']} — {item.get('description', item['id'])}",
                                    value=item["id"] in self.default_selected,
                                    id=f"component-{item['id']}",
                                )
                                self.component_checks[item["id"]] = checkbox
                                yield checkbox

                    with ScrollableContainer(id="page-summary", classes="page"):
                        yield Static("Review & Install", classes="page-title")
                        yield Static("Review the complete installation plan before starting.", classes="hint")
                        yield Static("Preparing summary…", id="summary", markup=False)
                        yield Static(
                            "WARNING: All data on selected disks will be permanently destroyed. "
                            "Only disks listed in this plan will be modified.",
                            id="install-warning",
                        )
                        yield Static("Installation progress", classes="section-title")
                        yield ProgressBar(total=4, show_eta=False, id="progress")
                        with Horizontal(id="summary-actions"):
                            yield Button("Save Plan", id="save")
                            yield Button("ERASE SELECTED DISKS & INSTALL", id="install", variant="error")


                    yield Static("↑↓ Navigate   ENTER Select   SPACE Toggle   ESC Back   F10 Exit", id="workspace-key-help")
            with Vertical(id="install-view"):
                yield Static("INSTALLATION IN PROGRESS", id="install-title")
                yield Static("Preparing installation…", id="install-status")
                yield ProgressBar(total=100, show_eta=False, id="install-progress")
                yield Static("0%", id="install-percent")
                yield RichLog(id="install-log", wrap=True, highlight=False, markup=False)
                yield Static("", id="install-result")
        yield Static(
            "TAB / SHIFT+TAB  Move focus    SPACE  Toggle    ENTER  Select    ESC  Back    F10  Exit",
            id="global-key-help",
        )

    def on_key(self, event) -> None:
        if event.key not in {"up", "down", "left", "right"}:
            return
        if not isinstance(self.focused, Checkbox):
            return
        if self.active_page not in {"components", "system"}:
            return
        options = [
            widget for widget in self.query(f"#page-{self.active_page} Checkbox")
            if not widget.disabled
        ]
        if len(options) < 2:
            return
        try:
            index = options.index(self.focused)
        except ValueError:
            return
        delta = -1 if event.key in {"up", "left"} else 1
        options[(index + delta) % len(options)].focus()
        event.prevent_default()
        event.stop()

    def on_mount(self) -> None:
        for key, _ in self.NAVIGATION:
            self.query_one(f"#page-{key}").display = key == self.active_page
        self.query_one("#nav", ListView).focus()
        self.query_one("#install-view").display = False
        self._refresh_summary()

    def show_page(self, page: str) -> None:
        if page not in dict(self.NAVIGATION):
            return
        self.active_page = page
        nav = self.query_one("#nav", ListView)
        nav.index = [key for key, _ in self.NAVIGATION].index(page)
        for key, _ in self.NAVIGATION:
            self.query_one(f"#page-{key}").display = key == page
        for key, _ in self.NAVIGATION:
            self.query_one(f"#nav-{key}", ListItem).set_class(key == page, "active")
        page_index = [key for key, _ in self.NAVIGATION].index(page) + 1
        page_label = dict(self.NAVIGATION)[page].upper()
        descriptions = {
            "overview": "Review detected hardware and platform capabilities",
            "profile": "Choose the installation target and package baseline",
            "storage": "Assign disks and configure encryption",
            "system": "Configure identity, filesystem and credentials",
            "components": "Select optional software and services",
            "summary": "Validate the plan before destructive operations",
        }
        self.query_one("#workspace-header", Static).update(
            f"{page_index:02d} / 06   {page_label}\n{descriptions[page]}"
        )
        self._refresh_summary()
        if page == "storage":
            self.query_one("#disks", DataTable).focus()
        elif page == "profile":
            self.query_one("#profile", Select).focus()
        elif page == "system":
            self.query_one("#hostname", Input).focus()
        elif page == "components":
            self.query_one("#vm-enabled", Checkbox).focus()
        elif page == "summary":
            self.query_one("#save", Button).focus()
        else:
            self.query_one("#nav", ListView).focus()

    def action_go_back(self) -> None:
        if self.install_active:
            return
        nav = self.query_one("#nav", ListView)
        if self.focused is not nav:
            nav.focus()
            return
        order = [key for key, _ in self.NAVIGATION]
        index = order.index(self.active_page)
        if index:
            self.show_page(order[index - 1])
        else:
            self.exit()

    def action_quit(self) -> None:
        if self.install_active:
            self.notify("Installation is running. Please wait until it finishes.", severity="warning")
            return
        self.exit()

    @staticmethod
    def _disk_mountpoints(disk: dict) -> list[str]:
        points = []
        stack = [disk]
        while stack:
            node = stack.pop()
            points.extend(
                point for point in (node.get("mountpoints") or [])
                if isinstance(point, str) and point
            )
            stack.extend(node.get("children") or [])
        return sorted(set(points))

    @staticmethod
    def _disk_partitions(disk: dict) -> list[str]:
        result = []
        for partition in disk.get("partitions") or []:
            name = partition.get("path") or partition.get("name", "partition")
            filesystem = partition.get("fstype") or "unknown"
            size = int(partition.get("size") or 0)
            result.append(f"{name} ({filesystem}, {size / (1024**3):.1f} GiB)")
        return result

    def on_select_changed(self, event: Select.Changed) -> None:
        if event.select.id == "profile" and self.component_checks:
            defaults = set(default_components(str(event.value), self.catalog))
            for component_id, checkbox in self.component_checks.items():
                checkbox.value = component_id in defaults
            self.default_selected = defaults
        self._refresh_summary()

    def _selected_component_ids(self) -> list[str]:
        selected = [
            key for key, checkbox in self.component_checks.items() if checkbox.value
        ] if self.component_checks else list(self.default_selected)
        try:
            if self.query_one("#vm-enabled", Checkbox).value:
                selected.append(str(self.query_one("#vm-frontend", Select).value))
        except Exception:
            pass
        return list(dict.fromkeys(selected))

    def _refresh_summary(self) -> None:
        try:
            profile = str(self.query_one("#profile", Select).value)
            kernel = "linux-zen"
            filesystem = str(self.query_one("#filesystem", Select).value)
            encryption_enabled = self.query_one("#encryption-enabled", Checkbox).value
            helper = str(self.query_one("#aur-helper", Select).value)
        except Exception:
            return
        selected_ids = self._selected_component_ids()
        packages, errors = resolve_packages(selected_ids, self.catalog)
        names = {item["id"]: item["name"] for item in self.catalog["components"]}
        selected_names = [names.get(item, item) for item in selected_ids]
        disk_lines = [
            f"{disk.role.upper()}{' (' + disk.data_name + ')' if disk.data_name else ''}: "
            f"{disk.device} [{disk.stable_id}]"
            for disk in self.disk_choices
        ] or ["No disks selected"]
        summary = [
            "INSTALLATION SUMMARY",
            f"Profile: {profile}",
            f"Kernel: {kernel}    Filesystem: {filesystem}",
            f"Encryption: {'LUKS2 enabled' if encryption_enabled else 'Disabled'}",
            "Partition layout: GPT, 1 GiB EFI FAT32 mounted at /boot; root uses remaining space.",
            "",
            "Selected disks:",
            *[f"  • {line}" for line in disk_lines],
            "",
            f"Components ({len(selected_names)}): {', '.join(selected_names) or 'None'}",
            f"Resolved packages: {len(packages)}    AUR helper: {helper}",
        ]
        if errors:
            summary.extend(["", "Plan errors:", *[f"  • {error}" for error in errors]])
        self.query_one("#summary", Static).update("\n".join(summary))

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        if event.checkbox.id == "vm-enabled":
            self.query_one("#vm-frontend", Select).disabled = not event.value
        elif event.checkbox.id == "encryption-enabled":
            self.query_one("#luks-passphrase", Input).disabled = not event.value
            self.query_one("#luks-passphrase-confirm", Input).disabled = not event.value
        self._refresh_summary()

    def _hardware_text(self) -> str:
        network = ", ".join(self.hw.get("network", [])) or "Not detected"
        return (
            f"CPU: {self.hw['cpu']} ({self.hw['cpu_vendor']})\n"
            f"Memory: {self.hw['memory_kib'] // 1024} MiB\n"
            f"GPU: {', '.join(self.hw['gpus']) or 'Not detected'}\n"
            f"UEFI: {'Yes' if self.hw['uefi'] else 'No'}    "
            f"Laptop: {'Yes' if self.hw['laptop'] else 'No'}    "
            f"Virtual machine: {'Yes' if self.hw['virtual_machine'] else 'No'}    "
            f"KVM: {'Available' if self.hw['kvm'] else 'Unavailable'}\n"
            f"Network interfaces: {network}"
        )

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.row_key is not None:
            self.active_disk_path = str(event.row_key.value)
            self._update_disk_selection_status()

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        # Enter selects the highlighted drive; role assignment is deliberately
        # explicit through the buttons below the table.
        self.active_disk_path = str(event.row_key.value)
        self._update_disk_selection_status()

    def _update_disk_selection_status(self) -> None:
        if not self.active_disk_path:
            message = "No drive highlighted. Select a row in the table above."
        else:
            disk = next((item for item in self.hw["disks"] if item["path"] == self.active_disk_path), None)
            selected = next((item for item in self.disk_choices if item.device == self.active_disk_path), None)
            if disk is None:
                message = "Selected drive is no longer available."
            else:
                model = disk.get("model") or "Unknown model"
                capacity = f"{disk['size'] / (1024**3):.1f} GiB"
                role = selected.role.upper() + (f" ({selected.data_name})" if selected.data_name else "") if selected else "UNASSIGNED"
                message = f"Highlighted: {self.active_disk_path} — {model}, {capacity}. Current role: {role}."
        self.query_one("#disk-selection-status", Static).update(message)

    def _assign_disk_role(self, role: str | None) -> None:
        if not self.active_disk_path:
            self.notify("Select a drive in the table first.", title="No drive selected", severity="warning")
            return
        disk = next((item for item in self.hw["disks"] if item["path"] == self.active_disk_path), None)
        if disk is None:
            self.notify("The selected drive is no longer available. Refresh the disk inventory.", severity="error")
            return
        existing = next((item for item in self.disk_choices if item.device == self.active_disk_path), None)
        if role is None:
            if existing:
                self.disk_choices.remove(existing)
        else:
            if role in {"system", "home"}:
                conflict = next((item for item in self.disk_choices if item.role == role and item.device != self.active_disk_path), None)
                if conflict:
                    self.notify(f"A {role.upper()} drive is already assigned: {conflict.device}. Clear or reassign it first.", title="Role already assigned", severity="warning")
                    return
            data_name = None
            if role == "data":
                used = {item.data_name for item in self.disk_choices if item.role == "data" and item.device != self.active_disk_path}
                index = 1
                while f"data{index}" in used:
                    index += 1
                data_name = f"data{index}"
            selection = DiskSelection(
                device=self.active_disk_path,
                stable_id=disk["stable_id"],
                role=role,
                data_name=data_name,
            )
            if existing:
                self.disk_choices.remove(existing)
            self.disk_choices.append(selection)

        self._refresh_disk_table()
        self._update_disk_selection_status()
        self._refresh_summary()

    def _refresh_disk_table(self) -> None:
        table = self.query_one("#disks", DataTable)
        table.clear(columns=False)
        for disk in self.hw["disks"]:
            selected = next((item for item in self.disk_choices if item.device == disk["path"]), None)
            label = (
                selected.role.upper() + (f":{selected.data_name}" if selected.role == "data" else "")
                if selected else "UNASSIGNED"
            )
            table.add_row(
                label,
                disk["path"],
                disk["model"] or "Unknown",
                f"{disk['size'] / (1024**3):.1f} GiB",
                disk.get("transport") or "—",
                disk.get("serial") or disk.get("wwn") or "—",
                ", ".join(self._disk_partitions(disk)) or "—",
                ", ".join(self._disk_mountpoints(disk)) or "—",
                key=disk["path"],
            )
        if self.active_disk_path:
            try:
                table.move_cursor(row=next(i for i, disk in enumerate(self.hw["disks"]) if disk["path"] == self.active_disk_path), column=0)
            except (StopIteration, Exception):
                pass
        table.focus()

    def on_list_view_selected(self, event: ListView.Selected) -> None:
        item_id = event.item.id or ""
        page = item_id.removeprefix("nav-")
        if page in dict(self.NAVIGATION):
            self.show_page(page)

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "quit":
            if self.install_running:
                self.notify("Installation is running. Use the log to monitor its progress.", severity="warning")
                return
            self.exit()
        elif event.button.id == "disk-role-system":
            self._assign_disk_role("system")
        elif event.button.id == "disk-role-home":
            self._assign_disk_role("home")
        elif event.button.id == "disk-role-data":
            self._assign_disk_role("data")
        elif event.button.id == "disk-role-clear":
            self._assign_disk_role(None)
        elif event.button.id == "save":
            self.save_plan()
        elif event.button.id == "install":
            if self.install_running:
                self.notify("An installation has already been started in this session.", title="Please wait", severity="warning")
                return
            password = self.query_one("#password", Input).value
            password_confirmation = self.query_one("#password-confirm", Input).value
            if not password:
                self.notify("Enter a password for the new user before starting.", title="Missing password", severity="error")
                self.query_one("#password", Input).focus()
                return
            if password != password_confirmation:
                self.notify("User passwords do not match.", title="Password mismatch", severity="error")
                self.query_one("#password-confirm", Input).focus()
                return
            if self.save_plan() is None:
                return
            self.install_running = True
            self.install_active = True
            self._show_install_view()
            self.run_worker(self._install_async, name="installation", exclusive=True)

    def _show_install_view(self) -> None:
        self.query_one("#workspace").display = False
        self.query_one("#workspace-key-help").display = False
        self.query_one("#global-key-help").display = False
        self.query_one("#install-view").display = True
        self.query_one("#install-progress", ProgressBar).update(progress=0)
        self.query_one("#install-percent", Static).update("0%")
        self.query_one("#install-status", Static).update("Starting pre-installation checks…")
        self.query_one("#install-log", RichLog).clear()
        self.query_one("#install-log", RichLog).write("Starting Arch Linux installation.")
        self.query_one("#install").disabled = True
        self.query_one("#save").disabled = True
        self._attach_log_handler()
        self.progress_timer = self.set_interval(0.2, self._drain_log_queue)

    def _attach_log_handler(self) -> None:
        app = self

        class QueueLogHandler(Handler):
            def emit(self, record):
                try:
                    app.log_queue.put_nowait(self.format(record))
                except Exception:
                    self.handleError(record)

        handler = QueueLogHandler()
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%H:%M:%S"))
        handler.setLevel(logging.INFO)
        logging.getLogger().addHandler(handler)
        self.log_handler = handler

    def _drain_log_queue(self) -> None:
        log = self.query_one("#install-log", RichLog)
        while True:
            try:
                line = self.log_queue.get_nowait()
            except queue.Empty:
                break
            log.write(line)

    def _set_install_progress(self, percent: int, message: str) -> None:
        percent = max(0, min(100, percent))
        self.query_one("#install-progress", ProgressBar).update(progress=percent)
        self.query_one("#install-percent", Static).update(f"{percent}%")
        self.query_one("#install-status", Static).update(message)

    def save_plan(self) -> InstallPlan | None:
        components = self._selected_component_ids()
        packages, errors = resolve_packages(components, self.catalog)
        plan = InstallPlan(
            profile=str(self.query_one("#profile", Select).value),
            disks=list(self.disk_choices),
            hostname=self.query_one("#hostname", Input).value.strip(),
            username=self.query_one("#username", Input).value.strip(),
            kernel="linux-zen",
            filesystem=str(self.query_one("#filesystem", Select).value),
            encryption_enabled=self.query_one("#encryption-enabled", Checkbox).value,
            components=components,
            packages=packages,
            aur_helper=str(self.query_one("#aur-helper", Select).value),
        )
        errors.extend(plan.validate())
        if errors:
            self.notify("\n".join(errors), title="Invalid installation plan", severity="error", timeout=8)
            return None
        plan.save(PLAN_PATH)
        self.current_plan = plan
        self._refresh_summary()
        self.notify(f"Plan saved to {PLAN_PATH}", title="Plan saved", severity="information")
        return plan

    async def _install_async(self) -> None:
        succeeded = False
        try:
            plan = self.save_plan()
            if plan is None:
                self._finish_install_view(False, "Installation was not started because the plan is invalid.")
                return

            password_input = self.query_one("#password", Input)
            password_confirm_input = self.query_one("#password-confirm", Input)
            password = password_input.value
            password_confirmation = password_confirm_input.value
            password_input.value = ""
            password_confirm_input.value = ""
            if not password:
                self._finish_install_view(False, "Installation was not started: user password is missing.")
                self.notify("Enter a password for the new user.", title="Missing password", severity="error")
                return
            if password != password_confirmation:
                self._finish_install_view(False, "Installation was not started: user passwords do not match.")
                self.notify("User passwords do not match.", title="Password mismatch", severity="error")
                return
            if any(char in password for char in ("\n", "\r", "\0")):
                self._finish_install_view(False, "Installation was not started: invalid password format.")
                self.notify("Password must not contain line breaks or NUL characters.", severity="error")
                return

            luks_passphrase = None
            if plan.encryption_enabled:
                luks_input = self.query_one("#luks-passphrase", Input)
                confirm_input = self.query_one("#luks-passphrase-confirm", Input)
                luks_passphrase = luks_input.value
                luks_confirmation = confirm_input.value
                luks_input.value = ""
                confirm_input.value = ""
                if len(luks_passphrase) < 8:
                    self._finish_install_view(False, "Installation was not started: LUKS2 passphrase is too short.")
                    self.notify("Use a LUKS2 passphrase with at least 8 characters.", title="Invalid LUKS2 passphrase", severity="error")
                    return
                if luks_passphrase != luks_confirmation:
                    self._finish_install_view(False, "Installation was not started: LUKS2 passphrases do not match.")
                    self.notify("LUKS2 passphrases do not match.", title="Passphrase mismatch", severity="error")
                    return
                if any(char in luks_passphrase for char in ("\n", "\r", "\0")):
                    self._finish_install_view(False, "Installation was not started: invalid LUKS2 passphrase format.")
                    self.notify("LUKS2 passphrase must not contain line breaks or NUL characters.", severity="error")
                    return

            targets = [
                StorageTarget(d.device, d.stable_id, d.role, d.data_name)
                for d in plan.disks
            ]
            minimum_disk = (20 if plan.profile != "Minimal/CLI" else 8) * 1024**3
            self._set_install_progress(5, "Checking selected disks, active swap and mount status…")
            logging.info("Stage 1/4: storage safety preflight")
            blockers = await asyncio.to_thread(
                preflight, targets, min_system_bytes=minimum_disk
            )
            if blockers:
                message = "Storage checks failed: " + "; ".join(blockers)
                logging.error(message)
                self._finish_install_view(False, message)
                self.notify("\n".join(blockers), title="Storage checks failed", severity="error", timeout=12)
                return

            self._set_install_progress(15, "Checking the live environment and package repositories…")
            logging.info("Stage 2/4: live environment and repository preflight")
            preflight_warnings = await asyncio.to_thread(prepare_live_environment, plan, self.hw)

            self._set_install_progress(25, "Storage checks passed. Preparing selected disks…")
            logging.info("Stage 3/4: partition and mount selected disks")
            await asyncio.to_thread(
                partition_and_mount, targets, filesystem=plan.filesystem,
                confirmed=True, min_system_bytes=minimum_disk,
                encryption_enabled=plan.encryption_enabled,
                luks_passphrase=luks_passphrase,
            )

            self._set_install_progress(35, "Installing the base system and selected packages…")
            logging.info("Stage 4/4: install and configure target Arch system")
            warnings = await asyncio.to_thread(
                install_target,
                plan,
                self.hw,
                user_password=password,
                progress_callback=lambda percent, message: self.call_from_thread(
                    self._set_install_progress, percent, message
                ),
            )
            warnings = list(dict.fromkeys(preflight_warnings + warnings))

            logging.info("Installation pipeline completed")
            succeeded = True
            self._set_install_progress(100, "Installation completed successfully.")
            if warnings:
                logging.warning("Optional package warnings: %s", "; ".join(warnings))
                message = f"Installation completed with warnings. See {LOG_PATH}"
                self.notify(message, title="Completed with warnings", severity="warning", timeout=12)
            else:
                message = "Arch Linux installation completed. Remove the ISO and reboot."
                self.notify(message, title="Installation completed")
            self._finish_install_view(True, message)
        except Exception as exc:
            logging.exception("Installation failed")
            message = f"Installation failed: {exc}  |  Log: {LOG_PATH}"
            self._finish_install_view(False, message)
            self.notify(
                f"{exc}\nLog: {LOG_PATH}",
                title="Installation failed",
                severity="error",
                timeout=15,
            )
        finally:
            self._drain_log_queue()
            if self.log_handler is not None:
                logging.getLogger().removeHandler(self.log_handler)
                self.log_handler = None
            if self.progress_timer is not None:
                self.progress_timer.stop()
                self.progress_timer = None
            self.install_active = False

    def _finish_install_view(self, succeeded: bool, message: str) -> None:
        if succeeded:
            self._set_install_progress(100, "Installation completed.")
        self.query_one("#install-result", Static).update(message)
        self.query_one("#install-result").styles.color = "#b7f0d2" if succeeded else "#ffb4a9"
        self.query_one("#install-log", RichLog).write(message)


def main() -> None:
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        filename=LOG_PATH,
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )
    if os.geteuid() != 0:
        raise SystemExit("Run the installer as root from the official Arch ISO.")
    if not os.path.isfile("/etc/arch-release"):
        raise SystemExit("Run the installer from the official Arch Linux ISO.")
    if not os.path.isdir("/sys/firmware/efi"):
        raise SystemExit("UEFI boot is required. Reboot the official Arch ISO in UEFI mode.")
    if os.uname().machine != "x86_64":
        raise SystemExit("Only x86_64 is supported.")
    InstallerApp().run()


if __name__ == "__main__":
    main()
