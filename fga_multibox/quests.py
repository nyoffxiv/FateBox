"""Banco de dados de quests e o caminho de toques até cada uma.

Fonte dos nomes: wiki do Fate/Grand Order (fategrandorder.fandom.com) e a tela do jogo NA.
As posições dos botões são frações da tela (0 a 1), estimadas a partir de prints do jogo em 960x540;
o programa permite ajustar cada uma (Ajustar pontos) e guarda o ajuste na configuração.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

# id do ponto -> (descrição para a pessoa, x, y, em que tela ele fica)
POINTS: Dict[str, Tuple[str, float, float, str]] = {
    "main_record_1": ("Botão “Main Record 1”", 0.70, 0.30, "Tela inicial (Chaldea)"),
    "list_swipe_from": ("Início da rolagem da lista", 0.72, 0.80, "Lista da Main Record 1"),
    "list_swipe_to": ("Fim da rolagem da lista", 0.72, 0.20, "Lista da Main Record 1"),
    "fuyuki": ("Botão “Fuyuki”", 0.72, 0.41, "Lista da Main Record 1 (rolada até o fim)"),
    "node_x-a": ("Ponto X-A no mapa", 0.34, 0.30, "Mapa de Fuyuki"),
    "node_x-b": ("Ponto X-B no mapa", 0.39, 0.66, "Mapa de Fuyuki"),
    "node_x-c": ("Ponto X-C no mapa", 0.585, 0.46, "Mapa de Fuyuki"),
    "node_x-d": ("Ponto X-D no mapa", 0.62, 0.24, "Mapa de Fuyuki"),
    "node_x-e": ("Ponto X-E no mapa", 0.81, 0.625, "Mapa de Fuyuki"),
    "node_x-f": ("Ponto X-F no mapa", 0.26, 0.54, "Mapa de Fuyuki"),
    "node_x-g": ("Ponto X-G no mapa", 0.18, 0.73, "Mapa de Fuyuki (perto do retrato, confira)"),
    "node_no0": ("Mobile Coordinate No.0 no mapa", 0.18, 0.40, "Mapa de Fuyuki"),
    "quest_card": ("Cartão da quest (Free Quest)", 0.70, 0.27, "Mapa de Fuyuki, depois de tocar no ponto"),
}

# Dados das quests. "sub" é o nome da missão; só aparece onde foi confirmado.
QUESTS: List[Dict[str, Any]] = [
    {
        "id": "main1", "name": "Main Record 1",
        "worlds": [
            {
                "id": "fuyuki", "name": "Fuyuki (Singularity F)",
                "quests": [
                    {"id": "x-a", "name": "Unknown Coordinates X-A", "sub": "The Residential Ruin", "ap": 3},
                    {"id": "x-b", "name": "Unknown Coordinates X-B", "sub": "Ground Zero"},
                    {"id": "x-c", "name": "Unknown Coordinates X-C"},
                    {"id": "x-d", "name": "Unknown Coordinates X-D"},
                    {"id": "x-e", "name": "Unknown Coordinates X-E"},
                    {"id": "x-f", "name": "Unknown Coordinates X-F"},
                    {"id": "x-g", "name": "Unknown Coordinates X-G"},
                    {"id": "no0", "name": "Mobile Coordinate No.0"},
                ],
            }
        ],
    }
]


def find(section: str, world: str, quest: str) -> Tuple[Dict[str, Any], Dict[str, Any], Dict[str, Any]]:
    for s in QUESTS:
        if s["id"] != section:
            continue
        for w in s["worlds"]:
            if w["id"] != world:
                continue
            for q in w["quests"]:
                if q["id"] == quest:
                    return s, w, q
    raise KeyError(f"{section}/{world}/{quest}")


def quest_label(q: Dict[str, Any]) -> str:
    return q["name"] + (f" ({q['sub']})" if q.get("sub") else "")


def point(pid: str, overrides: Optional[Dict[str, Any]]) -> Tuple[float, float]:
    ov = (overrides or {}).get(pid)
    if isinstance(ov, (list, tuple)) and len(ov) == 2:
        try:
            x, y = float(ov[0]), float(ov[1])
            if 0 <= x <= 1 and 0 <= y <= 1:
                return x, y
        except (TypeError, ValueError):
            pass
    _, x, y, _ = POINTS[pid]
    return x, y


def build_steps(section: str, world: str, quest: str, overrides: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Lista de passos: {"kind": tap|swipe, "label", "wait", "points": [...ids]}."""
    _, _, q = find(section, world, quest)
    node = f"node_{q['id']}"
    if node not in POINTS:
        raise KeyError(node)
    steps: List[Dict[str, Any]] = [
        {"kind": "tap", "label": "Abrir a Main Record 1", "point": "main_record_1", "wait": 3.0},
    ]
    for n in range(3):  # rola a lista até o fim (se já estiver no fim, não faz mal)
        steps.append({"kind": "swipe", "label": "Rolar a lista", "from": "list_swipe_from", "to": "list_swipe_to", "wait": 0.8})
    steps += [
        {"kind": "tap", "label": "Abrir Fuyuki", "point": "fuyuki", "wait": 4.0},
        {"kind": "tap", "label": f"Escolher {q['name']}", "point": node, "wait": 1.8},
        {"kind": "tap", "label": "Entrar na quest", "point": "quest_card", "wait": 3.0},
    ]
    return steps
