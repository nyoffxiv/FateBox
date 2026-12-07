"""Leva uma instância até uma quest, com toques na tela (a partir da tela inicial do Fate)."""
from __future__ import annotations

import time
from typing import Any, Callable, Dict, List, Optional

from .quests import build_steps, find, point, quest_label


class NavError(Exception):
    """Falha esperada: a mensagem já é para a pessoa."""


def go_to_quest(
    ld: Any,
    index: int,
    cfg: Any,
    section: str,
    world: str,
    quest: str,
    log: Callable[[str], None],
    sleep: Callable[[float], None] = time.sleep,
    press_fga: bool = True,
) -> None:
    try:
        _, _, q = find(section, world, quest)
        steps = build_steps(section, world, quest, getattr(cfg, "nav_points", None))
    except KeyError:
        raise NavError("Essa quest ainda não está na lista do programa.") from None

    package = cfg.resolved_package()
    if not ld.fate_foreground(index, package):
        raise NavError("O Fate não está aberto na frente nessa janela. Abra o jogo e deixe na tela inicial.")

    label = f"Instância {index}"
    log(f"{label}: indo até {quest_label(q)}.")
    overrides: Optional[Dict[str, Any]] = getattr(cfg, "nav_points", None)
    for n, step in enumerate(steps, 1):
        before = ld.screen_hash(index)
        for attempt in (1, 2):
            if step["kind"] == "swipe":
                x1, y1 = point(step["from"], overrides)
                x2, y2 = point(step["to"], overrides)
                ld.swipe_fraction(index, x1, y1, x2, y2, 400)
            else:
                x, y = point(step["point"], overrides)
                ld.tap_fraction(index, x, y)
            sleep(step["wait"])
            if step["kind"] == "swipe" or before is None:
                break
            after = ld.screen_hash(index)
            if after is None or after != before:
                break
            if attempt == 2:
                raise NavError(f"{label}: a tela não mudou depois de “{step['label']}”. "
                               "Confira se o jogo estava na tela inicial e use Ajustar pontos.")
            log(f"{label}: a tela não mudou depois de “{step['label']}”, tentando de novo.")
        log(f"{label}: {n}/{len(steps)} {step['label']}.")

    log(f"{label}: chegou na quest ({quest_label(q)}).")
    if press_fga:
        tap = getattr(cfg, "tap_fga_play", None)
        if tap:
            sleep(2.0)
            ld.tap_fraction(index, tap[0], tap[1])
            log(f"{label}: botão do FGA apertado.")
        else:
            log(f"{label}: marque o botão do FGA para ele ligar sozinho depois de chegar na quest.")
