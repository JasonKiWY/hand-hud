"""engine.py 동작 확인용 테스트. Windows 없이도 돌아갑니다.

    python test_engine.py
"""
from engine import Config, Engine

# 노트북(1번, 1920x1080, 주 모니터) 오른쪽에 외부 모니터(2번, 2560x1440)
MONS = [(0, 0, 1920, 1080), (1920, 0, 4480, 1440)]
ASPECT = 640 / 480
DT = 1 / 30


class FakeBackend:
    def __init__(self):
        self.exclude = set()
        # z 순서: 앞쪽이 위
        self.wins = {"A": [2100, 200, 2900, 800], "B": [2600, 400, 3600, 1100]}
        self.z = ["A", "B"]
        self.maxed = set()
        self.log = []

    def monitors(self):
        return list(MONS)

    def primary(self):
        return 0

    def window_at(self, x, y):
        for k in self.z:
            l, t, r, b = self.wins[k]
            if k not in self.minimized() and l <= x < r and t <= y < b:
                return k
        return None

    def minimized(self):
        return {e[1] for e in self.log if e[0] == "min"}

    def visible_rect(self, k):
        return tuple(self.wins[k])

    def title(self, k):
        return f"창 {k}"

    def prepare_grab(self, k):
        before = tuple(self.wins[k])
        was = k in self.maxed
        if was:
            self.maxed.discard(k)
            self.wins[k] = [2200, 300, 3000, 900]
        self.z.remove(k)
        self.z.insert(0, k)
        return before, tuple(self.wins[k]), was

    def set_rect(self, k, l, t, w, h):
        self.wins[k] = [l, t, l + w, t + h]
        return True

    def minimize(self, k):
        self.log.append(("min", k))

    def toggle_maximize(self, k):
        if k in self.maxed:
            self.maxed.discard(k)
            return "restore"
        self.maxed.add(k)
        l, t, r, b = MONS[1]
        self.wins[k] = [l, t, r, b]
        return "max"


def hand(e, sx, sy, pose="open"):
    """화면 좌표 (sx, sy)를 가리키는 가짜 손 랜드마크 21개(카메라 정규 좌표)."""
    l, t, r, b = e.area()
    m = e.cfg.margin
    cx = 1 - (m + (sx - l) / (r - l) * (1 - 2 * m))   # 커서 x(좌우 반전 전)
    cy = m + (sy - t) / (b - t) * (1 - 2 * m)
    a = ASPECT
    if pose == "pinch":
        tip8 = (0.0, -0.07)
        th = tip8
    elif pose == "fist":
        tip8 = (0.0, 0.01)
        th = (-0.03 / a, 0.0)
    else:
        tip8 = (0.0, -0.09)
        th = (-0.08 / a, -0.02)
    # 커서 = 엄지 끝과 검지 끝의 중점이 되도록 손 기준점(검지 뿌리)을 잡는다
    bx = cx - (tip8[0] + th[0]) / 2
    by = cy - (tip8[1] + th[1]) / 2
    pts = [(bx, by)] * 21
    pts = list(pts)
    pts[0] = (bx, by + 0.10)                     # 손목
    pts[5] = (bx, by)                            # 검지 뿌리
    pts[4] = (bx + th[0], by + th[1])
    pts[8] = (bx + tip8[0], by + tip8[1])
    pts[6] = (bx, by - 0.035)                    # 검지 둘째 마디
    for i, (tip, pip, mcp) in enumerate(((12, 10, 9), (16, 14, 13), (20, 18, 17))):
        ox = 0.02 * (i + 1) / a
        pts[mcp] = (bx + ox, by)
        pts[pip] = (bx + ox, by - 0.035)
        pts[tip] = (bx + ox, by + (0.01 if pose == "fist" else -0.08))
    return pts


class Sim:
    def __init__(self, **cfg):
        self.b = FakeBackend()
        self.e = Engine(self.b, Config(**cfg))
        self.t = 0.0

    def step(self, *hands, n=1):
        for _ in range(n):
            self.t += DT
            self.e.update([hand(self.e, *h) for h in hands], ASPECT, self.t)

    def glide(self, frm, to, pose, n):
        for i in range(n + 1):
            f = i / n
            self.step((frm[0] + (to[0] - frm[0]) * f, frm[1] + (to[1] - frm[1]) * f, pose))


def test_default_target_is_external_monitor():
    s = Sim()
    assert s.e.target == 1


def test_grab_and_move():
    s = Sim()
    s.step((2300, 300, "open"), n=10)
    s.step((2300, 300, "pinch"), n=3)
    assert s.e.grabs, "창을 잡지 못함"
    s.glide((2300, 300), (2700, 600), "pinch", 30)
    s.step((2700, 600, "pinch"), n=10)
    l, t, r, b = s.b.wins["A"]
    assert abs(l - 2500) < 25 and abs(t - 500) < 25, (l, t)
    assert (r - l, b - t) == (800, 600)
    s.step((2700, 600, "open"), n=3)
    assert not s.e.grabs


def test_two_hand_resize():
    s = Sim()
    s.step((2300, 400, "open"), (2700, 400, "open"), n=10)
    s.step((2300, 400, "pinch"), (2700, 400, "open"), n=3)
    s.step((2300, 400, "pinch"), (2700, 400, "pinch"), n=3)
    g = next(iter(s.e.grabs.values()))
    assert g.b is not None, "두 번째 손이 같은 창을 잡지 못함"
    for i in range(31):
        d = 200 + 200 * i / 30
        s.step((2500 - d, 400, "pinch"), (2500 + d, 400, "pinch"))
    s.step((2100, 400, "pinch"), (2900, 400, "pinch"), n=10)
    l, t, r, b = s.b.wins["A"]
    assert 1400 < r - l < 1700 and 1050 < b - t < 1250, (r - l, b - t)   # 약 2배
    s.step((2100, 400, "pinch"), (2900, 400, "open"), n=3)                 # 한 손만 놓으면 옮기기로 돌아감
    assert g.b is None and s.e.grabs


def test_throw_to_other_monitor():
    s = Sim()
    s.step((2300, 300, "open"), n=10)
    s.step((2300, 300, "pinch"), n=3)
    for i in range(1, 7):   # 0.2초 동안 왼쪽으로 빠르게 휙
        s.step((2300 - i * 330, 300, "pinch"))
    s.step((300, 300, "open"))
    l, t, r, b = s.b.wins["A"]
    assert r <= 1920 and l >= 0, ("노트북 화면으로 가지 않음", (l, t, r, b))


def test_slow_release_does_not_throw():
    s = Sim()
    s.step((2300, 300, "open"), n=10)
    s.step((2300, 300, "pinch"), n=3)
    s.glide((2300, 300), (2100, 300), "pinch", 30)
    s.step((2100, 300, "open"), n=3)
    assert s.b.wins["A"][0] > 1800 and s.e.toast is None, s.b.wins["A"]   # 끈 만큼만 움직이고 던지지 않음


def test_fist_minimizes():
    s = Sim()
    s.step((3300, 900, "open"), n=5)
    s.step((3300, 900, "fist"), n=40)
    assert ("min", "B") in s.b.log, s.b.log


def test_palm_toggles_maximize_and_grab_restores():
    s = Sim()
    s.step((3300, 900, "palm"), n=30)
    assert "B" in s.b.maxed
    s.step((3300, 900, "open"), n=3)
    s.step((3300, 900, "pinch"), n=3)
    assert "B" not in s.b.maxed, "최대화 창을 잡을 때 원래 크기로 돌아가야 함"


def test_moving_palm_does_not_maximize():
    s = Sim()
    s.glide((2200, 900), (4200, 900), "palm", 27)
    assert not s.b.maxed


def test_pause_blocks_actions():
    s = Sim()
    s.e.toggle_pause(0)
    s.step((2300, 300, "open"), n=5)
    s.step((2300, 300, "pinch"), n=5)
    assert not s.e.grabs


def test_hand_lost_releases():
    s = Sim()
    s.step((2300, 300, "open"), n=5)
    s.step((2300, 300, "pinch"), n=3)
    for _ in range(10):
        s.t += DT
        s.e.update([], ASPECT, s.t)
    assert not s.e.grabs and not s.e.hands[0].on


if __name__ == "__main__":
    import sys
    fails = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            try:
                fn()
                print("통과", name)
            except AssertionError as ex:
                fails += 1
                print("실패", name, ex)
    sys.exit(1 if fails else 0)
