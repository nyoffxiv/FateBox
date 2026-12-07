"""Emulador de mentira, só para ver e testar a interface: python -m fga_multibox --demo"""
from __future__ import annotations

import itertools
import struct
import time
import zlib
from typing import Dict, List

from .ldplayer import Instance


def _png(width: int, height: int, pixel) -> bytes:
    rows = bytearray()
    for y in range(height):
        rows.append(0)
        for x in range(width):
            rows.extend(pixel(x, y))

    def chunk(tag: bytes, data: bytes) -> bytes:
        body = tag + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(bytes(rows), 6)) + chunk(b"IEND", b"")


def fake_game_screen(width: int = 640, height: int = 360) -> bytes:
    """Uma 'tela de jogo' desenhada à mão, com um botão redondo de play no canto, para testar a calibração."""
    cx, cy, radius = int(width * 0.92), int(height * 0.78), int(height * 0.075)

    def pixel(x: int, y: int):
        t = y / height
        r, g, b = int(40 + 60 * t), int(60 + 40 * t), int(120 - 50 * t)  # céu para chão
        if y > height * 0.62:
            r, g, b = int(70 + 30 * (y / height)), int(110 - 30 * (y / height)), 70
        if 14 < y < 34 and 20 < x < width - 20:
            r, g, b = 24, 24, 34                                           # barra de cima
        if height * 0.82 < y < height * 0.97 and 24 < x < width * 0.6:
            r, g, b = 30, 30, 44                                           # faixa de cartas
        d2 = (x - cx) ** 2 + (y - cy) ** 2
        if d2 < radius * radius:
            r, g, b = 255, 255, 255 if d2 < (radius - 3) ** 2 else 200
            if d2 < (radius - 3) ** 2:
                r, g, b = 70, 130, 255
                if abs(y - cy) < (radius * 0.55) * (1 - (x - (cx - radius * 0.3)) / (radius * 0.9)) and cx - radius * 0.3 < x < cx + radius * 0.6:
                    r, g, b = 255, 255, 255                                # triângulo de play
        return bytes((max(0, min(255, r)), max(0, min(255, g)), max(0, min(255, b))))

    return _png(width, height, pixel)


class DemoLD:
    """Cinco instâncias falsas que abrem, travam e se recuperam de verdade (só na memória)."""

    def __init__(self, count: int = 5):
        self.names: Dict[int, str] = {i: f"FGA-{i + 1}" for i in range(count)}
        self.s = {i: self._fresh() for i in self.names}
        self.taps: List[tuple] = []
        self._ticker = itertools.count()
        self._screen = None

    @staticmethod
    def _fresh() -> dict:
        return {"running": False, "since": 0.0, "fate_at": None, "frozen": False}

    @staticmethod
    def _now() -> float:
        return time.monotonic()

    def check(self) -> None:
        return None

    # console
    def list_instances(self) -> List[Instance]:
        return [Instance(i, self.names[i], self.s[i]["running"]) for i in sorted(self.names)]

    def is_running(self, i: int) -> bool:
        return self.s.get(i, {}).get("running", False)

    def launch(self, i: int) -> None:
        self.s[i] = {"running": True, "since": self._now(), "fate_at": self._now() + 2.0, "frozen": False}

    def quit(self, i: int) -> None:
        self.s[i] = self._fresh()

    def copy(self, new_name: str, from_index: int) -> None:
        new = max(self.names) + 1
        self.names[new] = new_name
        self.s[new] = self._fresh()

    def modify(self, *args) -> None:
        return None

    def global_setting(self, *args) -> None:
        return None

    def sort_windows(self) -> None:
        return None

    # adb
    def _up(self, i: int, after: float) -> bool:
        st = self.s.get(i)
        return bool(st and st["running"] and self._now() - st["since"] >= after)

    def adb_alive(self, i: int) -> bool:
        return self._up(i, 1.0)

    def boot_completed(self, i: int) -> bool:
        return self._up(i, 1.5)

    def fate_running(self, i: int, package: str) -> bool:
        st = self.s.get(i)
        return bool(st and st["running"] and st["fate_at"] is not None and self._now() >= st["fate_at"])

    def fate_foreground(self, i: int, package: str) -> bool:
        return self.fate_running(i, package)

    def screen_hash(self, i: int):
        st = self.s.get(i)
        if not st or not st["running"]:
            return None
        return "congelada" if st["frozen"] else f"t{next(self._ticker)}"

    def force_stop(self, i: int, package: str) -> None:
        if i in self.s:
            self.s[i]["fate_at"] = None
            self.s[i]["frozen"] = False

    def start_app(self, i: int, package: str) -> None:
        if i in self.s and self.s[i]["running"]:
            self.s[i]["fate_at"] = self._now() + 1.0

    def tap_fraction(self, i: int, fx: float, fy: float) -> None:
        self.taps.append((i, fx, fy))

    def swipe_fraction(self, i: int, *args) -> None:
        self.taps.append((i, 'swipe', args))

    def screenshot_png(self, i: int):
        if not self.is_running(i):
            return None
        if self._screen is None:
            self._screen = fake_game_screen()
        return self._screen

    def diagnose(self, index: int, package: str) -> List[str]:
        if not self.is_running(index):
            return ["OK  Console e adb.exe encontrados (modo demonstração)",
                    f"ERRO  Instância {index} fechada (abra antes de testar)"]
        return ["OK  Console e adb.exe encontrados (modo demonstração)",
                f"OK   Instância {index} aberta",
                "OK   ADB responde: sim",
                "OK   Android terminou de iniciar: sim",
                f"INFO  Fate ({package}) rodando: {'sim' if self.fate_running(index, package) else 'não'}",
                "OK  Captura de tela funcionando (640x360)"]

    # só no modo demonstração: para ver o vigia agindo
    def freeze(self, i: int) -> None:
        if i in self.s and self.s[i]["running"]:
            self.s[i]["frozen"] = True
