"""Leitura do uso de memória do computador (só biblioteca padrão)."""
from __future__ import annotations

import ctypes
import sys
from dataclasses import dataclass
from typing import Optional


@dataclass
class MemInfo:
    percent: int      # quanto da RAM está em uso (0 a 100)
    total_mb: int
    avail_mb: int

    @property
    def used_mb(self) -> int:
        return self.total_mb - self.avail_mb


class _MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", ctypes.c_ulong),
        ("dwMemoryLoad", ctypes.c_ulong),
        ("ullTotalPhys", ctypes.c_ulonglong),
        ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong),
        ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong),
        ("ullAvailVirtual", ctypes.c_ulonglong),
        ("sullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def _windows() -> Optional[MemInfo]:
    stat = _MEMORYSTATUSEX()
    stat.dwLength = ctypes.sizeof(stat)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stat)):  # type: ignore[attr-defined]
        return None
    mb = 1024 * 1024
    return MemInfo(percent=int(stat.dwMemoryLoad), total_mb=int(stat.ullTotalPhys // mb),
                   avail_mb=int(stat.ullAvailPhys // mb))


def _proc_meminfo() -> Optional[MemInfo]:
    """Alternativa para Linux (só para testar fora do Windows)."""
    values = {}
    with open("/proc/meminfo", encoding="utf-8") as fh:
        for line in fh:
            key, _, rest = line.partition(":")
            parts = rest.split()
            if parts:
                values[key] = int(parts[0])  # em kB
    total = values["MemTotal"] // 1024
    avail = values.get("MemAvailable", values.get("MemFree", 0)) // 1024
    if total <= 0:
        return None
    return MemInfo(percent=round(100 * (total - avail) / total), total_mb=total, avail_mb=avail)


def memory_status() -> Optional[MemInfo]:
    """Devolve o uso de memória, ou None se não conseguir ler."""
    try:
        return _windows() if sys.platform == "win32" else _proc_meminfo()
    except Exception:
        return None


def classify(percent: int, warn: int, limit: int) -> str:
    """'ok', 'warn' (passou do aviso) ou 'bad' (passou do limite)."""
    if percent >= limit:
        return "bad"
    if percent >= warn:
        return "warn"
    return "ok"
