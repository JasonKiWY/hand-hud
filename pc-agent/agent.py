"""hand-hud PC 에이전트

휴대폰(remote.html)에서 보낸 손 제스처 명령을 받아 이 PC의 마우스와 키보드 입력으로 바꿉니다.

사용법
    pip install -r requirements.txt
    python agent.py            # 실제로 마우스·키보드를 움직임
    python agent.py --dry-run  # 움직이지 않고 받은 명령만 출력(테스트용)

동작 방식
    - 127.0.0.1(이 PC 안)에서만 접속을 받습니다. 같은 와이파이의 다른 기기도 직접 접속할 수 없습니다.
    - 브라우저에 연결 화면(pc.html)을 띄우고, 그 화면이 휴대폰과 P2P로 연결된 뒤 명령을 이 프로그램으로 넘깁니다.
    - 정해진 명령(마우스 이동·클릭·스크롤, 아래 KEYS의 키)만 실행합니다. 임의의 글자 입력이나 프로그램 실행은 하지 않습니다.
    - 비상 정지: 실제 마우스를 화면 모서리로 밀면 pyautogui의 안전장치가 걸려 원격 입력이 멈춥니다.
"""
import argparse
import asyncio
import json
import pathlib
import webbrowser

from aiohttp import WSMsgType, web

HERE = pathlib.Path(__file__).resolve().parent
KEYS = {
    "right", "left", "up", "down", "space", "f5", "esc", "b", "f", "k", "j", "l",
    "pageup", "pagedown", "playpause", "volumeup", "volumedown", "volumemute",
    "nexttrack", "prevtrack",
}


class Controller:
    def __init__(self, dry_run: bool):
        self.dry = dry_run
        self.pressed = False
        if dry_run:
            self.pg = None
            self.w, self.h = 1920, 1080
        else:
            import pyautogui

            pyautogui.PAUSE = 0
            pyautogui.FAILSAFE = True
            self.pg = pyautogui
            self.w, self.h = pyautogui.size()

    def _call(self, name, *args, **kw):
        if self.dry:
            if name != "moveTo":  # 이동은 너무 많아서 출력하지 않음
                print(f"[dry-run] {name} {args} {kw}")
            return
        getattr(self.pg, name)(*args, **kw)

    def handle(self, m: dict):
        t = m.get("t")
        if t == "move":
            x = min(max(float(m.get("x", 0)), 0.0), 1.0)
            y = min(max(float(m.get("y", 0)), 0.0), 1.0)
            # 모서리(0,0)에 닿으면 안전장치가 걸리므로 가장자리 5px은 비운다
            self._call("moveTo", int(5 + x * (self.w - 10)), int(5 + y * (self.h - 10)))
        elif t == "down":
            self.pressed = True
            self._call("mouseDown")
        elif t == "up":
            self.pressed = False
            self._call("mouseUp")
        elif t == "click":
            self._call("click", button="right" if m.get("b") == "right" else "left")
        elif t == "scroll":
            n = int(min(max(int(m.get("n", 0)), -1200), 1200))
            if n:
                self._call("scroll", n)
        elif t == "key":
            k = str(m.get("k", ""))
            if k in KEYS:
                self._call("press", k)
            else:
                print(f"허용되지 않은 키를 무시했습니다: {k!r}")

    def release(self):
        if self.pressed:
            self.pressed = False
            self._call("mouseUp")


def make_app(ctl: Controller, port: int) -> web.Application:
    allowed = {f"http://127.0.0.1:{port}", f"http://localhost:{port}"}

    async def index(_req):
        return web.FileResponse(HERE / "pc.html")

    async def ws_handler(req):
        if req.headers.get("Origin", "") not in allowed:
            return web.Response(status=403, text="forbidden")
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(req)
        print("연결 화면이 에이전트에 연결되었습니다.")
        await ws.send_json({"t": "agent", "w": ctl.w, "h": ctl.h, "dry": ctl.dry})
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    ctl.handle(json.loads(msg.data))
                except Exception as e:  # FailSafeException 포함
                    name = type(e).__name__
                    print(f"명령 처리 중 오류: {name}: {e}")
                    await ws.send_json({"t": "failsafe" if "FailSafe" in name else "error", "e": str(e)})
        finally:
            ctl.release()  # 드래그 도중 끊겨도 마우스 버튼이 눌린 채로 남지 않게 한다
            print("연결 화면과의 연결이 끊어졌습니다.")
        return ws

    app = web.Application()
    app.router.add_get("/", index)
    app.router.add_get("/ws", ws_handler)
    return app


def main():
    ap = argparse.ArgumentParser(description="hand-hud PC 에이전트")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--dry-run", action="store_true", help="입력을 실행하지 않고 출력만 합니다")
    ap.add_argument("--no-browser", action="store_true", help="연결 화면을 자동으로 열지 않습니다")
    a = ap.parse_args()

    ctl = Controller(a.dry_run)
    url = f"http://127.0.0.1:{a.port}/"
    app = make_app(ctl, a.port)

    async def on_start(_app):
        print(f"에이전트 시작: {url}  (화면 {ctl.w}x{ctl.h}{', dry-run' if ctl.dry else ''})")
        print("브라우저의 연결 화면에 표시된 6자리 코드를 휴대폰에 입력하세요. 종료는 Ctrl+C.")
        if not a.no_browser:
            asyncio.get_running_loop().call_later(0.8, webbrowser.open, url)

    app.on_startup.append(on_start)
    web.run_app(app, host="127.0.0.1", port=a.port, print=None)


if __name__ == "__main__":
    main()
