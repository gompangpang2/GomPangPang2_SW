"""노드 → 서버 TCP 수신기.

프로토콜: 한 줄(\n)에 JSON 하나
  보냄: {"node": "closet1", "temp": 24.0, "hum": 62.0, "weight": 312.5, "tvoc": 120}
  (weight는 선택, 단위 g / tvoc은 선택, 단위 ppb, 0~60000)
  응답: OK            저장됨
        ERR <이유>    형식이 틀려 버림
연결은 계속 유지하고 여러 줄을 보내도 된다. 노드마다 스레드 하나.
"""
import hmac
import json
import os
import re
import socketserver

import db
import game

NODE_RE = re.compile(r"^[A-Za-z0-9_-]{1,30}$")
# shortcut: 같은 네트워크면 평문 토큰을 엿볼 수 있음, 학교망 밖에 열 거면 TLS나 HMAC 서명으로 교체
NODE_TOKEN = os.environ.get("NODE_TOKEN") or None


def parse_line(line, token=None):
    """한 줄을 (node, temp, hum, weight, tvoc)로. weight, tvoc은 없으면 None. 틀리면 ValueError."""
    try:
        msg = json.loads(line)
    except json.JSONDecodeError:
        raise ValueError("json")
    if not isinstance(msg, dict):
        raise ValueError("json")
    # NODE_TOKEN이 정해져 있으면 토큰이 맞는 노드만 받는다 (가짜 센서값으로 미션 보상 조작 방지)
    if token is not None and not hmac.compare_digest(str(msg.get("token", "")).encode(), token.encode()):
        raise ValueError("auth")

    node = msg.get("node")
    if not isinstance(node, str) or not NODE_RE.match(node):
        raise ValueError("node")

    try:
        temp, hum = float(msg["temp"]), float(msg["hum"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("temp/hum")
    # DHT11 측정 범위 밖이면 센서 오류로 보고 버린다 (NaN도 여기서 걸림)
    if not (-40 <= temp <= 80) or not (0 <= hum <= 100):
        raise ValueError("range")

    weight = msg.get("weight")
    if weight is not None:
        try:
            weight = float(weight)
        except (TypeError, ValueError):
            raise ValueError("weight")
        # 영점 근처 잡음으로 살짝 음수가 나올 수 있어 -100g까지 허용 (NaN도 여기서 걸림)
        if not (-100 <= weight <= 20000):
            raise ValueError("weight")

    tvoc = msg.get("tvoc")
    if tvoc is not None:
        try:
            tvoc = float(tvoc)
        except (TypeError, ValueError):
            raise ValueError("tvoc")
        if not (0 <= tvoc <= 60000):  # SGP30 측정 범위 (NaN도 여기서 걸림)
            raise ValueError("tvoc")
    return node, temp, hum, weight, tvoc


class NodeHandler(socketserver.StreamRequestHandler):
    def handle(self):
        peer = self.client_address[0]
        print(f"[tcp] 연결: {peer}")
        for raw in self.rfile:
            line = raw.decode("utf-8", "replace").strip()
            if not line:
                continue
            try:
                parsed = parse_line(line, NODE_TOKEN)
                db.save_measurement(*parsed)
                if parsed[3] is not None:
                    try:
                        game.update_desiccant(parsed[0], parsed[3])
                    except Exception as e:  # 게임 쪽 실패가 측정 저장을 막으면 안 된다
                        print(f"[tcp] 제습제 갱신 실패: {e}")
                self.wfile.write(b"OK\n")
            except ValueError as e:
                self.wfile.write(f"ERR {e}\n".encode())
            except Exception as e:  # DB 장애 등: 노드에 알리고 연결은 유지
                print(f"[tcp] 저장 실패: {e}")
                self.wfile.write(b"ERR server\n")
        print(f"[tcp] 연결 끊김: {peer}")


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_server(port=None):
    return Server(("0.0.0.0", port if port is not None else int(os.environ.get("TCP_PORT", 9000))), NodeHandler)


if __name__ == "__main__":
    with make_server() as srv:
        print(f"[tcp] {srv.server_address[1]}번 포트에서 노드 기다리는 중")
        srv.serve_forever()
