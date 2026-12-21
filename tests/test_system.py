from arch_installer.system import _gpu_packages, _microcode


def test_microcode_is_selected_from_cpu_vendor():
    assert _microcode({"cpu_vendor": "AMD"}) == ["amd-ucode"]
    assert _microcode({"cpu_vendor": "Intel"}) == ["intel-ucode"]
    assert _microcode({"cpu_vendor": "Unknown"}) == []


def test_gpu_drivers_are_detected_independently_of_cpu():
    assert _gpu_packages({"cpu_vendor": "Intel", "gpus": ["AMD Radeon Graphics"]}) == [
        "mesa", "vulkan-radeon"
    ]
    assert _gpu_packages({"cpu_vendor": "AMD", "gpus": ["NVIDIA Corporation GA102 [GeForce RTX 3080]"]}) == [
        "nvidia-open", "nvidia-utils"
    ]
    assert _gpu_packages({"cpu_vendor": "Intel", "gpus": ["Intel UHD Graphics"]}) == [
        "mesa", "vulkan-intel"
    ]


def test_nvidia_driver_tracks_selected_kernel():
    from arch_installer.system import _gpu_packages

    hw = {"gpus": ["NVIDIA Corporation AD104 [GeForce RTX 4070]"]}
    assert _gpu_packages(hw, "linux-lts") == ["nvidia-open-lts", "nvidia-utils"]
    assert _gpu_packages(hw, "linux-zen") == ["nvidia-open-dkms", "nvidia-utils"]


def test_legacy_nvidia_is_not_given_an_incompatible_open_driver():
    from arch_installer.system import _gpu_packages, _gpu_warnings

    hw = {"gpus": ["NVIDIA Corporation GP104 [GeForce GTX 1080]"]}
    assert _gpu_packages(hw) == ["mesa"]
    assert _gpu_warnings(hw)



def test_legacy_nvidia_steam_uses_aur_lib32_package():
    from arch_installer.system import _steam_32bit_packages

    hw = {"gpus": ["NVIDIA Corporation GP104 [GeForce GTX 1080]"]}
    assert _steam_32bit_packages(hw, legacy_nvidia=True) == []


def test_hybrid_nvidia_gets_prime_offload_utility():
    from arch_installer.system import _gpu_packages

    hw = {
        "gpus": [
            "Intel Corporation UHD Graphics",
            "NVIDIA Corporation AD104 [GeForce RTX 4070]",
        ]
    }
    assert "nvidia-prime" in _gpu_packages(hw, "linux")



def test_explicit_legacy_driver_does_not_mix_open_nvidia_packages():
    from arch_installer.system import _gpu_packages

    hw = {
        "gpus": [
            "Intel Corporation UHD Graphics",
            "NVIDIA Corporation AD104 [GeForce RTX 4070]",
        ]
    }
    packages = _gpu_packages(hw, "linux", legacy_nvidia=True)
    assert "vulkan-intel" in packages
    assert "nvidia-open" not in packages
    assert "nvidia-utils" not in packages
    assert "nvidia-prime" not in packages
