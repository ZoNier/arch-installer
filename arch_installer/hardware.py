"""Read-only hardware discovery."""
from __future__ import annotations
import json
import platform
import re
import subprocess
from typing import Any


def _run(args: list[str]) -> str:
    try:
        return subprocess.run(args, check=True, text=True, capture_output=True).stdout
    except (OSError, subprocess.CalledProcessError):
        return ""


def inventory() -> dict[str, Any]:
    try:
        disks_raw = json.loads(_run([
            "lsblk", "--json", "--bytes", "-o",
            "NAME,PATH,TYPE,SIZE,MODEL,SERIAL,WWN,TRAN,FSTYPE,MOUNTPOINTS,PKNAME"
        ]) or '{"blockdevices":[]}')
    except json.JSONDecodeError:
        disks_raw = {"blockdevices": []}

    disks = []
    for item in disks_raw.get("blockdevices", []):
        if item.get("type") != "disk":
            continue
        path = item.get("path") or f"/dev/{item['name']}"
        stable = item.get("wwn") or item.get("serial") or path
        disks.append({
            "path": path, "name": item.get("name"), "model": (item.get("model") or "").strip(),
            "size": int(item.get("size") or 0), "serial": item.get("serial"),
            "wwn": item.get("wwn"), "transport": item.get("tran"),
            "stable_id": stable, "partitions": item.get("children") or [],
            "mountpoints": item.get("mountpoints") or [],
        })

    cpu = _run(["bash", "-c", ""]).strip()  # deliberately no shell-based probing
    cpuinfo = _run(["lscpu"])
    vendor = "AMD" if "AuthenticAMD" in _run(["grep", "-m1", "vendor_id", "/proc/cpuinfo"]) else (
        "Intel" if "GenuineIntel" in _run(["grep", "-m1", "vendor_id", "/proc/cpuinfo"]) else "Unknown"
    )
    gpu_text = _run(["lspci", "-nn"])
    gpus = [line.strip() for line in gpu_text.splitlines() if re.search(r"VGA|3D|Display", line, re.I)]
    mem = _run(["awk", "/MemTotal/ {print $2}", "/proc/meminfo"]).strip()
    uefi = __import__("os").path.isdir("/sys/firmware/efi")
    chassis = _run(["hostnamectl", " chassis"]).strip().lower()
    virtual = any(x in cpuinfo.lower() for x in ("hypervisor", "kvm", "vmware", "virtualbox"))
    laptop = chassis in {"laptop", "convertible", "tablet"} or __import__("os").path.exists("/sys/class/power_supply/BAT0")
    return {
        "architecture": platform.machine(), "cpu_vendor": vendor, "cpu": cpuinfo.splitlines()[0] if cpuinfo else platform.processor(),
        "memory_kib": int(mem or 0), "gpus": gpus, "disks": disks, "uefi": uefi,
        "virtual_machine": virtual, "laptop": laptop,
        "network": _run(["ip", "-brief", "link"]).splitlines(),
        "kvm": __import__("os").path.exists("/dev/kvm"),
    }


def suggest_profile(hw: dict[str, Any]) -> str:
    gpu = " ".join(hw.get("gpus", [])).lower()
    nvidia = "nvidia" in gpu
    vendor = hw.get("cpu_vendor")
    if hw.get("virtual_machine"):
        return "VM"
    if hw.get("laptop"):
        return "Laptop"
    if nvidia and vendor == "AMD":
        return "AMD_CPU-NVIDIA_GPU"
    if nvidia and vendor == "Intel":
        return "Intel_CPU-NVIDIA_GPU"
    if vendor == "AMD":
        return "AMD Desktop"
    if vendor == "Intel":
        return "Intel Desktop"
    return "Minimal/CLI"
