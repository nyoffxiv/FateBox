"""Abre as instâncias uma a uma, com intervalo, e para se a memória do PC estiver alta demais."""
from __future__ import annotations

from typing import Any, Callable, List, Optional, Tuple


def open_instances(
    backend: Any,
    indices: List[int],
    cfg: Any,
    read_memory: Callable[[], Any],
    log: Callable[[str], None],
    sleep: Callable[[float], Any],
) -> Tuple[List[int], Optional[int]]:
    """Devolve (instâncias que abriu, instância antes da qual parou por falta de memória).

    O segundo valor é None quando abriu tudo que faltava. A memória é conferida antes de
    cada abertura, depois do intervalo, para dar tempo da instância anterior ocupar a RAM dela.
    """
    opened: List[int] = []
    todo: List[int] = []
    for i in indices:
        if backend.is_running(i):
            log(f"Instância {i}: já estava aberta.")
        else:
            todo.append(i)

    for n, i in enumerate(todo):
        mem = read_memory()
        if mem is not None and mem.percent >= cfg.mem_limit_percent:
            log(f"Memória em {mem.percent}% (limite {cfg.mem_limit_percent}%): "
                f"parei antes de abrir a instância {i}.")
            return opened, i
        backend.launch(i)
        opened.append(i)
        log(f"Instância {i}: abrindo.")
        if n < len(todo) - 1:
            sleep(cfg.launch_delay_s)
    return opened, None
