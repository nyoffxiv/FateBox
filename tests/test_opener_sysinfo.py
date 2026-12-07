"""Testes da abertura com limite de memória e da leitura de memória.

Rodar:  python -m unittest discover -s tests -v
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fga_multibox.config import Config  # noqa: E402
from fga_multibox.opener import open_instances  # noqa: E402
from fga_multibox.sysinfo import MemInfo, classify, memory_status  # noqa: E402


class FakeBackend:
    def __init__(self, running=()):
        self.running = set(running)
        self.launched = []

    def is_running(self, i):
        return i in self.running

    def launch(self, i):
        self.launched.append(i)
        self.running.add(i)


def run_open(indices, percents, running=(), limit=90, delay=20):
    """`percents` é a lista de leituras de memória, uma por abertura tentada."""
    backend = FakeBackend(running)
    cfg = Config()
    cfg.mem_limit_percent = limit
    cfg.launch_delay_s = delay
    readings = iter(percents)
    sleeps, logs = [], []

    def read():
        try:
            return MemInfo(percent=next(readings), total_mb=16384, avail_mb=4096)
        except StopIteration:
            return MemInfo(percent=percents[-1], total_mb=16384, avail_mb=4096)

    result = open_instances(backend, indices, cfg, read, logs.append, sleeps.append)
    return backend, result, sleeps, logs


class OpenerTests(unittest.TestCase):
    def test_opens_everything_when_memory_is_fine(self):
        backend, (opened, stopped), sleeps, _ = run_open([0, 1, 2, 3, 4], [40, 50, 60, 70, 75])
        self.assertEqual(backend.launched, [0, 1, 2, 3, 4])
        self.assertEqual(opened, [0, 1, 2, 3, 4])
        self.assertIsNone(stopped)
        self.assertEqual(sleeps, [20, 20, 20, 20])  # sem espera depois da última

    def test_stops_when_memory_reaches_the_limit(self):
        backend, (opened, stopped), _, logs = run_open([0, 1, 2, 3, 4], [40, 60, 80, 91, 95])
        self.assertEqual(backend.launched, [0, 1, 2])
        self.assertEqual(stopped, 3)
        self.assertTrue(any("parei antes de abrir a instância 3" in m for m in logs))

    def test_limit_is_inclusive(self):
        backend, (_, stopped), _, _ = run_open([0, 1], [50, 90], limit=90)
        self.assertEqual(backend.launched, [0])
        self.assertEqual(stopped, 1)

    def test_opens_nothing_if_memory_is_already_high(self):
        backend, (opened, stopped), _, _ = run_open([0, 1], [95])
        self.assertEqual(backend.launched, [])
        self.assertEqual(stopped, 0)

    def test_already_running_instances_are_skipped_without_waiting(self):
        backend, (opened, stopped), sleeps, logs = run_open([0, 1, 2], [40, 40], running={0, 1})
        self.assertEqual(backend.launched, [2])
        self.assertEqual(sleeps, [])
        self.assertIsNone(stopped)
        self.assertEqual(sum("já estava aberta" in m for m in logs), 2)

    def test_unreadable_memory_does_not_block_opening(self):
        backend = FakeBackend()
        cfg = Config()
        opened, stopped = open_instances(backend, [0, 1], cfg, lambda: None, lambda m: None, lambda s: None)
        self.assertEqual(opened, [0, 1])
        self.assertIsNone(stopped)

    def test_default_is_five_instances(self):
        self.assertEqual(Config().instance_list(), [0, 1, 2, 3, 4])


class SysinfoTests(unittest.TestCase):
    def test_classify(self):
        self.assertEqual(classify(50, 85, 90), "ok")
        self.assertEqual(classify(84, 85, 90), "ok")
        self.assertEqual(classify(85, 85, 90), "warn")
        self.assertEqual(classify(89, 85, 90), "warn")
        self.assertEqual(classify(90, 85, 90), "bad")
        self.assertEqual(classify(99, 85, 90), "bad")

    def test_memory_status_reads_something_sane(self):
        info = memory_status()
        self.assertIsNotNone(info)
        self.assertTrue(0 <= info.percent <= 100)
        self.assertGreater(info.total_mb, 0)
        self.assertGreaterEqual(info.total_mb, info.avail_mb)
        self.assertEqual(info.used_mb, info.total_mb - info.avail_mb)


if __name__ == "__main__":
    unittest.main()
