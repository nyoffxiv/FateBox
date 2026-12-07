"""Configuração do programa, salva em config.json na pasta do projeto."""
from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path
from typing import Dict, List, Optional

if getattr(sys, "frozen", False):
    APP_DIR = Path(sys.executable).resolve().parent  # no .exe, os arquivos ficam ao lado dele
else:
    APP_DIR = Path(__file__).resolve().parent.parent
CONFIG_PATH = APP_DIR / "config.json"
LOG_PATH = APP_DIR / "fga-multibox.log"

# Pacotes (nome do app no Android) dos servidores mais comuns do Fate/Grand Order.
# Se o seu for diferente, escreva o pacote certo no campo "Pacote" das configurações.
PACKAGES = {
    "JP": "com.aniplex.fategrandorder",
    "NA": "com.aniplex.fategrandorder.en",
    "KR": "com.netmarble.fgok",
    "CN": "com.bilibili.fatego",
}


def parse_instances(spec: str) -> List[int]:
    """Converte '0-5, 7' em [0, 1, 2, 3, 4, 5, 7]."""
    result: List[int] = []
    for part in spec.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            if "-" in part:
                a, b = part.split("-", 1)
                lo, hi = int(a), int(b)
                if hi < lo:
                    raise ValueError
                result.extend(range(lo, hi + 1))
            else:
                result.append(int(part))
        except ValueError:
            raise ValueError(
                f"Não entendi '{part}'. Use números separados por vírgula ou faixas, como 0-5 ou 1,2,4."
            ) from None
    seen = set()
    ordered: List[int] = []
    for n in result:
        if n < 0:
            raise ValueError("Os números das instâncias não podem ser negativos.")
        if n not in seen:
            seen.add(n)
            ordered.append(n)
    if not ordered:
        raise ValueError("Informe pelo menos uma instância (por exemplo 0-5).")
    return ordered


@dataclass
class Config:
    # Geral
    ldplayer_dir: str = ""
    instances: str = "0-4"
    server: str = "JP"
    package: str = ""

    # Instâncias (usado ao aplicar a configuração leve)
    resolution_w: int = 960
    resolution_h: int = 540
    dpi: int = 160
    cpu: int = 2
    memory_mb: int = 2048
    fps: int = 30
    mute_audio: bool = True

    # Abertura
    launch_delay_s: int = 20
    boot_timeout_s: int = 240
    adb_base_port: int = 5554
    adb_port_step: int = 2

    # Memória do PC (em % de uso): aviso e limite para parar de abrir instâncias
    mem_warn_percent: int = 85
    mem_limit_percent: int = 90

    # Vigia
    check_interval_s: int = 60
    freeze_minutes: int = 5
    fate_load_wait_s: int = 90
    confirm_checks: int = 2
    escalate_after: int = 2
    give_up_after: int = 2
    window_minutes: int = 60
    press_fga_after_restart: bool = True
    act_on_idle_instances: bool = False
    only_warn: bool = False

    # Pontos de toque, como fração da tela: [x, y] entre 0 e 1
    tap_fga_play: Optional[List[float]] = None
    tap_resume: Optional[List[float]] = None

    # Avisos
    telegram_token: str = ""
    telegram_chat_id: str = ""
    discord_webhook: str = ""
    notify_windows: bool = True

    # Caminho até a quest (quests.py): escolha atual e pontos ajustados à mão
    nav_section: str = "main1"
    nav_world: str = "fuyuki"
    nav_quest: str = "x-a"
    nav_points: Dict[str, List[float]] = field(default_factory=dict)

    auto_check_updates: bool = True

    theme: str = "dark"

    def resolved_package(self) -> str:
        return self.package.strip() or PACKAGES.get(self.server, PACKAGES["JP"])

    def instance_list(self) -> List[int]:
        return parse_instances(self.instances)

    @classmethod
    def load(cls, path: Path = CONFIG_PATH) -> "Config":
        cfg = cls()
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cfg
        if not isinstance(data, dict):
            return cfg
        valid = {f.name for f in fields(cls)}
        for key, value in data.items():
            if key in valid:
                setattr(cfg, key, value)
        return cfg

    def save(self, path: Path = CONFIG_PATH) -> None:
        Path(path).write_text(
            json.dumps(asdict(self), indent=2, ensure_ascii=False), encoding="utf-8"
        )
