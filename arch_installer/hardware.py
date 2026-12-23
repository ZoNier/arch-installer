"""Read-only hardware discovery."""
from __future__ import annotations

import json
import os
import platform
import re
from pathlib import Path
from typing import Any

from .runner import CommandError, run


def _read(args: list[str]) -> str:
    try:
        return run(args).stdout
    except CommandError:
        return ""


def inventory() -> dict[str, Any]:
    try:
        disks_raw = json.loads(_read([
            "lsblk", "--json", "--bytes", "-o",
            "NAME,PATH,TYPE,SIZE,MODEL,SERIAL,WWN,TRAN,RM,FSTYPE,MOUNTPOINTS,PKNAME",
        ]) or '{"blockdevices":[]}')
    except json.JSONDecodeError:
        disks_raw = {"blockdevices": []}

    disks = []
    for item in disks_raw.get("blockdevices", []):
        if item.get("type") != "disk" or str(item.get("name", "")).startswith(("zram", "loop", "ram")):
            continue
        path = item.get("path") or f"/dev/{item['name']}"
        stable = item.get("wwn") or item.get("serial") or (
            f"{path}|{(item.get('model') or '').strip()}|{int(item.get('size') or 0)}|{item.get('tran') or ''}"
        )
        disks.append({
            "path": path,
            "name": item.get("name"),
            "model": (item.get("model") or "").strip(),
            "size": int(item.get("size") or 0),
            "serial": item.get("serial"),
            "wwn": item.get("wwn"),
            "transport": item.get("tran"),
            "removable": str(item.get("rm", "0")).strip().lower() in {"1", "true", "yes"} or item.get("tran") == "usb",
            "stable_id": stable,
            "partitions": item.get("children") or [],
            "mountpoints": item.get("mountpoints") or [],
        })

    cpuinfo = _read(["lscpu"])
    cpu_vendor_text = _read(["grep", "-m1", "vendor_id", "/proc/cpuinfo"])
    vendor = (
        "AMD" if "AuthenticAMD" in cpu_vendor_text else
        "Intel" if "GenuineIntel" in cpu_vendor_text else "Unknown"
    )
    pci_text = _read(["lspci", "-nn"])
    gpus = [
        line.strip() for line in pci_text.splitlines()
        if re.search(r"VGA|3D|Display", line, re.I)
    ]
    network_controllers = [
        line.strip() for line in pci_text.splitlines()
        if re.search(r"Ethernet controller|Network controller", line, re.I)
    ]
    mem = _read(["awk", "/MemTotal/ {print $2}", "/proc/meminfo"]).strip()
    chassis = _read(["cat", "/sys/class/dmi/id/chassis_type"]).strip()
    has_battery = any(Path("/sys/class/power_supply").glob("BAT*"))
    laptop = chassis in {"8", "9", "10", "14", "30", "31", "32"} or has_battery
    dmi_identity = " ".join([
        _read(["cat", "/sys/class/dmi/id/sys_vendor"]),
        _read(["cat", "/sys/class/dmi/id/product_name"]),
    ]).lower()
    virtualization = _read(["systemd-detect-virt", "--vm"]).strip().lower()
    virtual = virtualization not in {"", "none", "chroot"}

    return {
        "architecture": platform.machine(),
        "cpu_vendor": vendor,
        "cpu": next((line.split(":", 1)[1].strip() for line in cpuinfo.splitlines()
                     if line.startswith("Model name:")), platform.processor()),
        "memory_kib": int(mem or 0),
        "gpus": gpus,
        "network_controllers": network_controllers,
        "disks": disks,
        "uefi": os.path.isdir("/sys/firmware/efi"),
        "virtual_machine": virtual,
        "laptop": laptop,
        "network": _read(["ip", "-brief", "link"]).splitlines(),
        "kvm": os.path.exists("/dev/kvm"),
    }


def suggest_profile(hw: dict[str, Any]) -> str:
    gpu = " ".join(hw.get("gpus", [])).lower()
    nvidia = "nvidia" in gpu
    vendor = hw.get("cpu_vendor")
    if hw.get("laptop"):
        return "Laptop"
    if hw.get("virtual_machine"):
        return "VM"
    if nvidia and vendor == "AMD":
        return "AMD_CPU-NVIDIA_GPU"
    if nvidia and vendor == "Intel":
        return "Intel_CPU-NVIDIA_GPU"
    if vendor == "AMD":
        return "AMD Desktop"
    if vendor == "Intel":
        return "Intel Desktop"
    return "Minimal/CLI"
