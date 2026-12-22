import asyncio
from types import SimpleNamespace

from textual.widgets import Checkbox, DataTable, Label, ListItem, RichLog, Select

from arch_installer import app as app_module


def _hardware(disks=None):
    return {
        "architecture": "x86_64",
        "cpu_vendor": "Intel",
        "cpu": "Intel Test CPU",
        "memory_kib": 8 * 1024 * 1024,
        "gpus": ["Intel UHD Graphics"],
        "disks": disks or [],
        "uefi": True,
        "virtual_machine": False,
        "laptop": False,
        "network": [],
        "kvm": False,
    }


def test_installer_tui_uses_keyboard_wizard_and_keeps_vm_selection(monkeypatch):
    monkeypatch.setattr(app_module, "inventory", lambda: _hardware())

    async def exercise():
        app = app_module.InstallerApp()
        async with app.run_test(size=(140, 50)) as pilot:
            assert app.query_one("#nav")
            assert app.query_one("#nav-overview")
            assert app.query_one("#page-overview").display
            assert not app.query_one("#install-view").display
            app.show_page("profile")
            assert app.query_one("#page-profile").display
            assert not app.query_one("#page-overview").display
            vm_enabled = app.query_one("#vm-enabled", Checkbox)
            vm_frontend = app.query_one("#vm-frontend", Select)
            assert vm_frontend.value == "vm-boxes"
            assert vm_frontend.disabled
            vm_enabled.value = True
            await pilot.pause()
            assert not vm_frontend.disabled
            assert "vm-boxes" in app._selected_component_ids()
            assert "vm-manager" not in app._selected_component_ids()

    asyncio.run(exercise())


def test_disk_selection_rebuilds_table_without_cell_key_errors(monkeypatch):
    disk = {
        "path": "/dev/sda",
        "name": "sda",
        "model": "Test SSD",
        "size": 256 * 1024**3,
        "serial": "TEST123",
        "wwn": None,
        "transport": "sata",
        "stable_id": "TEST123",
        "partitions": [],
        "mountpoints": [],
    }
    monkeypatch.setattr(app_module, "inventory", lambda: _hardware([disk]))

    async def exercise():
        app = app_module.InstallerApp()
        async with app.run_test(size=(140, 50)):
            app.show_page("storage")
            event = SimpleNamespace(row_key=SimpleNamespace(value="/dev/sda"))
            app.on_data_table_row_selected(event)
            assert app.disk_choices == []
            assert app.active_disk_path == "/dev/sda"
            app._assign_disk_role("system")
            assert len(app.disk_choices) == 1
            assert app.disk_choices[0].role == "system"
            table = app.query_one("#disks", DataTable)
            assert table.row_count == 1

    asyncio.run(exercise())


def test_install_action_switches_to_progress_and_cannot_start_twice(monkeypatch):
    monkeypatch.setattr(app_module, "inventory", lambda: _hardware())

    async def exercise():
        app = app_module.InstallerApp()
        async with app.run_test(size=(140, 50)):
            calls = []
            app.query_one("#password").value = "test-password"
            app.query_one("#password-confirm").value = "test-password"
            app.save_plan = lambda: object()
            app.run_worker = lambda *args, **kwargs: calls.append((args, kwargs))
            event = SimpleNamespace(button=SimpleNamespace(id="install"))
            app.on_button_pressed(event)
            assert app.install_running
            assert not app.query_one("#workspace").display
            assert app.query_one("#install-view").display
            assert app.query_one("#install-view").parent.id == "window"
            assert app.query_one("#titlebar").display
            assert not app.query_one("#workspace-key-help").display
            assert not app.query_one("#global-key-help").display
            assert app.query_one("#install").disabled
            assert app.query_one("#install-log", RichLog)
            app.on_button_pressed(event)
            assert len(calls) == 1

    asyncio.run(exercise())



def test_storage_advanced_options_are_below_disk_table_and_luks_is_not_on_system_page(monkeypatch):
    monkeypatch.setattr(app_module, "inventory", lambda: _hardware())

    async def exercise():
        app = app_module.InstallerApp()
        async with app.run_test(size=(140, 50)):
            storage = app.query_one("#page-storage")
            system = app.query_one("#page-system")
            assert storage.query_one("#disks", DataTable)
            assert storage.query_one("#encryption-enabled", Checkbox)
            assert storage.query_one("#luks-passphrase")
            assert storage.query_one("#luks-passphrase-confirm")
            assert not system.query("#encryption-enabled")

    asyncio.run(exercise())


def test_summary_treats_device_identifiers_as_plain_text(monkeypatch):
    from arch_installer.models import DiskSelection

    monkeypatch.setattr(app_module, "inventory", lambda: _hardware())

    async def exercise():
        app = app_module.InstallerApp()
        async with app.run_test(size=(140, 50)):
            app.disk_choices = [DiskSelection("/dev/vda", "32212254720|virtio", "system")]
            app._refresh_summary()
            summary = app.query_one("#summary")
            assert "/dev/vda [32212254720|virtio]" in str(summary.render())

    asyncio.run(exercise())



def test_user_password_confirmation_is_required_and_must_match(monkeypatch):
    monkeypatch.setattr(app_module, "inventory", lambda: _hardware())

    async def exercise():
        app = app_module.InstallerApp()
        async with app.run_test(size=(140, 50)):
            assert app.query_one("#password")
            assert app.query_one("#password-confirm")
            app.query_one("#password").value = "first-password"
            app.query_one("#password-confirm").value = "different-password"
            saved = []
            app.save_plan = lambda: (saved.append(True) or object())
            app.run_worker = lambda *args, **kwargs: None
            event = SimpleNamespace(button=SimpleNamespace(id="install"))
            app.on_button_pressed(event)
            assert not app.install_running
            assert not saved

            app.query_one("#password-confirm").value = "first-password"
            app.on_button_pressed(event)
            assert app.install_running
            assert saved == [True]

    asyncio.run(exercise())


def test_developer_modern_visual_shell_and_step_header(monkeypatch):
    monkeypatch.setattr(app_module, "inventory", lambda: _hardware())

    async def exercise():
        app = app_module.InstallerApp()
        async with app.run_test(size=(140, 50)):
            assert "ARCH LINUX INSTALLER" in str(app.query_one("#brand").render())
            assert app.query_one("#nav-overview", ListItem).has_class("active")
            initial_header = str(app.query_one("#workspace-header").render())
            assert "HARDWARE OVERVIEW" in initial_header
            assert "Review detected system components" in initial_header
            assert "\\n" not in initial_header
            app.show_page("storage")
            header = str(app.query_one("#workspace-header").render())
            assert "03 / 06   DISK CONFIGURATION" in header
            assert "Assign disks and configure encryption" in header
            assert app.query_one("#nav-storage", ListItem).has_class("active")
            assert not app.query_one("#nav-overview", ListItem).has_class("active")

    asyncio.run(exercise())


def test_visual_polish_uses_compact_navigation_and_single_keyboard_help(monkeypatch):
    monkeypatch.setattr(app_module, "inventory", lambda: _hardware())

    async def exercise():
        app = app_module.InstallerApp()
        async with app.run_test(size=(140, 50)):
            items = list(app.query("#nav ListItem"))
            assert len(items) == 6
            assert items[1].id == "nav-profile"
            assert items[2].id == "nav-storage"
            assert app.query_one("#sidebar")
            assert app.query_one("#titlebar")
            assert not app.query("Footer")
            assert app.query_one("#workspace-key-help")
            assert app.query_one("#global-key-help")

    asyncio.run(exercise())


def test_storage_role_assignment_requires_explicit_role_action(monkeypatch):
    disk1 = {
        "path": "/dev/sda", "name": "sda", "model": "System SSD",
        "size": 256 * 1024**3, "serial": "SYS123", "wwn": None,
        "transport": "nvme", "stable_id": "SYS123", "partitions": [], "mountpoints": [],
    }
    disk2 = {
        "path": "/dev/sdb", "name": "sdb", "model": "Data SSD",
        "size": 512 * 1024**3, "serial": "DATA456", "wwn": None,
        "transport": "sata", "stable_id": "DATA456", "partitions": [], "mountpoints": [],
    }
    monkeypatch.setattr(app_module, "inventory", lambda: _hardware([disk1, disk2]))

    async def exercise():
        app = app_module.InstallerApp()
        async with app.run_test(size=(140, 50)):
            app.show_page("storage")
            event = SimpleNamespace(row_key=SimpleNamespace(value="/dev/sda"))
            app.on_data_table_row_selected(event)
            assert app.disk_choices == []
            app._assign_disk_role("system")
            assert len(app.disk_choices) == 1
            assert app.disk_choices[0].role == "system"
            app.active_disk_path = "/dev/sdb"
            app._assign_disk_role("home")
            assert [item.role for item in app.disk_choices] == ["system", "home"]
            app._assign_disk_role(None)
            assert [item.role for item in app.disk_choices] == ["system"]
            assert "SYSTEM" in str(app.query_one("#disks", DataTable).get_row_at(0)[0])

    asyncio.run(exercise())


def test_storage_screen_explains_disk_roles_and_shows_explicit_actions(monkeypatch):
    disk = {
        "path": "/dev/vda", "name": "vda", "model": "Virtual disk",
        "size": 30 * 1024**3, "serial": "VM123", "wwn": None,
        "transport": "virtio", "stable_id": "VM123", "partitions": [], "mountpoints": [],
    }
    monkeypatch.setattr(app_module, "inventory", lambda: _hardware([disk]))

    async def exercise():
        app = app_module.InstallerApp()
        async with app.run_test(size=(140, 50)):
            app.show_page("storage")
            for widget_id in ("disk-role-system", "disk-role-home", "disk-role-data", "disk-role-clear"):
                assert app.query_one(f"#{widget_id}")
            assert app.query_one("#disk-selection-status")
            assert app.query_one("#disk-role-system").label == "Use as System"

    asyncio.run(exercise())



def test_focus_is_shown_on_the_control_without_global_focus_banner(monkeypatch):
    monkeypatch.setattr(app_module, "inventory", lambda: _hardware())

    async def exercise():
        app = app_module.InstallerApp()
        async with app.run_test(size=(140, 50)):
            assert not app.query("#focus-status")
            css = app.CSS
            assert "Checkbox:focus {" in css
            assert "Checkbox.-on:focus {" in css
            assert "Checkbox > .checkbox--label" in css
            assert "Checkbox > .checkbox--button" in css
            assert "Checkbox.-on:focus > .checkbox--button" in css
            assert "Checkbox:focus > .checkbox--label" in css
            assert "Checkbox.-on:focus > .checkbox--label" in css
            assert "Select { border: none; }" in css
            assert "Select > SelectCurrent { border: round $line; background: #0f1923; color: $text; }" in css
            assert "Select:focus > SelectCurrent," in css
            assert "Select.-expanded > SelectCurrent { border: round $cyan; background: #14283a; color: #ffffff; text-style: bold; }" in css
            assert "SelectOverlay { color: $text; background: $surface-raised; }" in css
            profile_select = app.query_one("#profile", Select)
            assert profile_select.query_one("SelectCurrent")
            assert profile_select.query_one("SelectOverlay")
            assert "Input:focus" in css
            assert "ListView:focus" not in css
            assert "#disks:focus" in css
            assert "#disks > .datatable--cursor" in css

    asyncio.run(exercise())
