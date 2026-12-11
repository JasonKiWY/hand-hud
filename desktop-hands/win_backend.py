"""Windows 창 조작 (pywin32 + ctypes).

좌표는 모두 실제 픽셀 기준입니다. 모니터마다 배율(125%, 150% 등)이 달라도 위치가 어긋나지 않도록
프로그램 시작 시 set_dpi_awareness()로 '모니터별 DPI 인식'을 켭니다.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt

import win32api
import win32con
import win32gui

user32 = ctypes.windll.user32
dwmapi = ctypes.windll.dwmapi

DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
SKIP_CLASSES = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "Windows.UI.Core.CoreWindow"}


def set_dpi_awareness():
    try:
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):  # PER_MONITOR_AWARE_V2
            return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        user32.SetProcessDPIAware()


class Win32Backend:
    def __init__(self):
        self.exclude: set[int] = set()   # 오버레이 창은 잡기 대상에서 뺀다
        self._mons = []
        self._primary = 0
        self.refresh_monitors()

    # ---------- 모니터 ----------
    def refresh_monitors(self):
        mons = []
        for i, (hmon, _hdc, _rect) in enumerate(win32api.EnumDisplayMonitors()):
            info = win32api.GetMonitorInfo(hmon)
            mons.append(tuple(info["Monitor"]))
            if info["Flags"] & 1:   # MONITORINFOF_PRIMARY
                self._primary = i
        # 왼쪽에 있는 모니터부터 번호를 매긴다
        order = sorted(range(len(mons)), key=lambda i: (mons[i][0], mons[i][1]))
        self._primary = order.index(self._primary)
        self._mons = [mons[i] for i in order]

    def monitors(self):
        return list(self._mons)

    def primary(self):
        return self._primary

    # ---------- 창 찾기 ----------
    def _cloaked(self, hwnd):
        v = ctypes.c_int(0)
        dwmapi.DwmGetWindowAttribute(wt.HWND(hwnd), DWMWA_CLOAKED, ctypes.byref(v), ctypes.sizeof(v))
        return v.value != 0

    def _usable(self, hwnd):
        if hwnd in self.exclude or not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
            return False
        if win32gui.GetClassName(hwnd) in SKIP_CLASSES or not win32gui.GetWindowText(hwnd):
            return False
        ex = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        if ex & (win32con.WS_EX_TOOLWINDOW | win32con.WS_EX_TRANSPARENT):
            return False
        return not self._cloaked(hwnd)

    def window_at(self, x, y):
        """(x, y) 위에 보이는 가장 위쪽 일반 창. EnumWindows는 위쪽 창부터 순서대로 돈다."""
        found = []

        def cb(hwnd, _):
            if self._usable(hwnd):
                l, t, r, b = self.visible_rect(hwnd)
                if l <= x < r and t <= y < b:
                    found.append(hwnd)
                    return False
            return True

        try:
            win32gui.EnumWindows(cb, None)
        except Exception:
            pass   # 콜백에서 False를 반환하면 pywin32가 오류를 내지만 정상 종료다
        return found[0] if found else None

    def visible_rect(self, hwnd):
        r = wt.RECT()
        if dwmapi.DwmGetWindowAttribute(wt.HWND(hwnd), DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(r), ctypes.sizeof(r)) == 0:
            return (r.left, r.top, r.right, r.bottom)
        return win32gui.GetWindowRect(hwnd)

    def title(self, hwnd):
        try:
            return win32gui.GetWindowText(hwnd)
        except Exception:
            return ""

    # ---------- 창 조작 ----------
    def prepare_grab(self, hwnd):
        """잡기 직전: 최대화돼 있으면 원래 크기로 되돌리고 맨 앞으로 가져온다."""
        before = win32gui.GetWindowRect(hwnd)
        was_max = bool(win32gui.IsZoomed(hwnd))
        if was_max:
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
        self._bring_front(hwnd)
        return before, win32gui.GetWindowRect(hwnd), was_max

    def _bring_front(self, hwnd):
        try:
            # 활성화(키보드 포커스 이동) 없이 창 순서만 맨 위로 올린다
            win32gui.SetWindowPos(hwnd, win32con.HWND_TOP, 0, 0, 0, 0,
                                  win32con.SWP_NOMOVE | win32con.SWP_NOSIZE | win32con.SWP_NOACTIVATE)
        except Exception:
            pass

    def set_rect(self, hwnd, l, t, w, h):
        try:
            win32gui.SetWindowPos(hwnd, 0, int(round(l)), int(round(t)), int(round(w)), int(round(h)),
                                  win32con.SWP_NOZORDER | win32con.SWP_NOACTIVATE)
        except Exception:
            return False
        nl, nt, _, _ = win32gui.GetWindowRect(hwnd)
        return abs(nl - round(l)) <= 2 and abs(nt - round(t)) <= 2

    def minimize(self, hwnd):
        win32gui.ShowWindow(hwnd, win32con.SW_MINIMIZE)

    def toggle_maximize(self, hwnd):
        if win32gui.IsZoomed(hwnd):
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            return "restore"
        win32gui.ShowWindow(hwnd, win32con.SW_MAXIMIZE)
        return "max"


class DryRunBackend:
    """창을 실제로 움직이지 않고, 할 일만 출력한다. 처음 시험해 볼 때 쓴다."""

    def __init__(self, real: Win32Backend):
        self.r = real
        self.exclude = real.exclude

    def __getattr__(self, name):          # 읽기 전용 기능은 실제 backend를 그대로 쓴다
        return getattr(self.r, name)

    def prepare_grab(self, hwnd):
        rect = win32gui.GetWindowRect(hwnd)
        print(f"[dry-run] 잡기: {self.r.title(hwnd)[:40]}")
        return rect, rect, False

    def set_rect(self, hwnd, l, t, w, h):
        return True

    def minimize(self, hwnd):
        print(f"[dry-run] 최소화: {self.r.title(hwnd)[:40]}")

    def toggle_maximize(self, hwnd):
        print(f"[dry-run] 최대화 전환: {self.r.title(hwnd)[:40]}")
        return "max"
