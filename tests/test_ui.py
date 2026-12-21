import asyncio

from textual.widgets import Button, Checkbox, Select

from arch_installer import app as app_module


def test_installer_tui_mounts_and_exposes_install_action(monkeypatch):
    monkeypatch.setattr(app_module, "inventory", lambda: {
        "architecture": "x86_64",
        "cpu_vendor": "Intel",
        "cpu": "Intel Test CPU",
        "memory_kib": 8 * 1024 * 1024,
        "gpus": ["Intel UHD Graphics"],
        "disks": [],
        "uefi": True,
        "virtual_machine": False,
        "laptop": False,
        "network": [],
        "kvm": False,
    })

    async def exercise():
        app = app_module.InstallerApp()
        async with app.run_test(size=(140, 50)) as pilot:
            assert str(app.query_one("#install", Button).label) == "Erase selected disks and install"
            assert app.query_one("#password")
            assert app.query_one("#aur-helper")
            vm_enabled = app.query_one("#vm-enabled", Checkbox)
            vm_frontend = app.query_one("#vm-frontend", Select)
            assert vm_frontend.value == "vm-boxes"
            assert vm_frontend.disabled
            vm_enabled.value = True
            await pilot.pause()
            assert not vm_frontend.disabled
            assert "vm-boxes" in app._selected_component_ids()
            assert "vm-manager" not in app._selected_component_ids()

            await pilot.click("#next")
            await pilot.pause()
            assert app.step_index == 1
            await pilot.click("#next")
            await pilot.pause()
            assert app.step_index == 2
            await pilot.click("#next")
            await pilot.pause()
            assert app.step_index == 2  # No system disk: the wizard must stop here.
            await pilot.click("#back")
            await pilot.pause()
            assert app.step_index == 1

    asyncio.run(exercise())
