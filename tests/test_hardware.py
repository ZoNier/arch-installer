from arch_installer.hardware import suggest_profile


def test_vm_profile_has_priority():
    assert suggest_profile({"virtual_machine": True, "laptop": True, "cpu_vendor": "Intel"}) == "VM"


def test_nvidia_hybrid_profiles():
    assert suggest_profile({"cpu_vendor": "AMD", "gpus": ["NVIDIA Corporation"]}) == "AMD_CPU-NVIDIA_GPU"
    assert suggest_profile({"cpu_vendor": "Intel", "gpus": ["NVIDIA Corporation"]}) == "Intel_CPU-NVIDIA_GPU"


def test_laptop_profile():
    assert suggest_profile({"laptop": True, "cpu_vendor": "Intel", "gpus": []}) == "Laptop"


def test_unknown_hardware_falls_back_to_cli():
    assert suggest_profile({"cpu_vendor": "Unknown", "gpus": []}) == "Minimal/CLI"


def test_inventory_includes_laptop_and_vm_detection(monkeypatch):
    import arch_installer.hardware as hardware

    monkeypatch.setattr(hardware, "_read", lambda args: "")
    monkeypatch.setattr(hardware.os.path, "exists", lambda path: False)
    result = hardware.inventory()

    assert result["laptop"] is False
    assert result["virtual_machine"] is False
    assert result["kvm"] is False
