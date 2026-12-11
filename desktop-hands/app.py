"""손으로 Windows 창 옮기기 (desktop-hands)

노트북 웹캠으로 손을 인식해서, 노트북 화면과 외부 모니터에 걸쳐 실제 창을 옮기고 크기를 바꿉니다.

실행
    python app.py              # 창을 실제로 움직임
    python app.py --dry-run    # 창은 그대로 두고 화면 표시와 출력만(처음 시험용)

단축키 (어느 프로그램을 쓰고 있어도 동작)
    Ctrl+Alt+H  일시정지 / 다시 시작
    Ctrl+Alt+M  손이 가리키는 모니터 바꾸기
    Ctrl+Alt+Q  종료
"""
from __future__ import annotations

import argparse
import faulthandler
import os
import traceback
import pathlib
import queue
import signal
import sys
import threading
import time
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
MODEL_URL = "https://storage.googleapis.com/mediapipe-models/hand_landmarker/hand_landmarker/float16/1/hand_landmarker.task"
MODEL_PATH = HERE / "hand_landmarker.task"
LOG_PATH = HERE / "last_run.log"
BONES = [(0, 1), (1, 2), (2, 3), (3, 4), (0, 5), (5, 6), (6, 7), (7, 8), (5, 9), (9, 10), (10, 11), (11, 12),
         (9, 13), (13, 14), (14, 15), (15, 16), (13, 17), (0, 17), (17, 18), (18, 19), (19, 20)]


class _Tee:
    """콘솔과 로그 파일에 동시에 쓴다."""

    def __init__(self, *streams):
        self.streams = [s for s in streams if s is not None]

    def write(self, data):
        for s in self.streams:
            try:
                s.write(data)
                s.flush()
            except Exception:
                pass

    def flush(self):
        pass


_LOG = None
_seen_errors: set = set()


def log_error(where, exc_info=None):
    """오류 내용을 로그 파일과 콘솔에 직접 쓴다(같은 오류는 한 번만)."""
    text = "".join(traceback.format_exception(*(exc_info or sys.exc_info())))
    key = (where, text)
    if key in _seen_errors:
        return
    _seen_errors.add(key)
    msg = f"\n[오류: {where}]\n{text}"
    for s in (_LOG, sys.__stderr__):
        try:
            s.write(msg)
            s.flush()
        except Exception:
            pass


def start_log():
    global _LOG
    _LOG = open(LOG_PATH, "w", encoding="utf-8", buffering=1)
    sys.stdout = _Tee(sys.__stdout__, _LOG)
    sys.stderr = _Tee(sys.__stderr__, _LOG)
    faulthandler.enable(_LOG)   # 파이썬 밖(DLL 등)에서 강제 종료돼도 위치를 남긴다
    sys.excepthook = lambda *ei: log_error("처리되지 않은 오류", ei)
    threading.excepthook = lambda a: log_error(f"스레드 {a.thread.name if a.thread else ''}", (a.exc_type, a.exc_value, a.exc_traceback))
    import platform
    print(f"실행 기록: {LOG_PATH}")
    print(f"Python {platform.python_version()} / {platform.platform()}")


def open_camera(cv2, idx):
    """카메라 연결 방식을 차례로 시도한다. 노트북마다 잘 되는 방식이 다르다."""
    for api, name in ((cv2.CAP_MSMF, "MSMF"), (cv2.CAP_DSHOW, "DSHOW"), (cv2.CAP_ANY, "기본")):
        cap = cv2.VideoCapture(idx, api)
        if cap.isOpened():
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            ok, _ = cap.read()
            if ok:
                print(f"카메라 {idx}번 열림({name})")
                return cap
        print(f"카메라 {idx}번을 {name} 방식으로 열지 못했습니다.")
        cap.release()
    return None


def ensure_model():
    if not MODEL_PATH.exists():
        print("손 인식 모델을 내려받는 중입니다(약 8MB, 처음 한 번만)…")
        urllib.request.urlretrieve(MODEL_URL, MODEL_PATH)


# ---------------- 카메라 + 손 인식 (별도 스레드) ----------------
class Tracker(threading.Thread):
    def __init__(self, cam_index: int):
        super().__init__(daemon=True)
        self.cam_index = cam_index
        self.lock = threading.Lock()
        self.latest = (0, [], 4 / 3, None)    # (번호, 손 목록, 가로/세로 비율, 미리보기 RGB)
        self.error = None
        self.fps = 0.0
        self.running = True

    def run(self):
        try:
            self._run()
        except Exception:
            self.error = "손 인식 스레드 오류:\n" + traceback.format_exc()

    def _run(self):
        import cv2
        import mediapipe as mp
        from mediapipe.tasks.python import vision

        cap = open_camera(cv2, self.cam_index)
        if cap is None:
            self.error = (f"카메라 {self.cam_index}번을 열 수 없습니다. 다른 프로그램(Zoom, 카메라 앱 등)이 카메라를 쓰고 있는지, "
                          "Windows 설정 > 개인 정보 > 카메라에서 데스크톱 앱 접근이 켜져 있는지 확인하세요.")
            return
        print("손 인식 모델 불러오는 중…")
        opts = vision.HandLandmarkerOptions(
            base_options=mp.tasks.BaseOptions(model_asset_path=str(MODEL_PATH)),
            running_mode=vision.RunningMode.VIDEO, num_hands=2,
            min_hand_detection_confidence=0.6, min_hand_presence_confidence=0.5, min_tracking_confidence=0.5)
        seq, last_ts, t_prev = 0, -1, time.monotonic()
        with vision.HandLandmarker.create_from_options(opts) as lmk:
            print("손 인식 시작")
            while self.running:
                ok, frame = cap.read()
                if not ok:
                    time.sleep(0.01)
                    continue
                rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
                ts = max(last_ts + 1, int(time.monotonic() * 1000))
                last_ts = ts
                res = lmk.detect_for_video(mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb), ts)
                hands = [[(p.x, p.y) for p in hl] for hl in res.hand_landmarks]
                # 미리보기: 거울처럼 좌우 반전하고 손 뼈대를 그린 작은 이미지
                h, w = rgb.shape[:2]
                thumb = cv2.flip(rgb, 1)
                for hl in hands:
                    pts = [(int((1 - x) * w), int(y * h)) for x, y in hl]
                    for a, b in BONES:
                        cv2.line(thumb, pts[a], pts[b], (62, 230, 181), 3)
                thumb = cv2.resize(thumb, (256, int(256 * h / w)))
                now = time.monotonic()
                self.fps = 0.9 * self.fps + 0.1 / max(1e-3, now - t_prev)
                t_prev = now
                seq += 1
                with self.lock:
                    self.latest = (seq, hands, w / h, thumb)
        cap.release()


# ---------------- 전역 단축키 (별도 스레드) ----------------
def hotkey_thread(q: queue.Queue):
    import ctypes
    import ctypes.wintypes as wt
    user32 = ctypes.windll.user32
    MOD = 0x0001 | 0x0002 | 0x4000   # Alt | Ctrl | 반복 안 함
    keys = {1: (ord("H"), "pause"), 2: (ord("M"), "monitor"), 3: (ord("Q"), "quit")}
    for i, (vk, name) in keys.items():
        if not user32.RegisterHotKey(None, i, MOD, vk):
            print(f"단축키 Ctrl+Alt+{chr(vk)} 등록에 실패했습니다(다른 프로그램이 이미 쓰는 중일 수 있습니다).")
    msg = wt.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
        if msg.message == 0x0312 and msg.wParam in keys:   # WM_HOTKEY
            q.put(keys[msg.wParam][1])


# ---------------- 화면 위 표시(오버레이) ----------------
def build_overlays(engine, backend, tracker):
    from PyQt6.QtCore import QPointF, QRectF, Qt
    from PyQt6.QtGui import QColor, QFont, QImage, QPainter, QPen
    from PyQt6.QtWidgets import QWidget
    import win32con
    import win32gui

    ACC, WARM, HOT = QColor(62, 230, 181), QColor(255, 180, 84), QColor(255, 107, 129)

    class Overlay(QWidget):
        def __init__(self, idx, rect):
            super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                             | Qt.WindowType.Tool | Qt.WindowType.WindowTransparentForInput)
            self.idx, self.rect_ = idx, rect
            self.no_preview = False
            self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
            self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
            l, t, r, b = rect
            self.setGeometry(l, t, r - l, b - t)
            self.show()
            hwnd = int(self.winId())
            backend.exclude.add(hwnd)
            ex = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
            win32gui.SetWindowLong(hwnd, win32con.GWL_EXSTYLE, ex | win32con.WS_EX_LAYERED | win32con.WS_EX_TRANSPARENT
                                   | win32con.WS_EX_TOOLWINDOW | win32con.WS_EX_NOACTIVATE)
            # Qt 배율 계산과 상관없이 실제 픽셀 위치에 맞춘다
            win32gui.SetWindowPos(hwnd, win32con.HWND_TOPMOST, l, t, r - l, b - t, win32con.SWP_NOACTIVATE)

        def local(self, x, y):
            return QPointF(x - self.rect_[0], y - self.rect_[1])

        def lrect(self, r):
            l, t, rr, b = r
            return QRectF(l - self.rect_[0], t - self.rect_[1], rr - l, b - t)

        def paintEvent(self, _e):
            p = QPainter(self)
            try:
                self._paint(p)
            except Exception:
                log_error(f"화면 그리기(모니터 {self.idx + 1})")
            finally:
                p.end()

        def _paint(self, p):
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            e = engine
            # 커서 아래 창 테두리
            for h in e.hands:
                if h.on and h.hover:
                    p.setPen(QPen(QColor(62, 230, 181, 150), 3))
                    p.drawRect(self.lrect(h.hover))
            # 잡고 있는 창
            for g in e.grabs.values():
                l, t, w, hh = g.cur
                p.setPen(QPen(WARM if g.b is None else HOT, 4))
                p.drawRect(self.lrect((l, t, l + w, t + hh)))
                if g.b is not None:
                    pen = QPen(WARM, 2)
                    pen.setDashPattern([6, 6])
                    p.setPen(pen)
                    p.drawLine(self.local(g.a.x, g.a.y), self.local(g.b.x, g.b.y))
            # 손 커서와 자세 유지 진행 원
            for h in e.hands:
                if not h.on:
                    continue
                c = self.local(h.x, h.y)
                p.setPen(QPen(WARM if h.pinch else ACC, 3))
                p.setBrush(QColor(62, 230, 181, 40))
                r = 10 if h.pinch else 18
                p.drawEllipse(c, r, r)
                if h.prog > 0:
                    p.setPen(QPen(HOT if h.prog_kind == "fist" else QColor(255, 255, 255), 5))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawArc(QRectF(c.x() - 32, c.y() - 32, 64, 64), 90 * 16, int(-h.prog * 360 * 16))
            if self.idx == e.target or (e.cfg.span and self.idx == 0):
                self.paint_status(p)

        def paint_status(self, p):
            e, w = engine, self.width()
            f = QFont("Malgun Gothic", 11)
            f.setBold(True)
            p.setFont(f)
            n = sum(h.on for h in e.hands)
            text = "일시정지 · Ctrl+Alt+H" if e.paused else f"손 {n}개 · {tracker.fps:.0f}fps"
            box = QRectF(16, 16, 230, 34)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(14, 17, 22, 200))
            p.drawRoundedRect(box, 10, 10)
            p.setPen(HOT if e.paused else ACC)
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
            now = time.monotonic()
            if e.toast and now < e.toast[1]:
                f.setPointSize(16)
                p.setFont(f)
                tb = QRectF(w / 2 - 260, 40, 520, 56)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(14, 17, 22, 220))
                p.drawRoundedRect(tb, 14, 14)
                p.setPen(QColor(255, 255, 255))
                p.drawText(tb, Qt.AlignmentFlag.AlignCenter, e.toast[0])
            thumb = tracker.latest[3]
            if thumb is not None and not self.no_preview:
                hh, ww = thumb.shape[:2]
                img = QImage(thumb.data, ww, hh, 3 * ww, QImage.Format.Format_RGB888)
                p.setOpacity(0.85)
                p.drawImage(QRectF(w - ww - 16, self.height() - hh - 56, ww, hh), img)
                p.setOpacity(1)

    return [Overlay(i, r) for i, r in enumerate(backend.monitors())]


def main():
    ap = argparse.ArgumentParser(description="손으로 Windows 창 옮기기")
    ap.add_argument("--camera", type=int, default=0, help="카메라 번호(기본 0)")
    ap.add_argument("--dry-run", action="store_true", help="창을 실제로 움직이지 않음")
    ap.add_argument("--span", action="store_true", help="손 움직임을 모든 모니터 전체에 대응")
    ap.add_argument("--monitor", type=int, default=None, help="손이 가리킬 모니터 번호(왼쪽부터 1, 2, …)")
    ap.add_argument("--no-preview", action="store_true", help="오른쪽 아래 카메라 미리보기를 숨김")
    a = ap.parse_args()
    start_log()

    from win_backend import DryRunBackend, Win32Backend, set_dpi_awareness
    set_dpi_awareness()
    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "0")
    os.environ.setdefault("QT_LOGGING_RULES", "qt.qpa.window=false")
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication
    from engine import Config, Engine

    ensure_model()
    real = Win32Backend()
    backend = DryRunBackend(real) if a.dry_run else real
    engine = Engine(backend, Config(span=a.span))
    if a.monitor:
        engine.target = max(0, min(len(engine.mons) - 1, a.monitor - 1))
    mons = ", ".join(f"{i + 1}번 {r[2] - r[0]}x{r[3] - r[1]}" for i, r in enumerate(engine.mons))
    print(f"모니터: {mons} / 손이 가리키는 모니터: {engine.target + 1}번{' (dry-run)' if a.dry_run else ''}")
    print("단축키: Ctrl+Alt+H 일시정지, Ctrl+Alt+M 모니터 바꾸기, Ctrl+Alt+Q 종료")

    tracker = Tracker(a.camera)
    tracker.start()
    hq: queue.Queue = queue.Queue()
    threading.Thread(target=hotkey_thread, args=(hq,), daemon=True).start()

    app = QApplication(sys.argv)
    signal.signal(signal.SIGINT, signal.SIG_DFL)   # 콘솔에서 Ctrl+C로도 끝낼 수 있게
    overlays = build_overlays(engine, real, tracker)
    for o in overlays:
        o.no_preview = a.no_preview
    state = {"seq": 0}

    def tick():
        try:
            _tick()
        except Exception:
            log_error("제스처 처리")

    def _tick():
        now = time.monotonic()
        while not hq.empty():
            cmd = hq.get()
            if cmd == "quit":
                print("Ctrl+Alt+Q: 종료합니다.")
                tracker.running = False
                app.exit(0)
                return
            if cmd == "pause":
                engine.toggle_pause(now)
            if cmd == "monitor":
                engine.next_target(now)
        if tracker.error:
            print(tracker.error)
            app.exit(2)
            return
        seq, hands, aspect, _ = tracker.latest
        if seq != state["seq"]:
            state["seq"] = seq
            engine.update(hands, aspect, now)
        for o in overlays:
            o.update()

    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(33)   # 약 30fps로 판단과 화면 표시를 갱신
    sys.exit(app.exec())


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        sys.exit(1)
