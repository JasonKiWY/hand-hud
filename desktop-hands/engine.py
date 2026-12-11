"""손 제스처를 창 조작으로 바꾸는 판단 로직.

운영체제와 무관하게 작성했습니다. 실제 창 조작은 backend 객체(win_backend.Win32Backend 등)가 맡고,
테스트에서는 가짜 backend를 넣어 동작을 확인합니다.

동작
    집기(엄지·검지)            커서 아래 창을 잡아 옮기기
    두 손으로 같은 창 집기       벌리면 확대, 모으면 축소
    창을 집고 옆으로 휙 놓기      옆 모니터로 보내기
    주먹 1초                   커서 아래 창 최소화
    손바닥 펴고 0.8초 멈춤       커서 아래 창 최대화 / 원래 크기
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field


def clamp(v, a, b):
    return a if v < a else b if v > b else v


def dist(a, b):
    return math.hypot(a[0] - b[0], a[1] - b[1])


class OneEuro:
    """1€ 필터: 느리게 움직일 때는 떨림을 줄이고, 빠르게 움직일 때는 지연을 줄인다."""

    def __init__(self, min_cutoff=1.0, beta=0.004, d_cutoff=1.0):
        self.mc, self.beta, self.dc = min_cutoff, beta, d_cutoff
        self.x = None
        self.dx = 0.0
        self.t = 0.0

    @staticmethod
    def _alpha(cutoff, dt):
        r = 2 * math.pi * cutoff * dt
        return r / (r + 1)

    def reset(self):
        self.x = None
        self.dx = 0.0

    def __call__(self, x, t):
        if self.x is None:
            self.x, self.t = x, t
            return x
        dt = max(1e-3, t - self.t)
        self.t = t
        dx = (x - self.x) / dt
        self.dx += self._alpha(self.dc, dt) * (dx - self.dx)
        cutoff = self.mc + self.beta * abs(self.dx)
        self.x += self._alpha(cutoff, dt) * (x - self.x)
        return self.x


# 손가락: (끝, 둘째 마디) 랜드마크 번호
FINGERS = ((8, 6), (12, 10), (16, 14), (20, 18))


def classify(pts):
    """pts: 가로세로 비율을 맞춘 21개 (x, y). 반환: (집기 비율, 자세)."""
    size = dist(pts[0], pts[5]) + 1e-6
    pinch_ratio = dist(pts[4], pts[8]) / size
    w = pts[0]
    folded = [dist(pts[t], w) < dist(pts[p], w) for t, p in FINGERS]
    extended = [dist(pts[t], w) > dist(pts[p], w) * 1.1 for t, p in FINGERS]
    if all(folded):
        pose = "fist"
    elif all(extended) and pinch_ratio > 0.6:
        pose = "palm"
    else:
        pose = "other"
    return pinch_ratio, pose


@dataclass
class Config:
    margin: float = 0.15          # 카메라 가장자리 15%는 버리고 가운데만 화면 전체로 늘린다
    pinch_on: float = 0.30
    pinch_off: float = 0.48
    fist_hold: float = 1.0
    palm_hold: float = 0.8
    throw_speed: float = 1.4      # 놓는 순간 손 속도(화면 폭/초)가 이보다 빠르면 옆 모니터로 보낸다
    min_w: int = 320
    min_h: int = 220
    span: bool = False            # True면 손 움직임을 모든 모니터 전체에 대응시킨다
    lost_frames: int = 6


@dataclass
class Hand:
    on: bool = False
    x: float = 0.0
    y: float = 0.0
    ux: float = 0.0               # 화면 밖으로 잘리지 않은 위치(속도 계산용)
    uy: float = 0.0
    pinch: bool = False
    was: bool = False
    pose: str = "other"
    pose_t0: float = 0.0
    fired: bool = False
    grab: "Grab | None" = None
    lost: int = 0
    seen: bool = False
    prog: float = 0.0
    prog_kind: str = ""
    hover: tuple | None = None
    hist: list = field(default_factory=list)
    fx: OneEuro = field(default_factory=OneEuro)
    fy: OneEuro = field(default_factory=OneEuro)


@dataclass
class Grab:
    hwnd: object
    a: Hand
    b: Hand | None = None
    ox: float = 0.0
    oy: float = 0.0
    w: float = 0.0
    h: float = 0.0
    cur: tuple = (0, 0, 0, 0)     # (left, top, width, height) 마지막으로 보낸 위치
    # 두 손 크기 조절 시작 시점 값
    d0: float = 1.0
    w0: float = 0.0
    h0: float = 0.0
    cdx: float = 0.0
    cdy: float = 0.0
    fails: int = 0


class Engine:
    def __init__(self, backend, cfg: Config | None = None):
        self.b = backend
        self.cfg = cfg or Config()
        self.hands = [Hand(), Hand()]
        self.grabs: dict = {}
        self.paused = False
        self.toast: tuple[str, float] | None = None
        self.mons = backend.monitors()
        prim = backend.primary()
        others = [i for i in range(len(self.mons)) if i != prim]
        self.target = others[0] if others else prim   # 기본값: 외부 모니터
        self.last_t = None

    # ---------- 좌표 ----------
    def area(self):
        if self.cfg.span:
            ls, ts, rs, bs = zip(*self.mons)
            return min(ls), min(ts), max(rs), max(bs)
        return self.mons[self.target]

    def to_screen(self, nx, ny):
        """카메라 정규 좌표(좌우 반전 전) → (잘린 화면 좌표, 잘리지 않은 화면 좌표)."""
        m = self.cfg.margin
        l, t, r, b = self.area()
        gx = ((1 - nx) - m) / (1 - 2 * m)
        gy = (ny - m) / (1 - 2 * m)
        ux, uy = l + gx * (r - l), t + gy * (b - t)
        x, y = clamp(ux, l, r - 1), clamp(uy, t, b - 1)
        if self.cfg.span:
            x, y = self._nearest_point(x, y)
        return (x, y), (ux, uy)

    def _nearest_point(self, x, y):
        best, bd = (x, y), 1e18
        for l, t, r, b in self.mons:
            px, py = clamp(x, l, r - 1), clamp(y, t, b - 1)
            d = (px - x) ** 2 + (py - y) ** 2
            if d < bd:
                best, bd = (px, py), d
        return best

    def monitor_of(self, x, y):
        for i, (l, t, r, b) in enumerate(self.mons):
            if l <= x < r and t <= y < b:
                return i
        return min(range(len(self.mons)), key=lambda i: abs((self.mons[i][0] + self.mons[i][2]) / 2 - x))

    def next_target(self, now):
        self.release_all()
        self.target = (self.target + 1) % len(self.mons)
        self.say(f"모니터 {self.target + 1}번으로 전환", now)

    def say(self, text, now, dur=1.3):
        self.toast = (text, now + dur)

    def toggle_pause(self, now):
        self.paused = not self.paused
        self.release_all()
        self.say("일시정지" if self.paused else "다시 시작", now)

    def release_all(self):
        for h in self.hands:
            h.grab = None
        self.grabs.clear()

    # ---------- 매 프레임 ----------
    def update(self, hands_lm, aspect, now):
        """hands_lm: 손마다 21개 (x, y) 카메라 정규 좌표 목록. aspect: 카메라 가로/세로."""
        self.last_t = now
        for h in self.hands:
            h.seen = False
        for lm in hands_lm[:2]:
            pts = [(p[0] * aspect, p[1]) for p in lm]
            ratio, pose = classify(pts)
            (sx, sy), (ux, uy) = self.to_screen((lm[4][0] + lm[8][0]) / 2, (lm[4][1] + lm[8][1]) / 2)
            free = [h for h in self.hands if not h.seen]
            h = min(free, key=lambda k: math.hypot(k.x - sx, k.y - sy) if k.on else 1e18)
            h.seen = True
            if not h.on:
                h.fx.reset()
                h.fy.reset()
                h.hist.clear()
            h.on, h.lost = True, 0
            h.x, h.y = h.fx(sx, now), h.fy(sy, now)
            h.ux, h.uy = ux, uy
            h.hist.append((now, ux, uy))
            h.hist = [p for p in h.hist if now - p[0] < 0.2]
            h.pinch = pose != "fist" and (ratio < self.cfg.pinch_off if h.pinch else ratio < self.cfg.pinch_on)
            if pose != h.pose:
                h.pose, h.pose_t0, h.fired = pose, now, False
        for h in self.hands:
            if not h.seen and h.on:
                h.lost += 1
                if h.lost > self.cfg.lost_frames:
                    self._release(h, now, throw=False)
                    h.on = h.pinch = h.was = False
                    h.pose, h.prog, h.hover = "other", 0.0, None
        if self.paused:
            for h in self.hands:
                h.prog, h.hover = 0.0, None
            return

        for h in self.hands:
            if not h.on:
                continue
            if h.pinch and not h.was:
                self._press(h, now)
            elif not h.pinch and h.was:
                self._release(h, now, throw=True)
            h.was = h.pinch
        for g in list(self.grabs.values()):
            self._apply(g, now)
        for h in self.hands:
            if h.on:
                self._holds(h, now)
                h.hover = None
                if not h.grab:
                    hw = self.b.window_at(h.x, h.y)
                    h.hover = self.b.visible_rect(hw) if hw else None

    # ---------- 잡기, 놓기 ----------
    def _press(self, h, now):
        hw = self.b.window_at(h.x, h.y)
        if hw is None:
            return
        g = self.grabs.get(hw)
        if g is not None:
            if g.b is None and g.a is not h:   # 같은 창을 두 번째 손으로 집음 → 크기 조절
                g.b = h
                h.grab = g
                l, t, w, hh = g.cur
                mx, my = (g.a.x + h.x) / 2, (g.a.y + h.y) / 2
                g.d0 = max(40.0, math.hypot(g.a.x - h.x, g.a.y - h.y))
                g.w0, g.h0 = w, hh
                g.cdx, g.cdy = l + w / 2 - mx, t + hh / 2 - my
            return
        before, after, was_max = self.b.prepare_grab(hw)
        l, t, r, b = after
        g = Grab(hwnd=hw, a=h, w=r - l, h=b - t, cur=(l, t, r - l, b - t))
        if was_max:   # 최대화된 창은 원래 크기로 되돌린 뒤, 손이 창의 같은 가로 비율 지점을 잡도록 맞춘다
            fx = clamp((h.x - before[0]) / max(1, before[2] - before[0]), 0.1, 0.9)
            g.ox, g.oy = -fx * g.w, -20.0
        else:
            g.ox, g.oy = l - h.x, t - h.y
        self.grabs[hw] = g
        h.grab = g

    def _rebase(self, g):
        l, t, w, hh = g.cur
        g.w, g.h = w, hh
        g.ox, g.oy = l - g.a.x, t - g.a.y

    def _release(self, h, now, throw):
        g = h.grab
        h.grab = None
        if g is None:
            return
        if g.b is h:
            g.b = None
            self._rebase(g)
        elif g.a is h:
            if g.b is not None:
                g.a, g.b = g.b, None
                self._rebase(g)
            else:
                self.grabs.pop(g.hwnd, None)
                if throw:
                    self._maybe_throw(g, h, now)

    def _maybe_throw(self, g, h, now):
        if len(self.mons) < 2 or len(h.hist) < 2:
            return
        (t0, x0, y0), (t1, x1, y1) = h.hist[0], h.hist[-1]
        dt = max(1e-3, t1 - t0)
        vx, vy = (x1 - x0) / dt, (y1 - y0) / dt
        l, t, w, hh = g.cur
        cur = self.monitor_of(l + w / 2, t + hh / 2)
        cl, ct, cr, cb = self.mons[cur]
        if abs(vx) < self.cfg.throw_speed * (cr - cl) or abs(vx) < 2 * abs(vy):
            return
        ccx = (cl + cr) / 2
        side = [i for i in range(len(self.mons)) if i != cur and ((self.mons[i][0] + self.mons[i][2]) / 2 - ccx) * vx > 0]
        if not side:
            return
        dst = min(side, key=lambda i: abs((self.mons[i][0] + self.mons[i][2]) / 2 - ccx))
        dl, dt_, dr, db = self.mons[dst]
        nw, nh = min(w, (dr - dl) * 0.9), min(hh, (db - dt_) * 0.9)
        fx = clamp((l - cl) / max(1, (cr - cl) - w), 0, 1) if (cr - cl) > w else 0.5
        fy = clamp((t - ct) / max(1, (cb - ct) - hh), 0, 1) if (cb - ct) > hh else 0.5
        nl = dl + fx * ((dr - dl) - nw)
        nt = dt_ + fy * ((db - dt_) - nh)
        if self.b.set_rect(g.hwnd, nl, nt, nw, nh):
            self.say(f"모니터 {dst + 1}번으로 보냈어요", now)

    def _apply(self, g, now):
        a, b = g.a, g.b
        if b is not None:
            d = math.hypot(a.x - b.x, a.y - b.y)
            s = d / g.d0
            l, t, r, bb = self.mons[self.monitor_of(*self._center(g))]
            w = clamp(g.w0 * s, self.cfg.min_w, r - l)
            hh = clamp(g.h0 * s, self.cfg.min_h, bb - t)
            cx, cy = (a.x + b.x) / 2 + g.cdx, (a.y + b.y) / 2 + g.cdy
            rect = (cx - w / 2, cy - hh / 2, w, hh)
        else:
            rect = (a.x + g.ox, a.y + g.oy, g.w, g.h)
        if all(abs(p - q) < 0.5 for p, q in zip(rect, g.cur)):
            return
        if self.b.set_rect(g.hwnd, *rect):
            g.cur = rect
            g.fails = 0
        else:
            g.fails += 1
            if g.fails > 3:   # 관리자 권한으로 실행된 창 등은 일반 프로그램이 옮길 수 없다
                self.say("이 창은 옮길 수 없어요(관리자 권한 창일 수 있어요)", now, 2.0)
                for h in (a, b):
                    if h is not None:
                        h.grab = None
                self.grabs.pop(g.hwnd, None)

    @staticmethod
    def _center(g):
        l, t, w, hh = g.cur
        return l + w / 2, t + hh / 2

    # ---------- 자세 유지 동작 ----------
    def _holds(self, h, now):
        h.prog, h.prog_kind = 0.0, ""
        if h.grab or h.pinch or h.pose not in ("fist", "palm"):
            return
        if h.pose == "palm" and len(h.hist) >= 2:
            (t0, x0, y0), (t1, x1, y1) = h.hist[0], h.hist[-1]
            l, t, r, b = self.area()
            if math.hypot(x1 - x0, y1 - y0) / max(1e-3, t1 - t0) > 0.35 * (r - l):
                h.pose_t0 = now   # 손바닥을 움직이는 중이면 시간을 다시 잰다
        need = self.cfg.fist_hold if h.pose == "fist" else self.cfg.palm_hold
        h.prog = clamp((now - h.pose_t0) / need, 0, 1)
        h.prog_kind = h.pose
        if h.prog >= 1 and not h.fired:
            h.fired = True
            hw = self.b.window_at(h.x, h.y)
            if hw is None:
                return
            title = self.b.title(hw)[:30]
            if h.pose == "fist":
                self.b.minimize(hw)
                self.say(f"최소화: {title}", now)
            else:
                state = self.b.toggle_maximize(hw)
                self.say(f"{'최대화' if state == 'max' else '원래 크기'}: {title}", now)
