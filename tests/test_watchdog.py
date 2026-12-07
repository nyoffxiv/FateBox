"""Testes da lógica do vigia com um emulador falso e um relógio falso.

Rodar:  python -m unittest discover -s tests -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fga_multibox.config import Config, parse_instances  # noqa: E402
from fga_multibox.ldplayer import parse_list2  # noqa: E402
from fga_multibox.watchdog import Watchdog  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 0.0

    def now(self):
        return self.t

    def advance(self, seconds):
        self.t += seconds


class FakeBackend:
    """Emulador falso. Por padrão tudo está saudável e a tela muda a cada checagem."""

    def __init__(self, clock):
        self.clock = clock
        self.running = {}
        self.adb = {}
        self.fate = {}
        self.fg = {}
        self.static = {}  # índice -> hash fixo (tela congelada)
        self.calls = []

    def is_running(self, i):
        return self.running.get(i, True)

    def adb_alive(self, i):
        return self.running.get(i, True) and self.adb.get(i, True)

    def boot_completed(self, i):
        return True

    def fate_running(self, i, pkg):
        return self.fate.get(i, True)

    def fate_foreground(self, i, pkg):
        return self.fg.get(i, True)

    def screen_hash(self, i):
        return self.static.get(i, f"h{self.clock.now()}")

    def force_stop(self, i, pkg):
        self.calls.append(("force_stop", i))
        self.fate[i] = False
        self.fg[i] = False

    def start_app(self, i, pkg):
        self.calls.append(("start_app", i))
        self.fate[i] = True
        self.fg[i] = True

    def tap_fraction(self, i, fx, fy):
        self.calls.append(("tap", i, round(fx, 2), round(fy, 2)))

    def launch(self, i):
        self.calls.append(("launch", i))
        self.running[i] = True
        self.adb[i] = True
        self.fate[i] = False
        self.fg[i] = False

    def quit(self, i):
        self.calls.append(("quit", i))
        self.running[i] = False

    def names(self, kind):
        return [c for c in self.calls if c[0] == kind]


class FakeNotifier:
    def __init__(self):
        self.messages = []

    def send(self, text, wait=False):
        self.messages.append(text)
        return []


def make(indices=(0,), **overrides):
    clock = Clock()
    backend = FakeBackend(clock)
    cfg = Config()
    cfg.tap_fga_play = [0.9, 0.8]
    cfg.fate_load_wait_s = 90
    for key, value in overrides.items():
        setattr(cfg, key, value)
    notifier = FakeNotifier()
    logs = []
    wd = Watchdog(backend, cfg, notifier, log=logs.append, now=clock.now, sleep=clock.advance)
    wd.states = {i: __import__("fga_multibox.watchdog", fromlist=["InstanceState"]).InstanceState(index=i, name=f"E{i}") for i in indices}
    return clock, backend, wd, notifier, logs


def run_ticks(clock, wd, minutes, step=60):
    for _ in range(int(minutes * 60 / step)):
        wd.tick()
        clock.advance(step)


class ParsingTests(unittest.TestCase):
    def test_instances_ranges(self):
        self.assertEqual(parse_instances("0-5"), [0, 1, 2, 3, 4, 5])
        self.assertEqual(parse_instances("1, 3 ,5-6, 3"), [1, 3, 5, 6])

    def test_instances_errors(self):
        for bad in ("", "a", "5-2", "1,,x"):
            with self.assertRaises(ValueError):
                parse_instances(bad)

    def test_list2(self):
        text = "0,LDPlayer,0,0,0,-1,-1\n1,FGA-1,12345,67890,1,4321,8765\n\n"
        insts = parse_list2(text)
        self.assertEqual([(i.index, i.name, i.running) for i in insts], [(0, "LDPlayer", False), (1, "FGA-1", True)])


class WatchdogTests(unittest.TestCase):
    def test_healthy_instance_is_left_alone(self):
        clock, backend, wd, notifier, _ = make()
        run_ticks(clock, wd, 30)
        self.assertEqual(backend.calls, [])
        self.assertEqual(wd.states[0].status, "ok")
        self.assertTrue(wd.states[0].armed)
        self.assertEqual(notifier.messages, [])

    def test_frozen_screen_restarts_fate_and_presses_play(self):
        clock, backend, wd, notifier, _ = make()
        backend.static[0] = "congelada"
        run_ticks(clock, wd, 8)
        self.assertEqual(backend.names("force_stop"), [("force_stop", 0)])
        self.assertEqual(backend.names("start_app"), [("start_app", 0)])
        self.assertEqual(backend.names("tap"), [("tap", 0, 0.9, 0.8)])
        self.assertEqual(wd.states[0].restarts, 1)
        self.assertEqual(wd.states[0].status, "ok")
        self.assertTrue(any("tela parada" in m for m in notifier.messages))

    def test_short_freeze_is_ignored(self):
        clock, backend, wd, _, _ = make()
        backend.static[0] = "parada"
        run_ticks(clock, wd, 3)  # menos que freeze_minutes (5)
        backend.static.pop(0)
        run_ticks(clock, wd, 10)
        self.assertEqual(backend.calls, [])

    def test_optional_resume_tap_comes_before_play(self):
        clock, backend, wd, _, _ = make(tap_resume=[0.5, 0.6])
        backend.static[0] = "x"
        run_ticks(clock, wd, 8)
        taps = backend.names("tap")
        self.assertEqual(taps, [("tap", 0, 0.5, 0.6), ("tap", 0, 0.9, 0.8)])

    def test_no_play_press_when_disabled(self):
        clock, backend, wd, _, _ = make(press_fga_after_restart=False)
        backend.static[0] = "x"
        run_ticks(clock, wd, 8)
        self.assertEqual(backend.names("tap"), [])
        self.assertEqual(len(backend.names("start_app")), 1)

    def test_fate_crash_needs_two_consecutive_checks(self):
        clock, backend, wd, _, _ = make()
        wd.tick()  # saudável: arma a instância
        clock.advance(60)
        backend.fate[0] = False
        wd.tick()
        self.assertEqual(backend.calls, [])  # 1/2: ainda só conferindo
        self.assertEqual(wd.states[0].status, "checking")
        clock.advance(60)
        wd.tick()  # 2/2: age
        self.assertEqual(len(backend.names("start_app")), 1)

    def test_single_blip_resets_counter(self):
        clock, backend, wd, _, _ = make()
        wd.tick()
        backend.fate[0] = False
        clock.advance(60)
        wd.tick()
        backend.fate[0] = True
        clock.advance(60)
        wd.tick()
        backend.fate[0] = False
        clock.advance(60)
        wd.tick()
        self.assertEqual(backend.calls, [])

    def test_instance_not_armed_is_not_touched(self):
        clock, backend, wd, notifier, _ = make()
        backend.fate[0] = False  # já começa com o jogo fechado
        run_ticks(clock, wd, 10)
        self.assertEqual(backend.calls, [])
        self.assertEqual(wd.states[0].status, "waiting")
        self.assertFalse(wd.states[0].armed)

    def test_act_on_idle_instances(self):
        clock, backend, wd, _, _ = make(act_on_idle_instances=True)
        backend.fate[0] = False
        run_ticks(clock, wd, 3)
        self.assertEqual(len(backend.names("start_app")), 1)

    def test_dead_adb_restarts_emulator(self):
        clock, backend, wd, _, _ = make()
        wd.tick()
        backend.adb[0] = False
        clock.advance(60)
        wd.tick()
        clock.advance(60)
        wd.tick()
        self.assertEqual(backend.names("quit"), [("quit", 0)])
        self.assertEqual(backend.names("launch"), [("launch", 0)])
        self.assertEqual(len(backend.names("start_app")), 1)  # reabriu o Fate depois do boot
        self.assertEqual(wd.states[0].status, "ok")

    def test_closed_emulator_is_relaunched_when_armed(self):
        clock, backend, wd, _, _ = make()
        wd.tick()
        backend.running[0] = False
        clock.advance(60)
        wd.tick()
        self.assertEqual(backend.names("launch"), [("launch", 0)])

    def test_closed_emulator_is_ignored_when_never_armed(self):
        clock, backend, wd, _, _ = make()
        backend.running[0] = False
        run_ticks(clock, wd, 5)
        self.assertEqual(backend.calls, [])
        self.assertEqual(wd.states[0].status, "idle")

    def test_escalation_then_give_up(self):
        clock, backend, wd, notifier, _ = make()
        backend.static[0] = "sempre-igual"
        for _ in range(200):
            wd.tick()
            clock.advance(60)
            if wd.states[0].status == "gave_up":
                break
        st = wd.states[0]
        self.assertEqual(st.status, "gave_up")
        # 2 reaberturas do Fate, depois 2 reinícios de emulador, depois desiste
        self.assertEqual(len(backend.names("quit")), 2)
        self.assertEqual(len(backend.names("launch")), 2)
        self.assertTrue(any("parei de mexer" in m for m in notifier.messages))
        calls_before = len(backend.calls)
        run_ticks(clock, wd, 30)
        self.assertEqual(len(backend.calls), calls_before)  # não mexe mais

    def test_old_attempts_expire_with_the_time_window(self):
        clock, backend, wd, _, _ = make(window_minutes=10)
        backend.static[0] = "x"
        for _ in range(400):
            wd.tick()
            clock.advance(60)
        # com janela curta, as tentativas antigas somem e ele nunca chega a desistir
        self.assertNotEqual(wd.states[0].status, "gave_up")

    def test_only_warn_does_nothing_but_warns_once(self):
        clock, backend, wd, notifier, _ = make(only_warn=True)
        backend.static[0] = "x"
        run_ticks(clock, wd, 9)
        self.assertEqual(backend.calls, [])
        self.assertEqual(wd.states[0].status, "problem")
        warns = [m for m in notifier.messages if "só avisar" in m]
        self.assertEqual(len(warns), 1)

    def test_instances_recover_one_at_a_time_and_independently(self):
        clock, backend, wd, _, _ = make(indices=(0, 1))
        backend.static[1] = "congelada"
        run_ticks(clock, wd, 8)
        self.assertEqual([c for c in backend.calls if c[0] == "force_stop"], [("force_stop", 1)])
        self.assertEqual(wd.states[0].restarts, 0)
        self.assertEqual(wd.states[1].restarts, 1)

    def test_force_recovery_runs_even_in_only_warn_mode(self):
        clock, backend, wd, _, _ = make(only_warn=True)
        ok = wd.force_recovery(0, 1)
        self.assertTrue(ok)
        self.assertEqual(len(backend.names("start_app")), 1)
        self.assertEqual(len(backend.names("tap")), 1)

    def test_failed_open_reports_problem(self):
        clock, backend, wd, notifier, _ = make()

        def never_opens(i, pkg):
            backend.calls.append(("start_app", i))

        backend.start_app = never_opens
        backend.static[0] = "x"
        run_ticks(clock, wd, 8)
        self.assertEqual(wd.states[0].status, "problem")
        self.assertTrue(any("falhou" in m for m in notifier.messages))

    def test_snapshot_shape(self):
        clock, backend, wd, _, _ = make(indices=(2, 0))
        wd.tick()
        snap = wd.snapshot()
        self.assertEqual([r["index"] for r in snap], [0, 2])
        self.assertEqual(set(snap[0]), {"index", "name", "status", "detail", "uptime_s", "restarts"})


if __name__ == "__main__":
    unittest.main()
