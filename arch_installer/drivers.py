"""Hardware firmware, GPU driver and multilib package selection."""
from __future__ import annotations

import re


def _firmware_packages(hw: dict) -> list[str]:
    """Select firmware for detected CPU, GPUs and PCI network controllers."""
    packages = {"linux-firmware-other", "linux-firmware-whence"}
    cpu_vendor = hw.get("cpu_vendor")
    if cpu_vendor == "AMD":
        packages.add("linux-firmware-amd")

    gpu_text = " ".join(hw.get("gpus", [])).lower()
    if "nvidia" in gpu_text:
        packages.add("linux-firmware-nvidia")
    if "advanced micro devices" in gpu_text or re.search(r"\b(?:amd|ati)\b", gpu_text):
        packages.update({"linux-firmware-amdgpu", "linux-firmware-radeon"})
    if "intel" in gpu_text:
        packages.add("linux-firmware-intel")

    network_text = " ".join(hw.get("network_controllers", [])).lower()
    network_firmware = {
        "intel": ("intel",),
        "atheros": ("atheros", "qualcomm atheros"),
        "broadcom": ("broadcom", "cypress"),
        "mediatek": ("mediatek", "ralink"),
        "realtek": ("realtek",),
    }
    for package, markers in network_firmware.items():
        if any(marker in network_text for marker in markers):
            packages.add(f"linux-firmware-{package}")
    return sorted(packages)


def _microcode(hw: dict) -> list[str]:
    vendor = hw.get("cpu_vendor")
    if vendor == "AMD":
        return ["amd-ucode"]
    if vendor == "Intel":
        return ["intel-ucode"]
    return []


def _nvidia_supported_model(gpu_text: str) -> bool:
    # Arch's current open kernel-module driver supports Turing and newer.
    return bool(re.search(
        r"\bRTX\b|\bGTX\s*16\d{2}\b|\b(?:TU|GA|AD|GH|GB)\d{3}\b|\bNV(?:160|170|180|190)\b",
        gpu_text,
        re.IGNORECASE,
    ))


def _gpu_packages(hw: dict, kernel: str = "linux", *, legacy_nvidia: bool = False) -> list[str]:
    gpu = " ".join(hw.get("gpus", []))
    lower = gpu.lower()
    packages: list[str] = []
    if "nvidia" in lower:
        if legacy_nvidia:
            # The explicitly selected 580xx AUR component supplies NVIDIA userspace and modules.
            packages.append("mesa")
        elif _nvidia_supported_model(gpu):
            driver = {
                "linux": "nvidia-open",
                "linux-lts": "nvidia-open-lts",
                "linux-zen": "nvidia-open-dkms",
            }.get(kernel, "nvidia-open-dkms")
            packages.extend([driver, "nvidia-utils"])
            if "intel" in lower or "advanced micro devices" in lower or re.search(r"\b(?:amd|ati)\b", lower):
                packages.append("nvidia-prime")
        else:
            # Nouveau is the safe in-tree fallback for older NVIDIA generations.
            packages.append("mesa")
    if "advanced micro devices" in lower or re.search(r"\b(?:amd|ati)\b", lower):
        packages.extend(["mesa", "vulkan-radeon"])
    if "intel" in lower:
        packages.extend(["mesa", "vulkan-intel"])
    if "virtio" in lower:
        packages.extend(["mesa", "vulkan-virtio"])
    return list(dict.fromkeys(packages))


def _gpu_warnings(hw: dict, plan: InstallPlan | None = None) -> list[str]:
    gpu = " ".join(hw.get("gpus", []))
    if plan and "nvidia-legacy-driver" in plan.components:
        return []
    if "nvidia" in gpu.lower() and not _nvidia_supported_model(gpu):
        return [
            "Legacy/unknown NVIDIA GPU: using the in-kernel Nouveau driver with Mesa. "
            "For Volta/Pascal/Maxwell cards, or supported Turing/Ampere/Ada systems with issues on nvidia-open, select the optional NVIDIA Legacy Proprietary Driver (580xx) component. Nouveau performance may be limited."
        ]
    return []


def _steam_32bit_packages(hw: dict, *, legacy_nvidia: bool = False) -> list[str]:
    gpu = " ".join(hw.get("gpus", [])).lower()
    packages = []
    if "nvidia" in gpu and legacy_nvidia:
        pass  # The matching lib32 legacy package is selected from the AUR catalog.
    elif "nvidia" in gpu and _nvidia_supported_model(" ".join(hw.get("gpus", []))):
        packages.append("lib32-nvidia-utils")
    elif "nvidia" in gpu:
        packages.append("lib32-mesa")
    if "advanced micro devices" in gpu or re.search(r"\b(?:amd|ati)\b", gpu):
        packages.extend(["lib32-mesa", "lib32-vulkan-radeon"])
    if "intel" in gpu:
        packages.extend(["lib32-mesa", "lib32-vulkan-intel"])
    if not packages and not legacy_nvidia:
        packages.append("lib32-mesa")
    return list(dict.fromkeys(packages))
