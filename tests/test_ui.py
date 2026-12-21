import asyncio

from textual.widgets import Button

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
        async with app.run_test(size=(140, 50)):
            assert str(app.query_one("#install", Button).label) == "Erase selected disks and install"
            assert app.query_one("#password")
            assert app.query_one("#aur-helper")

    asyncio.run(exercise())
