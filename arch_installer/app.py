"""Textual user interface entry point."""
from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

from textual.app import App, ComposeResult
from textual.containers import Horizontal, ScrollableContainer, Vertical
from textual.widgets import Header, Footer, Static, Button, Select, Input, Checkbox, DataTable, ProgressBar, TabbedContent, TabPane

from .hardware import inventory, suggest_profile
from .models import InstallPlan, DiskSelection, PROFILES, KERNELS, FILESYSTEMS
from .planner import load_catalog, default_components, resolve_packages
from .storage import StorageTarget, preflight, partition_and_mount
from .system import install_target, prepare_live_environment

RUN_DIR = Path("/run/arch-installer")
PLAN_PATH = RUN_DIR / "plan.json"
LOG_PATH = RUN_DIR / "installer.log"


class InstallerApp(App):
    TITLE = "Arch Linux Installer"
    CSS = """
    Screen { align: center middle; padding: 0; }
    #app-frame {
        width: 108;
        height: 38;
        max-width: 100%;
        max-height: 100%;
        border: round $accent;
        padding: 0 1;
    }
    #brand { height: 3; content-align: center middle; text-style: bold; }
    #step-title { height: 2; content-align: left middle; color: $accent; text-style: bold; }
    #step-help { height: 2; color: $text-muted; }
    #tabs { height: 1fr; }
    ContentTabs { display: none; }
    TabPane { padding: 1; }
    #summary { border: round $warning; padding: 1; height: auto; }
    #actions { height: 3; align: right middle; }
    #navigation { height: 3; align: left middle; }
    #step-counter { width: 1fr; content-align: center middle; color: $text-muted; }
    .wide { width: 1fr; }
    .hint { color: $text-muted; height: auto; }
    DataTable { height: 1fr; }
    ScrollableContainer { height: 1fr; }
    """

    def __init__(self):
        super().__init__()
        self.hw = inventory()
        self.catalog = load_catalog()
        self.profile = suggest_profile(self.hw)
        self.disk_choices: list[DiskSelection] = []
        self.component_checks: dict[str, Checkbox] = {}
        self.default_selected = set(default_components(self.profile, self.catalog))
        self.current_plan: InstallPlan | None = None

    STEPS = [
        ("overview", "1. Огляд обладнання", "Перегляньте знайдене обладнання. Налаштування дисків на цьому етапі не змінюються."),
        ("profile-tab", "2. Профіль системи", "Оберіть тип системи. Інсталятор запропонує профіль автоматично."),
        ("storage-tab", "3. Диски", "Оберіть системний диск. Додатково можна призначити окремі диски для Home та Data."),
        ("system-tab", "4. Налаштування системи", "Задайте ім’я комп’ютера, користувача, пароль, ядро та файлову систему."),
        ("components-tab", "5. Компоненти", "Оберіть додаткові програми та можливості. Необов’язкові компоненти можна пропустити."),
        ("summary-tab", "6. Перевірка та встановлення", "Уважно перевірте вибір. Форматування почнеться лише після натискання кнопки встановлення."),
    ]

    def __init__(self):
        super().__init__()
        self.hw = inventory()
        self.catalog = load_catalog()
        self.profile = suggest_profile(self.hw)
        self.disk_choices: list[DiskSelection] = []
        self.component_checks: dict[str, Checkbox] = {}
        self.default_selected = set(default_components(self.profile, self.catalog))
        self.current_plan: InstallPlan | None = None
        self.step_index = 0

    def compose(self) -> ComposeResult:
        with Vertical(id="app-frame"):
            yield Static("ARCH LINUX INSTALLER", id="brand")
            yield Static("", id="step-title")
            yield Static("", id="step-help")
            with TabbedContent(initial="overview", id="tabs"):
                with TabPane("Overview", id="overview"):
                    with ScrollableContainer():
                        yield Static(self._hardware_text(), id="hardware")
                        yield Static(
                            "Обладнання визначено автоматично. Диски залишаються недоторканими до фінального підтвердження.",
                            classes="hint",
                        )

                with TabPane("Profile", id="profile-tab"):
                    with ScrollableContainer():
                        yield Static("Профіль визначає набір драйверів та програм за замовчуванням.")
                        yield Select([(p, p) for p in PROFILES], value=self.profile, id="profile")

                with TabPane("Storage", id="storage-tab"):
                    with ScrollableContainer():
                        yield Static(
                            "Натисніть Enter на рядку диска, щоб призначити роль. Повторні натискання змінюють роль. "
                            "Перший диск — System, другий — Home, наступні — Data.",
                            classes="hint",
                        )
                        table = DataTable(id="disks")
                        table.add_columns(
                            "Роль", "Пристрій", "Модель", "Розмір", "Тип", "Серійний номер / WWN",
                            "Стабільний ID", "Розділи", "Точки монтування",
                        )
                        for disk in self.hw["disks"]:
                            size = f"{disk['size'] / (1024**3):.1f} GiB"
                            mounted = ", ".join(self._disk_mountpoints(disk)) or "—"
                            serial = disk.get("serial") or disk.get("wwn") or "—"
                            partitions = ", ".join(self._disk_partitions(disk)) or "—"
                            table.add_row(
                                "—", disk["path"], disk["model"], size,
                                disk.get("transport") or "—", serial, disk["stable_id"],
                                partitions, mounted, key=disk["path"],
                            )
                        yield table

                with TabPane("System", id="system-tab"):
                    with ScrollableContainer():
                        yield Static("Основні параметри майбутньої системи.")
                        with Horizontal():
                            yield Input("archlinux", placeholder="Ім’я комп’ютера (hostname)", id="hostname", classes="wide")
                            yield Input("user", placeholder="Ім’я користувача", id="username", classes="wide")
                        with Horizontal():
                            yield Select([(kernel, kernel) for kernel in KERNELS], value="linux", id="kernel")
                            yield Select([(fs, fs) for fs in FILESYSTEMS], value="ext4", id="filesystem")
                        yield Static("AUR helper — використовується лише для вибраних AUR-компонентів.", classes="hint")
                        yield Select([("paru", "paru"), ("yay", "yay")], value="paru", id="aur-helper")
                        yield Static("Пароль нового користувача. Не зберігається у файлі плану чи журналі.", classes="hint")
                        yield Input(placeholder="Пароль", password=True, id="password")

                with TabPane("Components", id="components-tab"):
                    with ScrollableContainer():
                        yield Static("Позначте лише те, що вам потрібно. Усі ці компоненти можна не встановлювати.")
                        categories = list(dict.fromkeys(
                            self.catalog.get("categories", [])
                            + [item.get("category", "Other") for item in self.catalog["components"]]
                        ))
                        for category in categories:
                            yield Static(category)
                            if category == "Virtualization":
                                yield Static(
                                    "GNOME Boxes — рекомендований простий інтерфейс. Інші варіанти доступні у списку.",
                                    classes="hint",
                                )
                                yield Checkbox("Встановити засоби віртуалізації", value=False, id="vm-enabled")
                                yield Select(
                                    [
                                        ("GNOME Boxes — рекомендовано", "vm-boxes"),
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
                                yield Static("Немає перевірених пакетів у цій категорії.", classes="hint")
                                continue
                            for item in category_items:
                                checkbox = Checkbox(
                                    f"{item['name']} — {item.get('description', item['id'])}",
                                    value=item["id"] in self.default_selected,
                                    id=f"component-{item['id']}",
                                )
                                self.component_checks[item["id"]] = checkbox
                                yield checkbox

                with TabPane("Summary", id="summary-tab"):
                    with ScrollableContainer():
                        yield Static("Підготовка підсумку…", id="summary")
                        yield Static("Хід встановлення", classes="hint")
                        yield ProgressBar(total=4, show_eta=False, id="progress")
                        with Horizontal():
                            yield Button("Зберегти план", id="save")
                            yield Button("Стерти вибрані диски та встановити", id="install", variant="error")

            with Horizontal(id="navigation"):
                yield Button("← Назад", id="back", disabled=True)
                yield Static("", id="step-counter")
                yield Button("Далі →", id="next", variant="primary")
            with Horizontal(id="actions"):
                yield Button("Вийти", id="quit")
        yield Footer()

    def on_mount(self) -> None:
        self._update_step()
        self._refresh_summary()

    def _update_step(self) -> None:
        step_id, title, help_text = self.STEPS[self.step_index]
        self.query_one("#tabs", TabbedContent).active = step_id
        self.query_one("#step-title", Static).update(title)
        self.query_one("#step-help", Static).update(help_text)
        self.query_one("#step-counter", Static).update(
            f"Крок {self.step_index + 1} з {len(self.STEPS)}"
        )
        self.query_one("#back", Button).disabled = self.step_index == 0
        next_button = self.query_one("#next", Button)
        next_button.label = "Завершити перегляд" if self.step_index == len(self.STEPS) - 1 else "Далі →"
        next_button.disabled = self.step_index == len(self.STEPS) - 1

    def _go_next(self) -> None:
        if self.step_index == 2 and not any(d.role == "system" for d in self.disk_choices):
            self.notify("Оберіть системний диск, перш ніж продовжити.", title="Потрібен системний диск", severity="warning")
            return
        if self.step_index == 3:
            hostname = self.query_one("#hostname", Input).value.strip()
            username = self.query_one("#username", Input).value.strip()
            if not hostname or not username:
                self.notify("Заповніть ім’я комп’ютера та користувача.", title="Не всі поля заповнені", severity="warning")
                return
        if self.step_index < len(self.STEPS) - 1:
            self.step_index += 1
            self._update_step()
            self._refresh_summary()

    def _go_back(self) -> None:
        if self.step_index > 0:
            self.step_index -= 1
            self._update_step()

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
        selected = (
            [key for key, checkbox in self.component_checks.items() if checkbox.value]
            if self.component_checks else list(self.default_selected)
        )
        try:
            vm_enabled = self.query_one("#vm-enabled", Checkbox).value
            if vm_enabled:
                selected.append(str(self.query_one("#vm-frontend", Select).value))
        except Exception:
            pass
        return list(dict.fromkeys(selected))

    def _refresh_summary(self) -> None:
        try:
            profile = str(self.query_one("#profile", Select).value)
            kernel = str(self.query_one("#kernel", Select).value)
            filesystem = str(self.query_one("#filesystem", Select).value)
            helper = str(self.query_one("#aur-helper", Select).value)
        except Exception:
            return
        selected_ids = self._selected_component_ids()
        packages, errors = resolve_packages(selected_ids, self.catalog)
        names = {
            item["id"]: item["name"] for item in self.catalog["components"]
        }
        selected_names = [names.get(item, item) for item in selected_ids]
        disk_lines = [
            f"- {disk.role.upper()}{' (' + disk.data_name + ')' if disk.data_name else ''}: "
            f"{disk.device} [{disk.stable_id}]"
            for disk in self.disk_choices
        ] or ["- No disks selected"]
        summary = [
            "FINAL INSTALLATION SUMMARY",
            f"Profile: {profile}",
            f"Kernel: {kernel} | Filesystem: {filesystem}",
            "System layout: GPT, 1 GiB EFI FAT32 at /boot, root on remaining space.",
            "Selected disks:",
            *disk_lines,
            f"Components ({len(selected_names)}): {', '.join(selected_names) or 'none'}",
            f"Resolved packages: {len(packages)} | AUR helper: {helper}",
        ]
        if errors:
            summary.extend(["Plan errors:", *[f"- {error}" for error in errors]])
        summary.extend([
            "",
            "WARNING: every selected disk will be erased. Unselected disks remain untouched.",
            "Press “Erase selected disks and install” only after checking every disk role.",
        ])
        try:
            self.query_one("#summary", Static).update("\n".join(summary))
        except Exception:
            pass

    def on_checkbox_changed(self, event: Checkbox.Changed) -> None:
        if event.checkbox.id == "vm-enabled":
            self.query_one("#vm-frontend", Select).disabled = not event.value
            self._refresh_summary()
        elif event.checkbox.id and event.checkbox.id.startswith("component-"):
            self._refresh_summary()

    def _hardware_text(self) -> str:
        network = ", ".join(self.hw.get("network", [])) or "not detected"
        return (
            f"CPU: {self.hw['cpu']} ({self.hw['cpu_vendor']}) | "
            f"RAM: {self.hw['memory_kib'] // 1024} MiB | "
            f"UEFI: {self.hw['uefi']} | Laptop: {self.hw['laptop']} | "
            f"VM: {self.hw['virtual_machine']} | KVM: {self.hw['kvm']}\n"
            f"GPU: {', '.join(self.hw['gpus']) or 'Unknown'}\n"
            f"Network adapters: {network}"
        )

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        device = str(event.row_key.value)
        existing = next((d for d in self.disk_choices if d.device == device), None)
        if existing:
            if existing.role == "system":
                self.disk_choices.remove(existing)
            elif existing.role == "home":
                self.disk_choices.remove(existing)
                used = {d.data_name for d in self.disk_choices if d.role == "data"}
                index = 1
                while f"data{index}" in used:
                    index += 1
                existing.role = "data"
                existing.data_name = f"data{index}"
                self.disk_choices.append(existing)
            else:
                self.disk_choices.remove(existing)
        else:
            found = next((d for d in self.hw["disks"] if d["path"] == device), None)
            if found:
                if not any(d.role == "system" for d in self.disk_choices):
                    role, data_name = "system", None
                elif not any(d.role == "home" for d in self.disk_choices):
                    role, data_name = "home", None
                else:
                    used = {d.data_name for d in self.disk_choices if d.role == "data"}
                    index = 1
                    while f"data{index}" in used:
                        index += 1
                    role, data_name = "data", f"data{index}"
                self.disk_choices.append(DiskSelection(
                    device=device, stable_id=found["stable_id"], role=role, data_name=data_name
                ))

        table = self.query_one("#disks", DataTable)
        for disk in self.hw["disks"]:
            selected = next((x for x in self.disk_choices if x.device == disk["path"]), None)
            label = selected.role.upper() + (f":{selected.data_name}" if selected.role == "data" else "") if selected else "—"
            table.update_cell(disk["path"], "Role", label)
        self._refresh_summary()

    def on_button_pressed(self, event: Button.Pressed) -> None:
        if event.button.id == "quit":
            self.exit()
        elif event.button.id == "back":
            self._go_back()
        elif event.button.id == "next":
            self._go_next()
        elif event.button.id == "save":
            self.save_plan()
        elif event.button.id == "install":
            self.run_worker(self._install_async, name="installation", exclusive=True)

    def save_plan(self) -> InstallPlan | None:
        profile = str(self.query_one("#profile", Select).value)
        components = self._selected_component_ids()
        packages, errors = resolve_packages(components, self.catalog)
        plan = InstallPlan(
            profile=profile,
            disks=list(self.disk_choices),
            hostname=self.query_one("#hostname", Input).value.strip(),
            username=self.query_one("#username", Input).value.strip(),
            kernel=str(self.query_one("#kernel", Select).value),
            filesystem=str(self.query_one("#filesystem", Select).value),
            components=components,
            packages=packages,
            aur_helper=str(self.query_one("#aur-helper", Select).value),
        )
        errors.extend(plan.validate())
        if errors:
            self.notify("\n".join(errors), title="Plan is invalid", severity="error", timeout=8)
            return None
        plan.save(PLAN_PATH)
        self.current_plan = plan
        self._refresh_summary()
        self.notify(f"Plan saved to {PLAN_PATH}", title="Ready", severity="information")
        return plan

    async def _install_async(self) -> None:
        button = self.query_one("#install", Button)
        button.disabled = True
        try:
            plan = self.save_plan()
            if plan is None:
                return
            password_input = self.query_one("#password", Input)
            password = password_input.value
            password_input.value = ""
            if not password:
                self.notify("Enter a password for the new user.", severity="error")
                return
            if any(char in password for char in ("\\n", "\\r", "\\0")):
                self.notify("Password must not contain line breaks or NUL characters.", severity="error")
                return
            targets = [
                StorageTarget(d.device, d.stable_id, d.role, d.data_name)
                for d in plan.disks
            ]
            progress = self.query_one("#progress", ProgressBar)
            progress.update(progress=0)
            logging.info("Stage: live environment and repository preflight")
            self.notify("Checking the live ISO, timezone, tools and repositories…", title="Pre-install checks")
            preflight_warnings = await asyncio.to_thread(prepare_live_environment, plan, self.hw)
            if preflight_warnings:
                self.notify("\n".join(preflight_warnings), title="Pre-install warnings", severity="warning", timeout=12)
            progress.update(progress=1)
            minimum_disk = (20 if plan.profile != "Minimal/CLI" else 8) * 1024**3
            blockers = preflight(targets, min_system_bytes=minimum_disk)
            if blockers:
                self.notify("\n".join(blockers), title="Storage preflight failed", severity="error", timeout=12)
                return
            progress.update(progress=2)

            logging.info("Stage: partition and mount selected disks")
            self.notify("Storage checks passed. Partitioning selected disks…", title="Installation started")
            await asyncio.to_thread(
                partition_and_mount, targets, filesystem=plan.filesystem,
                confirmed=True, min_system_bytes=minimum_disk
            )
            progress.update(progress=3)
            logging.info("Stage: install and configure target Arch system")
            self.notify("Disks prepared. Installing Arch Linux base system…", title="Installation")
            warnings = await asyncio.to_thread(install_target, plan, self.hw, user_password=password)
            warnings = list(dict.fromkeys(preflight_warnings + warnings))
            progress.update(progress=4)
            logging.info("Stage: installation pipeline completed")
            if warnings:
                logging.warning("Optional package warnings: %s", "; ".join(warnings))
                self.notify(
                    f"System installed with warnings. See {LOG_PATH}",
                    title="Installation completed",
                    severity="warning",
                    timeout=12,
                )
            else:
                self.notify("Arch Linux installation completed. Review the log before rebooting.", title="Completed")
        except Exception as exc:
            logging.exception("Installation failed")
            self.notify(
                f"{exc}\nLog: {LOG_PATH}",
                title="Installation failed",
                severity="error",
                timeout=15,
            )
        finally:
            button.disabled = False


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
