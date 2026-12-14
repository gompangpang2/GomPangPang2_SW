"""가상 집 게임 규칙과 API 확인. DB·날씨는 메모리 가짜.
실행: python3 test_game.py
"""
import app as appmod
import db
import game
import tcp_server
import weather

# ── 순수 규칙 ──
assert [game.level_of(x)[0] for x in (0, 99, 100, 249, 250, 499, 500, 999, 1000, 5000)] == [1, 1, 2, 2, 3, 3, 4, 4, 5, 5]
assert game.level_of(270) == (3, 500) and game.level_of(1000) == (5, None)
assert game.saturation(500, 100, 200) == 1 and game.saturation(50, 100, 200) == 0 and game.saturation(200, 100, 200) == 0.5

row = {"base_weight": 300, "last_weight": 400}
assert game.detect_replacement(None, 320) == (320, 320, False)           # 처음: 기준 설정
assert game.detect_replacement(row, 10) is None                          # 용기 뺌: 무시
assert game.detect_replacement(row, 371) == (300, 371, False)            # 30g 미만 감소: 교체 아님
assert game.detect_replacement(row, 370) == (370, 370, True)             # 30g 감소: 교체
assert game.detect_replacement(row, 450) == (300, 450, False)
assert game.detect_replacement({"base_weight": 40, "last_weight": 40}, 300) == (300, 300, False)  # 올리는 도중 40g이 기준이 됐어도 바로잡음

# ── 가짜 DB ──
T = 1_800_000_000  # 한국 시간 오전 9시 근처가 아니어도 상관없는 임의 시각
state = {}


def reset():
    state.update(players={}, missions={}, desics={}, furniture={}, placements={}, humidity=[], tvoc=None, weather=None, rewards=[])


def ep(uid):
    return state["players"].setdefault(uid, {"xp": 0, "coins": 0})


db.ensure_player = lambda u: dict(ep(u))
db.add_reward = lambda u, xp, c: (ep(u).update(xp=ep(u)["xp"] + xp, coins=ep(u)["coins"] + c))
db.get_missions = lambda u: {k[1]: dict(v) for k, v in state["missions"].items() if k[0] == u}
db.set_mission = lambda u, m, s, st=None, d=None, b=None, bt=None: state["missions"].__setitem__(
    (u, m), {"state": s, "started_at": st, "done_at": d, "baseline": b, "baseline_tvoc": bt})
db.clear_mission = lambda u, m: state["missions"].pop((u, m), None)


def finish(u, m, now, prev):
    """진짜 SQL과 같은 compare-and-set: 읽은 뒤 바뀌었으면 실패"""
    cur = state["missions"].get((u, m))
    pick = lambda r: r and (r["state"], r.get("done_at"))
    if pick(cur) != pick(prev):
        return False
    row = dict(cur or {"started_at": now, "baseline": None, "baseline_tvoc": None})
    row.update(state="done", done_at=now)
    state["missions"][(u, m)] = row
    return True


db.finish_mission = finish
db.get_desiccants = lambda: [dict(v, node=k) for k, v in sorted(state["desics"].items())]
db.get_desiccant = lambda n: ({"node": n, **state["desics"][n]} if n in state["desics"] else None)
def upsert(n, b, l, r):
    old = state["desics"].get(n, {})
    state["desics"][n] = {"base_weight": b, "last_weight": l, "replaced_at": T if r else old.get("replaced_at")}
db.upsert_desiccant = upsert
db.furniture_placements = lambda u: state["placements"].get(u, {})


def save_layout(uid, positions):
    if not positions.keys() <= state["furniture"].get(uid, set()):
        return False
    state["placements"].setdefault(uid, {}).update(positions)
    return True


db.save_furniture_placements = save_layout
db.furniture_list = lambda u: sorted(state["furniture"].get(u, set()))
def purchase(u, i, price, position):
    owned = state["furniture"].setdefault(u, set())
    if i in owned:
        return "owned"
    if ep(u)["coins"] < price:
        return "insufficient"
    ep(u)["coins"] -= price
    owned.add(i)
    if position is not None:
        save_layout(u, {i: position})
    return "purchased"


db.purchase_furniture = purchase
db.inside_max_humidity = lambda: state["humidity"] and {"hum": state["humidity"][0], "node": "closet1", "tvoc": state["tvoc"]} or None
weather.get_current = lambda sky=None, day=None: (dict(state["weather"], sky=sky) if sky and state["weather"] else state["weather"])


def W(sky, hum=50):
    state["weather"] = {"sky": sky, "day": True, "temp": 17, "hum": hum, "label": sky, "place": "부산"}


def ids(now=T, uid=1):
    return {m["id"]: m["state"] for m in game.snapshot(uid, now=now)["missions"]}


# ── tcp_server → 제습제 갱신, 실패해도 저장은 유지 ──
reset()
game.update_desiccant("closet1", 320)
game.update_desiccant("closet1", 5)
assert state["desics"]["closet1"]["base_weight"] == 320 and state["desics"]["closet1"]["last_weight"] == 320
game.update_desiccant("closet1", 280)
assert state["desics"]["closet1"]["replaced_at"] == T and state["desics"]["closet1"]["base_weight"] == 280

# ── 미션 조건 ──
reset(); W("clear", 50)
assert ids() == {"brief": "available"}                                    # 맑음, 실내 정보 없음
W("rain")
assert ids() == {"brief": "available", "rain_window": "available"}
W("thunder")
assert "rain_window" in ids()
W("snow")
assert "rain_window" not in ids()
state["weather"] = None
assert ids() == {"brief": "available"}                                    # 날씨 실패해도 동작

# 환기 조건: 맑음 + 바깥 < 실내-5 + 실내 >= 60
W("clear", 50); state["humidity"] = [74]
assert ids()["ventilate"] == "available"
state["humidity"] = [58]; assert "ventilate" not in ids()                 # 실내 60 미만
state["humidity"] = [74]; W("clear", 70); assert "ventilate" not in ids()  # 차이 5 미만
W("clear", 68); assert "ventilate" in ids()
W("fog", 40); assert "ventilate" not in ids()
W("rain", 40); assert "ventilate" not in ids()

# 제습제 조건
reset(); W("clear")
state["desics"]["a"] = {"base_weight": 300, "last_weight": 350, "replaced_at": None}   # 0.5
assert "desiccant" not in ids()
state["desics"]["a"]["last_weight"] = 380                                              # 0.8
snap = game.snapshot(1, now=T)
d = next(m for m in snap["missions"] if m["id"] == "desiccant")
assert d["state"] == "available" and d["action"] is None and snap["mood"] == "worried"
ok, msg, _ = game.do_mission(1, "desiccant", T)
assert not ok

# 교체 후 보상은 한 번만
state["desics"]["a"] = {"base_weight": 250, "last_weight": 250, "replaced_at": T - 10}
assert ids()["desiccant"] == "claimable"
ok, msg, rew = game.do_mission(1, "desiccant", T)
assert ok and rew == {"xp": 50, "coins": 50} and ep(1) == {"xp": 50, "coins": 50}
assert not game.do_mission(1, "desiccant", T + 1)[0] and ep(1)["xp"] == 50
assert ids(T + 100)["desiccant"] == "cooldown"
state["desics"]["a"]["replaced_at"] = T + 200                                          # 다음 교체
assert ids(T + 300)["desiccant"] != "claimable"     # 24시간 안의 교체로는 보상 반복 불가 (가짜 교체 방지)
assert ids(T + 86400)["desiccant"] == "claimable"

# 동시에 온 두 요청: 둘 다 같은 상태를 읽어도 보상은 한 번만
reset(); W("clear")
stale = db.get_missions(1).get("brief")
assert db.finish_mission(1, "brief", T, stale) is True
assert db.finish_mission(1, "brief", T, stale) is False

# brief: 하루 한 번 (한국 날짜 기준), 다음 날 다시
reset(); W("clear")
assert game.do_mission(1, "brief", T)[0] and ep(1) == {"xp": 5, "coins": 5}
assert not game.do_mission(1, "brief", T + 60)[0] and ep(1)["xp"] == 5
assert ids(T + 60)["brief"] == "cooldown"
assert ids(T + 86400)["brief"] == "available"

# rain_window: 6시간 대기, window_closed
reset(); W("rain")
assert game.do_mission(1, "rain_window", T)[0] and ep(1) == {"xp": 10, "coins": 10}
assert game.snapshot(1, now=T + 60)["window_closed"] is True
assert not game.do_mission(1, "rain_window", T + 5 * 3600)[0]
assert game.do_mission(1, "rain_window", T + 6 * 3600 + 1)[0]
reset(); W("clear"); assert not game.do_mission(1, "rain_window", T)[0]    # 조건 안 맞음

# ventilate: 시작 → 3 하락 자동 완료
reset(); W("clear", 50); state["humidity"] = [74]
assert game.do_mission(1, "ventilate", T)[0] and ids(T + 10)["ventilate"] == "running"
assert not game.do_mission(1, "ventilate", T + 10)[0]
state["humidity"] = [72]; assert ids(T + 600)["ventilate"] == "running" and ep(1)["xp"] == 0
state["humidity"] = [71]; assert ids(T + 1200)["ventilate"] == "cooldown"
assert ep(1) == {"xp": 30, "coins": 30}
assert ids(T + 1300)["ventilate"] == "cooldown" and ep(1)["xp"] == 30       # 두 번 안 줌
assert game.snapshot(1, now=T + 1300)["mood"] == "happy"
assert ids(T + 1200 + 3 * 3600 + 1).get("ventilate") == "available"

# ventilate: TVOC가 70% 이하로 떨어지면 자동 완료 (기준 TVOC가 없으면 습도로만)
reset(); W("clear", 50); state["humidity"] = [74]; state["tvoc"] = 400
game.do_mission(1, "ventilate", T)
state["tvoc"] = 281; assert ids(T + 60)["ventilate"] == "running"
state["tvoc"] = 280; assert ids(T + 120)["ventilate"] == "cooldown" and ep(1)["xp"] == 30
reset(); W("clear", 50); state["humidity"] = [74]; state["tvoc"] = None
game.do_mission(1, "ventilate", T)
state["tvoc"] = 10; assert ids(T + 60)["ventilate"] == "running"      # 시작 때 TVOC 없으면 TVOC로 판단 안 함
reset(); W("clear", 50); state["humidity"] = [74]; state["tvoc"] = 400
game.do_mission(1, "ventilate", T)
state["tvoc"] = None; assert ids(T + 60)["ventilate"] == "running"    # 지금 TVOC 없음

# ventilate: 60분 지나면 만료 → 다시 available
reset(); W("clear", 50); state["humidity"] = [74]
game.do_mission(1, "ventilate", T)
assert ids(T + 3600)["ventilate"] == "running"
assert ids(T + 3601)["ventilate"] == "available" and ep(1)["xp"] == 0

# 비 오면 angry
reset(); W("rain")
s = game.snapshot(1, now=T); assert s["mood"] == "angry" and "비" in s["line"]
reset(); W("clear"); assert game.snapshot(1, now=T)["mood"] == "calm"

# ── 상점 ──
reset(); ep(1)["coins"] = 100
assert game.buy(1, "nope")[0] is False
assert game.buy(1, "dehumidifier") == (False, "코인이 모자라요.") and ep(1)["coins"] == 100 and not state["furniture"].get(1)
assert game.buy(1, "bed")[0] and ep(1)["coins"] == 20 and state["furniture"][1] == {"bed"}
assert game.buy(1, "bed")[0] is False and ep(1)["coins"] == 20
assert game.buy(1, "plant")[0] is False and ep(1)["coins"] == 20

# ── API ──
c = appmod.app.test_client()
assert c.get("/api/game").status_code == 302
assert c.post("/api/missions/brief").status_code == 302
assert c.post("/api/shop/bed").status_code == 302
with c.session_transaction() as sess:
    sess["user_id"], sess["username"] = 1, "mold"

reset(); W("rain", 86); state["humidity"] = [74]
j = c.get("/api/game").get_json()
assert set(j) == {"player", "weather", "sensor_source", "inside", "desiccants", "missions", "mood", "line", "window_closed", "furniture"}
assert set(j["player"]) == {"xp", "coins", "level", "next_xp", "title"}
assert set(j["furniture"]) == {"owned", "placements", "shop"} and set(j["furniture"]["shop"][0]) == {"id", "name", "price", "owned"}
assert set(j["missions"][0]) == {"id", "title", "desc", "state", "action", "reward"}
assert j["inside"] == {"hum": 74, "node": "closet1", "tvoc": None}
assert [s["id"] for s in j["furniture"]["shop"]] == ["plant", "rug", "lamp", "bed", "shelf", "dehumidifier", "bookcase", "nightstand", "sofa", "art"]

assert c.post("/api/missions/bogus").status_code == 400
r = c.post("/api/missions/brief"); jr = r.get_json()
assert r.status_code == 200 and jr["ok"] and jr["reward"] == {"xp": 5, "coins": 5} and jr["player"]["coins"] == 5
r = c.post("/api/missions/brief"); assert r.status_code == 400 and r.get_json()["ok"] is False
assert c.post("/api/shop/bogus").status_code == 400
r = c.post("/api/shop/bed"); assert r.status_code == 400 and r.get_json()["player"]["coins"] == 5
ep(1)["coins"] = 500
assert c.post("/api/shop/bed", json={"x": 94, "floor": 23}).status_code == 400
assert ep(1)["coins"] == 500
r = c.post("/api/shop/bed", json={"x": 42.25, "floor": 12.5}); jr = r.get_json()
assert jr["position"] == {"x": 42.25, "floor": 12.5}
assert c.get("/api/game").get_json()["furniture"]["placements"] == {"bed": jr["position"]}
assert r.status_code == 200 and jr["owned"] == ["bed", "bookcase"] and jr["player"]["coins"] == 420
assert c.post("/api/shop/bed").status_code == 400

layout_url = "/api/furniture/placements"
assert c.post(layout_url, json={"bed": {"x": 94, "floor": 20}}).status_code == 400
assert c.post(layout_url, json={"plant": {"x": 50, "floor": 20}}).status_code == 403
assert c.post(layout_url, json={"bed": {"x": 50.456, "floor": 20}}).status_code == 200
assert c.get("/api/game").get_json()["furniture"]["placements"] == {"bed": {"x": 50.46, "floor": 20}}

# 시연 ?sky=는 DEMO=1일 때만
import os
state["weather"] = {"sky": "clear", "day": True, "temp": 17, "hum": 50, "label": "맑음", "place": "부산"}
os.environ.pop("DEMO", None)
assert c.get("/api/game?sky=rain").get_json()["weather"]["sky"] == "clear"
os.environ["DEMO"] = "1"
assert c.get("/api/game?sky=rain").get_json()["weather"]["sky"] == "rain"
os.environ.pop("DEMO")

# DB 장애면 JSON 503
def boom(*a):
    raise RuntimeError("db down")
db.ensure_player = boom
r = c.get("/api/game"); assert r.status_code == 503 and r.get_json()["error"]
assert c.post("/api/shop/plant").status_code == 503

# ── tcp_server: 제습제 갱신이 터져도 측정 저장은 OK ──
import socket, threading
saved = []
tcp_server.db.save_measurement = lambda *a: saved.append(a)
game.update_desiccant = boom
srv = tcp_server.make_server(port=0)
threading.Thread(target=srv.serve_forever, daemon=True).start()
with socket.create_connection(srv.server_address) as s:
    f = s.makefile("rwb")
    f.write(b'{"node":"closet1","temp":24,"hum":60,"weight":300}\n'); f.flush()
    assert f.readline().strip() == b"OK"
srv.shutdown()
assert len(saved) == 1

# 테이블이 없으면 그 이유를 알려 준다
import pymysql, app as appmod2
assert "schema.sql" in appmod2._db_message(pymysql.err.ProgrammingError(1146, "Table 'gompang.players' doesn't exist"))
assert appmod2._db_message(pymysql.err.OperationalError(2003, "x")) == "DB에 연결할 수 없어요."

print("all game tests passed")

# 시연 모드: 조건 없이 모든 미션이 열린다
_demo = game.mission_states(T, None, None, [], {}, demo=True)
assert {m["id"] for m in _demo} == {"brief", "rain_window", "ventilate", "desiccant"}
