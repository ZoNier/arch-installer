"""Textual user interface entry point."""
from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path

from textual.app import App, ComposeResult
from textual.containers import Horizontal, ScrollableContainer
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
    STEPS = (
        ("overview", "Огляд"),
        ("profile-tab", "Профіль"),
        ("storage-tab", "Диски"),
        ("system-tab", "Система"),
        ("components-tab", "Програми"),
        ("summary-tab", "Перевірка та запуск"),
    )

    CSS = """
    Screen { padding: 1 2; }
    #intro { height: auto; padding: 1; background: $boost; border: round $accent; }
    #navigation { height: 3; align: center middle; }
    #step-status { width: 1fr; content-align: center middle; text-style: bold; }
    #tabs { height: 1fr; }
    TabPane { padding: 1; }
    #summary { border: round $warning; padding: 1; height: auto; }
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
        self.current_plan: InstallPlan | None = None

    def compose(self) -> ComposeResult:
        yield Header()
        yield Static(
            "МАЙСТЕР ВСТАНОВЛЕННЯ ARCH LINUX\n"
            "Оберіть потрібні параметри та переходьте кнопкою «Далі». "
            "Можна також натискати назви розділів угорі. Налаштування дисків "
            "застосуються лише після фінального підтвердження.",
            id="intro",
        )
        with Horizontal(id="navigation"):
            yield Button("← Назад", id="step-back", disabled=True)
            yield Static("КРОК 1 ІЗ 6 — ОГЛЯД", id="step-status")
            yield Button("Далі →", id="step-next", variant="primary")
        with TabbedContent(initial="overview", id="tabs"):
            with TabPane("1. Огляд", id="overview"):
                with ScrollableContainer():
                    yield Static(self._hardware_text(), id="hardware")
                    yield Static(
                        "Це інформація про ваш комп’ютер. На цьому етапі жодні зміни не вносяться."
                    )

            with TabPane("2. Профіль", id="profile-tab"):
                with ScrollableContainer():
                    yield Static("Ми запропонували профіль автоматично. Якщо не впевнені — залиште рекомендований варіант.")
                    yield Select([(p, p) for p in PROFILES], value=self.profile, id="profile")

            with TabPane("3. Диски", id="storage-tab"):
                with ScrollableContainer():
                    yield Static(
                        "Натисніть Enter на диску, щоб призначити йому роль. Перший диск — системний, "
                        "другий — необов’язковий /home, наступні — для даних. Повторне натискання змінює роль. "
                        "Усі диски з призначеною роллю буде очищено під час встановлення."
                    )
                    table = DataTable(id="disks")
                    table.add_columns(
                        "Роль", "Пристрій", "Модель", "Розмір", "Тип", "Серійний № / WWN",
                        "ID диска", "Розділи", "Підключено",
                    )
                    for disk in self.hw["disks"]:
                        size = f"{disk['size'] / (1024**3):.1f} GiB"
                        mounted = ", ".join(self._disk_mountpoints(disk))
                        serial = disk.get("serial") or disk.get("wwn") or "—"
                        partitions = ", ".join(self._disk_partitions(disk)) or "—"
                        table.add_row(
                            "—", disk["path"], disk["model"], size,
                            disk.get("transport") or "—", serial, disk["stable_id"],
                            partitions, mounted, key=disk["path"],
                        )
                    yield table

            with TabPane("4. Система", id="system-tab"):
                with ScrollableContainer():
                    yield Static("Назва комп’ютера, ім’я користувача та параметри системи.")
                    with Horizontal():
                        yield Input("archlinux", placeholder="Назва ПК (hostname)", id="hostname", classes="wide")
                        yield Input("user", placeholder="Ім’я користувача", id="username", classes="wide")
                    with Horizontal():
                        yield Select([(kernel, kernel) for kernel in KERNELS], value="linux", id="kernel")
                        yield Select([(fs, fs) for fs in FILESYSTEMS], value="ext4", id="filesystem")
                    yield Static("Допоміжна програма AUR (потрібна лише для окремих додаткових програм)")
                    yield Select([("paru", "paru"), ("yay", "yay")], value="paru", id="aur-helper")
                    yield Static(
                        "Пароль нового користувача. Пароль не зберігається у файлах плану чи журналах."
                    )
                    yield Input(placeholder="Введіть пароль", password=True, id="password")

            with TabPane("5. Програми", id="components-tab"):
                with ScrollableContainer():
                    yield Static("Позначте програми, які хочете встановити. Необов’язкові компоненти можна не вибирати. Якщо не знаєте, що обрати — залиште рекомендовані значення.")
                    categories = list(dict.fromkeys(
                        self.catalog.get("categories", [])
                        + [item.get("category", "Other") for item in self.catalog["components"]]
                    ))
                    for category in categories:
                        yield Static(category)
                        if category == "Virtualization":
                            yield Static(
                                "Оберіть один інтерфейс для віртуальних машин. GNOME Boxes — найпростіший рекомендований варіант."
                            )
                            yield Checkbox("Встановити засоби віртуалізації", value=False, id="vm-enabled")
                            yield Select(
                                [
                                    ("GNOME Boxes — recommended", "vm-boxes"),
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
                            yield Static("У цій категорії поки немає доступних перевірених програм.")
                            continue
                        for item in category_items:
                            checkbox = Checkbox(
                                f"{item['name']} — {item.get('description', item['id'])}",
                                value=item["id"] in self.default_selected,
                                id=f"component-{item['id']}",
                            )
                            self.component_checks[item["id"]] = checkbox
                            yield checkbox

            with TabPane("6. Перевірка", id="summary-tab"):
                with ScrollableContainer():
                    yield Static("Підготовка підсумку…", id="summary")
                    yield Static("Після перевірки натисніть червону кнопку нижче. До цього моменту диски не змінюються.")
                    yield Static("Хід встановлення")
                    yield ProgressBar(total=4, show_eta=False, id="progress")
                    with Horizontal():
                        yield Button("Зберегти план", id="save")
                        yield Button("ПОЧАТИ: стерти вибрані диски та встановити", id="install", variant="error")

        with Horizontal(id="actions"):
            yield Button("Вийти", id="quit")
        yield Footer()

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

    def on_mount(self) -> None:
        self._update_navigation()
        self._refresh_summary()

    def on_tabbed_content_tab_activated(self, event: TabbedContent.TabActivated) -> None:
        self._update_navigation()
        self._refresh_summary()

    def _update_navigation(self) -> None:
        tabs = self.query_one("#tabs", TabbedContent)
        active = tabs.active
        index = next((i for i, step in enumerate(self.STEPS) if step[0] == active), 0)
        title = self.STEPS[index][1].upper()
        self.query_one("#step-status", Static).update(
            f"КРОК {index + 1} ІЗ {len(self.STEPS)} — {title}"
        )
        back = self.query_one("#step-back", Button)
        forward = self.query_one("#step-next", Button)
        back.disabled = index == 0
        forward.disabled = index == len(self.STEPS) - 1
        forward.label = "Перейти до перевірки →" if index == len(self.STEPS) - 2 else "Далі →"

    def _navigate_step(self, offset: int) -> None:
        tabs = self.query_one("#tabs", TabbedContent)
        index = next((i for i, step in enumerate(self.STEPS) if step[0] == tabs.active), 0)
        target = max(0, min(len(self.STEPS) - 1, index + offset))
        tabs.active = self.STEPS[target][0]
        self._update_navigation()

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
            "ПІДСУМОК ВСТАНОВЛЕННЯ",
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
            "УВАГА: усі диски з призначеними ролями буде повністю очищено. Інші диски не змінюються.",
            "Уважно перевірте список дисків перед початком встановлення.",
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
            f"Процесор: {self.hw['cpu']} ({self.hw['cpu_vendor']}) | "
            f"ОЗП: {self.hw['memory_kib'] // 1024} MiB | "
            f"UEFI: {self.hw['uefi']} | Ноутбук: {self.hw['laptop']} | "
            f"VM: {self.hw['virtual_machine']} | KVM: {self.hw['kvm']}\n"
            f"GPU: {', '.join(self.hw['gpus']) or 'Unknown'}\n"
            f"Мережеві адаптери: {network}"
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
        if event.button.id == "step-back":
            self._navigate_step(-1)
        elif event.button.id == "step-next":
            self._navigate_step(1)
        elif event.button.id == "quit":
            self.exit()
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
