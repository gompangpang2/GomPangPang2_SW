"""TCP 수신 → 저장 → /api/latest 흐름 확인. DB는 메모리 가짜.
실행: python3 test_sensor.py
"""
import socket
import threading

import app as appmod
import tcp_server

rows = []


def fake_save(node, temperature, humidity, weight=None, tvoc=None):
    rows.append({"node": node, "temperature": temperature, "humidity": humidity, "weight": weight, "tvoc": tvoc, "ts": 1_800_000_000})


def fake_latest():
    last = {}
    for r in rows:
        last[r["node"]] = r
    return [last[k] for k in sorted(last)]


tcp_server.db.save_measurement = fake_save
appmod.db.latest_measurements = fake_latest

# parse_line
assert tcp_server.parse_line('{"node":"closet1","temp":24,"hum":62}') == ("closet1", 24.0, 62.0, None, None)
assert tcp_server.parse_line('{"node":"closet1","temp":24,"hum":62,"weight":312.5}')[3] == 312.5
assert tcp_server.parse_line('{"node":"c","temp":24,"hum":62,"tvoc":120}')[4] == 120.0
assert tcp_server.parse_line('{"node":"c","temp":24,"hum":62,"tvoc":0}')[4] == 0.0
assert tcp_server.parse_line('{"node":"c","temp":24,"hum":62,"tvoc":60000}')[4] == 60000.0
assert tcp_server.parse_line('{"node":"c","temp":24,"hum":62,"weight":-3}')[3] == -3.0  # 영점 잡음 허용
for bad, why in [("hello", "json"), ("[1]", "json"), ('{"temp":1,"hum":1}', "node"),
                 ('{"node":"a b","temp":1,"hum":1}', "node"), ('{"node":"a","temp":"x","hum":1}', "temp/hum"),
                 ('{"node":"a","temp":20,"hum":150}', "range"), ('{"node":"a","temp":NaN,"hum":50}', "range"),
                 ('{"node":"a","temp":20,"hum":50,"weight":"x"}', "weight"), ('{"node":"a","temp":20,"hum":50,"weight":-500}', "weight"),
                 ('{"node":"a","temp":20,"hum":50,"weight":NaN}', "weight"),
                 ('{"node":"a","temp":20,"hum":50,"tvoc":"x"}', "tvoc"), ('{"node":"a","temp":20,"hum":50,"tvoc":-1}', "tvoc"),
                 ('{"node":"a","temp":20,"hum":50,"tvoc":60001}', "tvoc"), ('{"node":"a","temp":20,"hum":50,"tvoc":NaN}', "tvoc")]:
    try:
        tcp_server.parse_line(bad)
        raise AssertionError(f"통과하면 안 됨: {bad}")
    except ValueError as e:
        assert str(e) == why, (bad, e)

# 진짜 TCP 서버에 붙어서 보내기
srv = tcp_server.make_server(port=0)
threading.Thread(target=srv.serve_forever, daemon=True).start()
with socket.create_connection(srv.server_address) as s:
    f = s.makefile("rwb")
    for line in [b'{"node":"closet1","temp":24.5,"hum":61}\n', b'oops\n', b'{"node":"shoe","temp":20,"hum":70}\n',
                 b'{"node":"closet1","temp":25,"hum":63,"weight":310,"tvoc":150}\n']:
        f.write(line); f.flush()
    replies = [f.readline().strip() for _ in range(4)]
assert replies == [b"OK", b"ERR json", b"OK", b"OK"], replies
srv.shutdown()
assert len(rows) == 3

# API: 로그인 전엔 막힘, 로그인 후 노드별 최신값
c = appmod.app.test_client()
assert c.get("/api/latest").status_code == 302
with c.session_transaction() as sess:
    sess["user_id"], sess["username"] = 1, "mold"
data = c.get("/api/latest").get_json()
assert data == [
    {"node": "closet1", "temp": 25.0, "hum": 63.0, "weight": 310.0, "tvoc": 150.0, "ts": 1_800_000_000},
    {"node": "shoe", "temp": 20.0, "hum": 70.0, "weight": None, "tvoc": None, "ts": 1_800_000_000},
], data

# 습도 기록: 1시간 = 60초 구간 60개, 빈 구간은 null, 범위 밖 구간은 버림
now = 1_800_000_000
last = now // 60
appmod.db.humidity_history = lambda sec, step: (now, [
    {"node": "closet1", "b": last, "hum": 62.04},
    {"node": "closet1", "b": last - 2, "hum": 60},
    {"node": "shoe", "b": last - 59, "hum": 71},
    {"node": "shoe", "b": last - 60, "hum": 99},  # 1시간보다 오래됨
])
h = c.get("/api/history?range=1h").get_json()
assert len(h["times"]) == 60 and h["times"][-1] == last * 60
s1, s2 = h["series"]
assert s1["node"] == "closet1" and s1["hum"][-1] == 62.0 and s1["hum"][-2] is None and s1["hum"][-3] == 60
assert s2["node"] == "shoe" and s2["hum"][0] == 71 and 99 not in s2["hum"]
assert len(c.get("/api/history?range=bogus").get_json()["times"]) == 96  # 기본 24시간 / 15분

# 페이지: 현재 상태와 습도 기록이 각각 따로, 메뉴에 현재 위치 표시
page = c.get("/dashboard").get_data(as_text=True)
assert 'id="wardrobe-chart"' in page and 'id="ranking-view"' in page
hist = c.get("/history").get_data(as_text=True)
assert "hum-chart" in hist and 'href="/history" aria-current="page"' in " ".join(hist.split())
c2 = appmod.app.test_client()
assert c2.get("/history").headers["Location"].endswith("/login")  # 로그인 필요

# DB 장애면 503
def boom():
    raise RuntimeError("db down")
appmod.db.latest_measurements = boom
assert c.get("/api/latest").status_code == 503

# HX711: 가짜 핀으로 비트 읽기 순서와 부호 확인
import sys, types
sys.path.insert(0, "node")
fake = types.SimpleNamespace(Direction=types.SimpleNamespace(INPUT=0, OUTPUT=1))
class Pin:
    def __init__(self, name): self.name, self.value, self.direction = name, False, None
bits = [int(b) for b in format((-1000) & 0xFFFFFF, "024b")]  # -1000을 24비트로
class DT(Pin):
    @property
    def value(self): return bits[min(sck.rises - 1, 23)] if sck.rises else 0
    @value.setter
    def value(self, v): pass
class SCK(Pin):
    rises = 0
    @property
    def value(self): return self._v
    @value.setter
    def value(self, v):
        if v and not getattr(self, "_v", False): SCK.rises += 1
        self._v = v
sck = SCK("sck")
fake.DigitalInOut = lambda pin: DT("dt") if pin == "DT" else sck
sys.modules["digitalio"] = fake
import hx711
hx = hx711.HX711("DT", "SCK")
assert hx.read_raw() == -1000 and SCK.rises == 25, (SCK.rises)
assert hx711.to_signed24(0x7FFFFF) == 8388607 and hx711.to_signed24(0x800000) == -8388608
assert hx711.to_grams(84000 + 420 * 250, 84000, 420) == 250

# 노드 토큰: 정해져 있으면 맞는 토큰만 통과
assert tcp_server.parse_line('{"node":"a","temp":20,"hum":50,"token":"s3cret"}', "s3cret")[0] == "a"
for bad in ['{"node":"a","temp":20,"hum":50}', '{"node":"a","temp":20,"hum":50,"token":"nope"}']:
    try:
        tcp_server.parse_line(bad, "s3cret"); raise AssertionError("토큰 없이 통과하면 안 됨")
    except ValueError as e:
        assert str(e) == "auth"

print("all sensor tests passed")
