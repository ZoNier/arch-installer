from arch_installer.system import _gpu_packages, _microcode


def test_microcode_is_selected_from_cpu_vendor():
    assert _microcode({"cpu_vendor": "AMD"}) == ["amd-ucode"]
    assert _microcode({"cpu_vendor": "Intel"}) == ["intel-ucode"]
    assert _microcode({"cpu_vendor": "Unknown"}) == []


def test_gpu_drivers_are_detected_independently_of_cpu():
    assert _gpu_packages({"cpu_vendor": "Intel", "gpus": ["AMD Radeon Graphics"]}) == [
        "mesa", "vulkan-radeon"
    ]
    assert _gpu_packages({"cpu_vendor": "AMD", "gpus": ["NVIDIA Corporation"]}) == [
        "nvidia", "nvidia-utils"
    ]
    assert _gpu_packages({"cpu_vendor": "Intel", "gpus": ["Intel UHD Graphics"]}) == [
        "mesa", "vulkan-intel"
    ]
