"""Urwid wizard page construction and selection behavior."""
from __future__ import annotations

import urwid

from ..models import DiskSelection, PROFILES
from ..planner import default_components, resolve_packages
from .navigation import PAGES, DESCRIPTIONS
from .theme import PALETTE, section, muted


class ScreenMixin:
    def _build_root(self):
        self.header = urwid.Text(("header", "  ARCH LINUX INSTALLER                                      Guided setup"))
        self.workspace = urwid.WidgetPlaceholder(self._build_page())
        self.help = urwid.Text(("muted", " ↑↓ Navigate   ←→ Pages   TAB Focus   F6/F7 Steps   SPACE Toggle   ENTER Select   ESC Back   F10 Exit"))
        self.frame = urwid.Frame(
            body=self.workspace,
            header=urwid.AttrMap(self.header, "header"),
            footer=urwid.Pile([urwid.Divider("─"), self.help]),
        )
        self.loop = urwid.MainLoop(self.frame, palette=PALETTE, unhandled_input=self._unhandled, handle_mouse=False)

    def _build_page(self):
        """Build one box-sized wizard page; its ListBox owns vertical scrolling."""
        self.widgets = {}
        self.component_widgets = {}
        index = [item[0] for item in PAGES].index(self.page) + 1
        title = next(label for key, label, _ in PAGES if key == self.page)
        heading = urwid.Pile([
            urwid.Text(("accent", f"STEP {index:02d} / {len(PAGES):02d}   {title.upper()}")),
            urwid.Text(("muted", DESCRIPTIONS[self.page])),
            urwid.Divider("─"),
        ])
        step_labels = [
            f"[{number}] {label}" if key == self.page else f"{number}. {label}"
            for number, (key, label, _) in enumerate(PAGES, 1)
        ]
        step_line = urwid.Text("   ".join(step_labels))
        return urwid.Frame(
            body=self._page_content(),
            header=heading,
            footer=step_line,
        )

    def _page_content(self):
        return {
            "overview": self._overview, "profile": self._profile, "storage": self._storage,
            "system": self._system, "components": self._components, "summary": self._summary,
        }[self.page]()

    def _overview(self):
        rows = [
            section("DETECTED HARDWARE"),
            urwid.Text(f"CPU       {self.hw.get('cpu', 'Unknown')} ({self.hw.get('cpu_vendor', 'Unknown')})"),
            urwid.Text(f"Memory    {self.hw.get('memory_kib', 0) // 1024} MiB"),
            urwid.Text(f"GPU       {', '.join(self.hw.get('gpus', [])) or 'Not detected'}"),
            urwid.Text(f"Network   {', '.join(self.hw.get('network', [])) or 'Not detected'}"),
            urwid.Text(f"UEFI      {'Yes' if self.hw.get('uefi') else 'No'}"),
            urwid.Text(f"Laptop    {'Yes' if self.hw.get('laptop') else 'No'}"),
            urwid.Text(f"VM        {'Yes' if self.hw.get('virtual_machine') else 'No'}"),
            urwid.Divider(), section("STORAGE DEVICES"),
        ]
        for disk in self.hw.get("disks", []):
            rows.append(urwid.Text(f"{disk['path']}  {disk.get('model') or 'Unknown'}  {disk.get('size', 0)/1024**3:.1f} GiB"))
        if not self.hw.get("disks"):
            rows.append(muted("No physical disks detected."))
        rows += [urwid.Divider(), section("RECOMMENDED PROFILE"), urwid.Text(self.profile)]
        return urwid.ListBox(urwid.SimpleFocusListWalker(rows))

    def _profile(self):
        group = []
        buttons = [urwid.RadioButton(group, p, state=p == self.profile, on_state_change=self._profile_changed, user_data=p) for p in PROFILES]
        self.widgets["profile"] = buttons
        return urwid.ListBox(urwid.SimpleFocusListWalker([section("SELECT INSTALLATION PROFILE"), urwid.Text("The profile controls default packages and hardware configuration."), urwid.Divider(), *buttons]))

    def _profile_changed(self, button, state, profile):
        if state:
            self._capture()
            self.profile = profile
            defaults = set(default_components(profile, self.catalog))
            self.component_values = {item["id"]: item["id"] in defaults for item in self.catalog["components"]}
            self._refresh()

    def _storage(self):
        rows = [section("AVAILABLE DISKS"), urwid.Text("Select a disk row. Assign role with S / H / D; X clears it."), urwid.Divider()]
        self.disk_rows = list(self.hw.get("disks", []))
        for i, disk in enumerate(self.disk_rows):
            selection = next((x for x in self.disk_choices if x.device == disk["path"]), None)
            role = selection.role.upper() if selection else "UNASSIGNED"
            label = f"{role:10} {disk['path']:12} {(disk.get('model') or 'Unknown')[:20]:20} {disk.get('size',0)/1024**3:7.1f} GiB"
            button = urwid.Button(("selected" if i == self.disk_index else "button", label), self._select_disk, i)
            rows.append(urwid.AttrMap(button, "button", "button_focus"))
        if not self.disk_rows:
            rows.append(muted("No disks detected."))
        rows += [urwid.Divider(), section("DISK ROLE ACTIONS"), urwid.Text("S System   H Separate /home   D Data   X Clear role"), urwid.Divider(), section("LUKS2 ENCRYPTION")]
        self.widgets["encryption"] = urwid.CheckBox("Encrypt root and separate /home using LUKS2", state=self._encrypt)
        rows += [self.widgets["encryption"], urwid.Text("Passphrase (minimum 8 characters):")]
        self.widgets["luks"] = urwid.Edit("  ", edit_text=self.form["luks"], mask="*")
        self.widgets["luks_confirm"] = urwid.Edit("  ", edit_text=self.form["luks_confirm"], mask="*")
        rows += [self.widgets["luks"], urwid.Text("Confirm passphrase:"), self.widgets["luks_confirm"], muted("Passphrases remain in memory and are never saved or logged.")]
        return urwid.ListBox(urwid.SimpleFocusListWalker(rows))

    def _select_disk(self, button, index):
        self.disk_index = index
        self._refresh()

    def _assign_disk(self, role):
        if not self.disk_rows:
            self._notice("No disk is available.")
            return
        disk = self.disk_rows[self.disk_index]
        existing = next((x for x in self.disk_choices if x.device == disk["path"]), None)
        if role in ("system", "home"):
            conflict = next((x for x in self.disk_choices if x.role == role and x.device != disk["path"]), None)
            if conflict:
                self._notice(f"{role.upper()} role already assigned to {conflict.device}.")
                return
        if existing:
            self.disk_choices.remove(existing)
        if role:
            name = None
            if role == "data":
                used = {x.data_name for x in self.disk_choices if x.role == "data"}
                n = 1
                while f"data{n}" in used:
                    n += 1
                name = f"data{n}"
            self.disk_choices.append(DiskSelection(disk["path"], disk["stable_id"], role, name))
        self._refresh()

    def _system(self):
        rows = [section("SYSTEM IDENTITY"), urwid.Text("Hostname:")]
        self.widgets["hostname"] = urwid.Edit("  ", edit_text=self.form["hostname"])
        self.widgets["username"] = urwid.Edit("  ", edit_text=self.form["username"])
        rows += [self.widgets["hostname"], urwid.Text("Username:"), self.widgets["username"], urwid.Divider(), section("FILESYSTEM")]
        filesystem_group = []
        self.widgets["filesystem"] = urwid.RadioButton(filesystem_group, "ext4", state=self.form["filesystem"] == "ext4")
        self.widgets["btrfs"] = urwid.RadioButton(filesystem_group, "btrfs", state=self.form["filesystem"] == "btrfs")
        rows += [self.widgets["filesystem"], self.widgets["btrfs"], urwid.Text("Kernel: linux-zen (fixed)"), urwid.Divider(), section("AUR HELPER")]
        aur_group = []
        self.widgets["aur"] = urwid.RadioButton(aur_group, "paru", state=self.form["aur"] == "paru")
        self.widgets["yay"] = urwid.RadioButton(aur_group, "yay", state=self.form["aur"] == "yay")
        self.widgets["no_aur"] = urwid.RadioButton(aur_group, "Disabled", state=self.form["aur"] == "none")
        rows += [self.widgets["aur"], self.widgets["yay"], self.widgets["no_aur"], urwid.Divider(), section("USER PASSWORD (REQUIRED)")]
        self.widgets["password"] = urwid.Edit("  ", edit_text=self.form["password"], mask="*")
        self.widgets["password_confirm"] = urwid.Edit("  ", edit_text=self.form["password_confirm"], mask="*")
        rows += [urwid.Text("Password:"), self.widgets["password"], urwid.Text("Confirm password:"), self.widgets["password_confirm"], muted("Europe/Kyiv · en_US.UTF-8 + uk_UA.UTF-8 · us + ua")]
        return urwid.ListBox(urwid.SimpleFocusListWalker(rows))

    def _components(self):
        rows = [section("OPTIONAL SOFTWARE"), urwid.Text("Space toggles a package. Profile defaults are preselected."), urwid.Divider()]
        categories = list(dict.fromkeys(self.catalog.get("categories", []) + [x.get("category", "Other") for x in self.catalog["components"]]))
        for category in categories:
            rows.append(section(category))
            if category == "Virtualization":
                self.widgets["vm_enabled"] = urwid.CheckBox("Enable virtualization tools", state=self.vm_enabled)
                rows.append(self.widgets["vm_enabled"])
                group = []
                for key, label in (("vm-boxes", "GNOME Boxes (recommended)"), ("vm-manager", "Virtual Machine Manager"), ("vm-cockpit", "Cockpit Machines")):
                    name = {"vm-boxes":"vm_frontend","vm-manager":"vm_manager","vm-cockpit":"vm_cockpit"}[key]
                    self.widgets[name] = urwid.RadioButton(group, label, state=self.vm_frontend == key, user_data=key)
                    rows.append(self.widgets[name])
                continue
            for item in self.catalog["components"]:
                if item.get("category", "Other") != category:
                    continue
                cid = item["id"]
                check = urwid.CheckBox(f"{item['name']} — {item.get('description', cid)}", state=self.component_values.get(cid, False))
                self.component_widgets[cid] = check
                rows.append(check)
        return urwid.ListBox(urwid.SimpleFocusListWalker(rows))

    def _selected_components(self):
        self._capture()
        selected = [cid for cid, value in self.component_values.items() if value]
        if self.vm_enabled:
            selected.append(self.vm_frontend)
        return list(dict.fromkeys(selected))

    def _summary_text(self):
        components = self._selected_components()
        packages, errors = resolve_packages(components, self.catalog)
        disks = [f"{d.role.upper()}: {d.device} [{d.stable_id}]" for d in self.disk_choices] or ["No disks selected"]
        lines = [f"Profile: {self.profile}", "Kernel: linux-zen",
                 f"Filesystem: {self.form['filesystem']}", f"Encryption: {'LUKS2' if self._encrypt else 'Disabled'}",
                 "Selected disks:", *[f"  {x}" for x in disks],
                 f"Optional components: {len(components)}", f"Resolved packages: {len(packages)}"]
        if errors:
            lines += ["Package selection errors:", *errors]
        return "\n".join(lines)

    def _summary(self):
        _, errors = resolve_packages(self._selected_components(), self.catalog)
        rows = [section("INSTALLATION SUMMARY"), urwid.Text(self._summary_text()), urwid.Divider(),
                urwid.AttrMap(urwid.Text("WARNING: ALL DATA ON SELECTED DISKS WILL BE PERMANENTLY DESTROYED."), "danger"),
                urwid.Divider()]
        self.widgets["save"] = urwid.Button("Save installation plan", self._save_plan)
        self.widgets["install"] = urwid.Button("ERASE SELECTED DISKS AND INSTALL", self._start_install)
        rows += [self.widgets["save"], urwid.AttrMap(self.widgets["install"], "danger", "selected_focus")]
        if errors:
            rows.append(urwid.Text("\n".join(errors)))
        return urwid.ListBox(urwid.SimpleFocusListWalker(rows))
