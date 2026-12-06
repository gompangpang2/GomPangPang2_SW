#!/usr/bin/env python3
"""DB나 센서 없이 곰팡팡이 UI를 확인하는 로컬 미리보기 서버."""

from __future__ import annotations

import json
import mimetypes
import os
import re
import time
from threading import Lock
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import weather
from furniture_layout import default_position, parse_placements, validate_layout


ROOT = Path(__file__).resolve().parent
TEMPLATES = ROOT / "templates"
STATIC = ROOT / "static"
PORT = 8088


def load_local_env() -> None:
    """git에서 제외된 .env만 읽어 로컬 미리보기에도 서버 설정을 적용한다."""
    target = ROOT / ".env"
    if not target.is_file():
        return
    for raw in target.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


load_local_env()

PLAYER = {"level": 1, "title": "초보 집사", "xp": 0, "next_xp": 100, "coins": 0}
OWNED = {"bookcase"}
PLACEMENTS = {}
STATE_LOCK = Lock()
MISSIONS = [
    {
        "id": "brief",
        "title": "오늘의 환경 확인",
        "desc": "날씨와 옷장 환경을 확인해 주세요.",
        "reward": {"xp": 5, "coins": 5},
        "state": "available",
        "action": "확인하기",
    },
    {
        "id": "ventilate",
        "title": "환기하기",
        "desc": "창문을 열어 실제 방도 함께 환기해 주세요.",
        "reward": {"xp": 30, "coins": 30},
        "state": "available",
        "action": "시작하기",
    },
    {
        "id": "desiccant",
        "title": "제습제 상태 확인",
        "desc": "옷장 속 제습제가 가득 찼는지 살펴보세요.",
        "reward": {"xp": 40, "coins": 40},
        "state": "available",
        "action": "확인하기",
    },
]
SHOP = [
    ("plant", "화분", 40),
    ("bed", "포근한 침대", 80),
    ("dehumidifier", "제습기", 120),
    ("rug", "라운드 러그", 60),
    ("lamp", "무드등", 50),
    ("shelf", "우드 선반", 90),
    ("bookcase", "오크 책장", 0),
    ("nightstand", "서랍 협탁", 65),
    ("sofa", "라벤더 소파", 150),
    ("art", "산 풍경 액자", 35),
]


URLS = {
    "index": "/",
    "login": "/login",
    "signup": "/signup",
    "dashboard": "/dashboard",
    "history": "/history",
    "logout": "/logout",
    "api_latest": "/api/latest",
    "api_history": "/api/history",
    "api_weather": "/api/weather",
}


def _url_for(match: re.Match[str]) -> str:
    endpoint = match.group(1) or match.group(2)
    filename = match.group(3) or match.group(4)
    if endpoint == "static" and filename:
        return f"/static/{filename}"
    return URLS.get(endpoint, f"/{endpoint}")


def substitute_urls(source: str) -> str:
    pattern = re.compile(
        r"\{\{\s*url_for\((?:'([^']+)'|\"([^\"]+)\")(?:,\s*filename=(?:'([^']+)'|\"([^\"]+)\"))?\)\s*\}\}"
    )
    return pattern.sub(_url_for, source)


def block(source: str, name: str) -> str:
    match = re.search(rf"\{{%\s*block\s+{name}\s*%\}}(.*?)\{{%\s*endblock\s*%\}}", source, re.S)
    return match.group(1).strip() if match else ""


def expand_includes(source: str) -> str:
    """로컬 미리보기에서도 Jinja include 컴포넌트를 실제 마크업으로 펼친다."""
    pattern = re.compile(r"\{%\s*include\s+['\"]([^'\"]+)['\"]\s*%\}")

    def replace(match: re.Match[str]) -> str:
        target = (TEMPLATES / match.group(1)).resolve()
        if TEMPLATES.resolve() not in target.parents or not target.is_file():
            return ""
        return expand_includes(target.read_text(encoding="utf-8"))

    return pattern.sub(replace, source)


def render_standalone(name: str) -> str:
    source = (TEMPLATES / name).read_text(encoding="utf-8")
    source = substitute_urls(source)
    source = re.sub(r"\{%\s*with\s+messages.*?\{%\s*endwith\s*%\}", "", source, flags=re.S)
    source = source.replace("{{ username or '' }}", "")
    source = re.sub(r"\{%.*?%\}", "", source, flags=re.S)
    source = re.sub(r"\{\{.*?\}\}", "", source, flags=re.S)
    return source


def render_auth(name: str) -> str:
    """base_auth.html을 합쳐 Flask 없이도 인증 화면을 그대로 미리 본다."""
    page = (TEMPLATES / name).read_text(encoding="utf-8")
    base = (TEMPLATES / "base_auth.html").read_text(encoding="utf-8")
    title = block(page, "title")
    form = block(page, "form")
    script = block(page, "script")
    base = re.sub(r"\{%\s*block\s+title\s*%\}.*?\{%\s*endblock\s*%\}", title, base, flags=re.S)
    base = re.sub(r"\{%\s*block\s+form\s*%\}.*?\{%\s*endblock\s*%\}", form, base, flags=re.S)
    base = re.sub(r"\{%\s*block\s+script\s*%\}.*?\{%\s*endblock\s*%\}", script, base, flags=re.S)
    base = re.sub(r"\{%\s*with\s+messages.*?\{%\s*endwith\s*%\}", "", base, flags=re.S)
    base = base.replace("{{ username or '' }}", "")
    base = substitute_urls(base)
    base = re.sub(r"\{%.*?%\}", "", base, flags=re.S)
    base = re.sub(r"\{\{.*?\}\}", "", base, flags=re.S)
    return base


def render_app(name: str, active: str) -> str:
    page = expand_includes((TEMPLATES / name).read_text(encoding="utf-8"))
    base = (TEMPLATES / "base_app.html").read_text(encoding="utf-8")
    title = block(page, "title")
    page_class = block(page, "page_class")
    content = block(page, "content")
    script = block(page, "script")
    base = re.sub(r"\{%\s*block\s+title\s*%\}.*?\{%\s*endblock\s*%\}", title, base, flags=re.S)
    base = re.sub(r"\{%\s*block\s+page_class\s*%\}.*?\{%\s*endblock\s*%\}", page_class, base, flags=re.S)
    base = re.sub(r"\{%\s*block\s+content\s*%\}.*?\{%\s*endblock\s*%\}", content, base, flags=re.S)
    base = re.sub(r"\{%\s*block\s+script\s*%\}.*?\{%\s*endblock\s*%\}", script, base, flags=re.S)
    base = re.sub(
        r"\{%\s*if\s+active\s*==\s*'([^']+)'\s*%\}(.*?)\{%\s*endif\s*%\}",
        lambda m: m.group(2) if m.group(1) == active else "",
        base,
        flags=re.S,
    )
    base = base.replace("{{ session.username }}", "로컬 집사")
    base = substitute_urls(base)
    base = re.sub(r"\{%.*?%\}", "", base, flags=re.S)
    base = re.sub(r"\{\{.*?\}\}", "", base, flags=re.S)
    return base


def game_snapshot() -> dict:
    available = next((m for m in MISSIONS if m["state"] == "available"), None)
    return {
        "player": PLAYER,
        # 실제 서비스와 같은 기상청 단기예보 모듈을 사용한다. 인증키가 없거나
        # 호출에 실패하면 None을 보내 UI가 임의 날씨를 표시하지 않게 한다.
        "weather": weather.get_current(),
        "inside": {"temp": 19.0, "hum": 78.0, "tvoc": 242.0},
        "desiccants": [{"node": "옷장 센서", "weight": 168.0, "saturation": 0.84, "replaced_at": None}],
        "sensor_source": "demo",
        "mood": "calm" if available else "happy",
        "line": f"다음 미션은 ‘{available['title']}’이야!" if available else "오늘의 미션을 모두 완료했어!",
        "missions": MISSIONS,
        "furniture": {
            "owned": sorted(OWNED),
            "placements": PLACEMENTS.copy(),
            "shop": [
                {"id": item_id, "name": name, "price": price, "owned": item_id in OWNED}
                for item_id, name, price in SHOP
            ],
        },
    }


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt: str, *args: object) -> None:
        print(f"[local-ui] {self.address_string()} - {fmt % args}")

    def send_bytes(self, body: bytes, content_type: str, status: int = 200, cache: str = "no-store") -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.end_headers()
        self.wfile.write(body)

    def html(self, source: str, status: int = 200) -> None:
        self.send_bytes(source.encode("utf-8"), "text/html; charset=utf-8", status)

    def json(self, data: object, status: int = 200) -> None:
        self.send_bytes(json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", status)

    def redirect(self, target: str) -> None:
        self.send_response(HTTPStatus.SEE_OTHER)
        self.send_header("Location", target)
        self.end_headers()

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        path = parsed.path
        if path.startswith("/static/"):
            relative = path.removeprefix("/static/")
            target = (STATIC / relative).resolve()
            if STATIC.resolve() not in target.parents or not target.is_file():
                self.send_error(404)
                return
            content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
            self.send_bytes(target.read_bytes(), content_type, cache="public, max-age=604800, immutable")
            return
        if path == "/":
            self.html(render_standalone("landing.html"))
        elif path == "/login":
            self.html(render_standalone("login.html"))
        elif path == "/signup":
            self.html(render_standalone("signup.html"))
        elif path == "/dashboard":
            self.html(render_app("dashboard.html", "dashboard"))
        elif path == "/history":
            self.html(render_app("history.html", "history"))
        elif path == "/api/latest":
            self.json([{"node": "옷장 센서", "temp": 19.0, "hum": 78.0, "weight": 168.0, "tvoc": 242.0, "ts": int(time.time())}])
        elif path == "/api/game":
            self.json(game_snapshot())
        elif path == "/api/weather":
            data = weather.refresh_current()
            self.json(data if data is not None else {"error": "기상청 정보를 불러오지 못했어요."}, 200 if data is not None else 503)
        elif path == "/api/ranking":
            self.json({"entries": [], "preview": True})
        elif path in {"/api/history", "/api/wardrobe"}:
            now = int(time.time())
            kind = parse_qs(parsed.query).get("range", ["24h"])[0]
            step = {"1h": 150, "7d": 25200}.get(kind, 3600)
            times = [now - (23 - i) * step for i in range(24)]
            values = [64, 65, 66, 67, 68, 70, 72, 75, 78, 80, 79, 76, 73, 70, 69, 68, 68, 69, 72, 74, 76, 77, 78, 78]
            data = {"times": times, "series": [{"node": "옷장 센서", "hum": values}]}
            if path == "/api/wardrobe":
                data.update(reading={"temp": 19.0, "hum": 78.0, "ts": now}, source="demo")
            self.json(data)
        else:
            self.send_error(404)

    def do_POST(self) -> None:  # noqa: N802
        path = urlparse(self.path).path
        length = int(self.headers.get("Content-Length", "0") or 0)
        with STATE_LOCK:
            self.post_game(path, length)

    def post_game(self, path: str, length: int) -> None:
        if path == "/api/furniture/placements":
            if length > 4096:
                self.json({"ok": False, "message": "배치 데이터가 너무 커요."}, 413)
                return
            try:
                placements = parse_placements(json.loads(self.rfile.read(length)))
            except ValueError:
                self.json({"ok": False, "message": "가구 위치가 올바르지 않아요."}, 400)
                return
            if not placements.keys() <= OWNED:
                self.json({"ok": False, "message": "구매한 가구만 배치할 수 있어요."}, 403)
                return
            try:
                validate_layout(OWNED, PLACEMENTS, placements)
            except ValueError as exc:
                self.json({"ok": False, "message": str(exc)}, 409)
                return
            PLACEMENTS.update(placements)
            self.json({"ok": True})
            return
        if length > 4096:
            self.json({"ok": False, "message": "요청 데이터가 너무 커요."}, 413)
            return
        body = self.rfile.read(length) if length else b""
        if path in {"/login", "/signup"}:
            self.redirect("/dashboard")
            return
        if path == "/logout":
            self.redirect("/")
            return
        if path.startswith("/api/missions/"):
            mission_id = path.rsplit("/", 1)[-1]
            mission = next((m for m in MISSIONS if m["id"] == mission_id), None)
            if not mission:
                self.json({"ok": False, "message": "없는 미션이에요."}, 404)
                return
            if mission["state"] == "cooldown":
                self.json({"ok": False, "message": "이미 완료한 미션이에요."}, 400)
                return
            mission["state"] = "cooldown"
            mission["action"] = None
            PLAYER["xp"] += mission["reward"]["xp"]
            PLAYER["coins"] += mission["reward"]["coins"]
            self.json({"ok": True, "message": f"{mission['title']} 완료! 보상을 받았어요.", "reward": mission["reward"], "player": PLAYER})
            return
        if path.startswith("/api/shop/"):
            item_id = path.rsplit("/", 1)[-1]
            item = next((item for item in SHOP if item[0] == item_id), None)
            if not item:
                self.json({"ok": False, "message": "없는 가구예요."}, 404)
                return
            position = None
            if self.headers.get_content_type() == "application/json":
                try:
                    position = parse_placements({item_id: json.loads(body)})[item_id]
                except ValueError:
                    self.json({"ok": False, "message": "가구 위치가 올바르지 않아요."}, 400)
                    return
            if item_id in OWNED:
                self.json({"ok": False, "message": "이미 가지고 있는 가구예요."}, 400)
                return
            if PLAYER["coins"] < item[2]:
                self.json({"ok": False, "message": "코인이 부족해요."}, 400)
                return
            try:
                if position is None:
                    position = default_position(item_id, OWNED, PLACEMENTS)
                else:
                    validate_layout(OWNED, PLACEMENTS, {item_id: position})
            except ValueError as exc:
                self.json({"ok": False, "message": str(exc)}, 409)
                return
            PLAYER["coins"] -= item[2]
            OWNED.add(item_id)
            if position is not None:
                PLACEMENTS[item_id] = position
            self.json({"ok": True, "message": f"{item[1]} 구매 완료!", "player": PLAYER, "owned": sorted(OWNED), "position": position})
            return
        self.send_error(404)


if __name__ == "__main__":
    server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    print(f"곰팡팡이 로컬 UI → http://127.0.0.1:{PORT}")
    print("종료: Ctrl+C")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n로컬 UI를 종료했어요.")
