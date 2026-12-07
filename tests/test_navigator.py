import pytest
from fga_multibox import quests
from fga_multibox.config import Config
from fga_multibox.navigator import NavError, go_to_quest


class FakeLD:
    def __init__(self, fate=True, static=False):
        self.fate, self.static, self.n, self.log = fate, static, 0, []

    def fate_foreground(self, i, pkg):
        return self.fate

    def screen_hash(self, i):
        if not self.static:
            self.n += 1
        return f"h{self.n}"

    def tap_fraction(self, i, x, y):
        self.log.append(("tap", round(x, 3), round(y, 3)))

    def swipe_fraction(self, i, *a):
        self.log.append(("swipe",))


def run(ld, cfg=None, quest="x-a", **kw):
    msgs = []
    go_to_quest(ld, 0, cfg or Config(), "main1", "fuyuki", quest, msgs.append, sleep=lambda s: None, **kw)
    return msgs


def test_path_and_final_fga_tap():
    cfg = Config(tap_fga_play=[0.9, 0.8])
    ld = FakeLD()
    run(ld, cfg)
    taps = [e for e in ld.log if e[0] == "tap"]
    assert taps[0][1:] == (0.70, 0.30)          # Main Record 1
    assert sum(1 for e in ld.log if e[0] == "swipe") == 3
    assert taps[-2][1:] == (0.70, 0.27)         # cartão da quest
    assert taps[-1][1:] == (0.9, 0.8)           # play do FGA


def test_node_per_quest_and_override():
    cfg = Config(nav_points={"node_x-b": [0.5, 0.5]})
    ld = FakeLD()
    run(ld, cfg, quest="x-b", press_fga=False)
    assert ("tap", 0.5, 0.5) in ld.log


def test_refuses_when_fate_not_in_front():
    with pytest.raises(NavError):
        run(FakeLD(fate=False))


def test_stops_when_screen_never_changes():
    ld = FakeLD(static=True)
    with pytest.raises(NavError):
        run(ld)
    assert len([e for e in ld.log if e[0] == "tap"]) == 2   # tentou duas vezes e parou


def test_unknown_quest():
    with pytest.raises(NavError):
        go_to_quest(FakeLD(), 0, Config(), "main1", "fuyuki", "nope", print, sleep=lambda s: None)


def test_every_quest_has_a_point():
    for s in quests.QUESTS:
        for w in s["worlds"]:
            for q in w["quests"]:
                assert f"node_{q['id']}" in quests.POINTS
