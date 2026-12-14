"""가상 집 게임 규칙. 판단은 순수 함수, DB·날씨 호출은 아래쪽 얇은 함수에만."""
import os
import time

import db
import weather

# ── 상수 ──
XP_LEVELS = [0, 100, 250, 500, 1000]  # Lv1~Lv5 시작 XP
TITLE = "눅눅이 집사"
DESICCANT_CAPACITY_G = float(os.environ.get("DESICCANT_CAPACITY_G", 100))
DESICCANT_BASE_G = float(os.environ.get("DESICCANT_BASE_G", 300))  # 새 제습제 무게: 포화도는 늘 이 무게를 0%로 본다
REMOVED_G = 30          # 이보다 가벼우면 용기를 뺀 것
REPLACED_DROP_G = 30    # 마지막 무게보다 이만큼 줄면 교체
PLACED_JUMP_G = 100     # 5초 사이 이만큼 늘면 흡습이 아니라 새로 올린 것 (올리는 도중 값이 기준으로 잡히는 것 방지)
SATURATED = 0.8
DESIC_CLAIM_GAP = 86400  # 제습제 보상은 24시간에 한 번까지
VENT_TVOC_RATIO = 0.7  # 환기 성공: TVOC가 시작 때의 70% 이하
VENT_DROP = 3           # 환기 성공: 실내 습도가 이만큼 내려가면
VENT_WINDOW = 3600
VENT_MIN_INSIDE = 60
VENT_OUTSIDE_GAP = 5
DAY_OFFSET = 9 * 3600   # "하루"는 한국 날짜 기준
WET_SKIES = ("rain", "snow", "thunder", "fog")
DEMO = os.environ.get("DEMO") == "1"  # 시연: 날씨·습도 조건 없이 미션을 모두 연다 (쿨다운은 그대로)

MISSIONS = {
    "brief": {"title": "오늘의 집 상태 확인하기", "desc": "눅눅이가 알려주는 오늘 집 상태를 확인해요.",
              "action": "확인했어요", "xp": 5, "coins": 5},
    "rain_window": {"title": "실제 집의 창문 확인하기", "desc": "비가 와요. 실제 창문이 닫혀 있는지 확인하세요.",
                    "action": "실제 창문을 확인했어요", "xp": 10, "coins": 10, "cooldown": 6 * 3600},
    "ventilate": {"title": "환기하기", "desc": "바깥 공기가 더 쾌적해요. 창문을 열어 습도·공기질을 개선해요.",
                  "action": "환기 시작", "xp": 30, "coins": 30, "cooldown": 3 * 3600},
    "desiccant": {"title": "제습제 교체하기", "desc": "제습제가 거의 다 찼어요. 새 것으로 바꿔 주세요.",
                  "action": "보상 받기", "xp": 50, "coins": 50},
}
SHOP = {
    "plant": ("초록 화분", 40),
    "rug": ("보라 러그", 60),
    "lamp": ("구름 조명", 70),
    "bed": ("포근한 침대", 80),
    "shelf": ("우드 선반", 90),
    "dehumidifier": ("미니 제습기", 120),
    "bookcase": ("오크 책장", 0),
    "nightstand": ("서랍 협탁", 65),
    "sofa": ("라벤더 소파", 150),
    "art": ("산 풍경 액자", 35),
}


# ── 순수 규칙 ──
def level_of(xp):
    """(레벨, 다음 레벨 XP 또는 None)"""
    lv = sum(1 for t in XP_LEVELS if xp >= t)
    return lv, (XP_LEVELS[lv] if lv < len(XP_LEVELS) else None)


def saturation(weight, base, capacity=None):
    return min(1.0, max(0.0, (weight - base) / (capacity or DESICCANT_CAPACITY_G)))


def detect_replacement(row, weight):
    """제습제 한 줄(없으면 None)과 새 무게 → 저장할 (base, last, replaced), 무시면 None."""
    if weight < REMOVED_G:
        return None  # 용기를 뺀 것
    if row is None:
        return weight, weight, False
    if weight <= row["last_weight"] - REPLACED_DROP_G:
        return weight, weight, True
    if weight >= row["last_weight"] + PLACED_JUMP_G:
        return weight, weight, False
    return row["base_weight"], weight, False


def vent_outcome(row, inside_hum, now, inside_tvoc=None):
    """진행 중인 환기: 'done' | 'expired' | None(계속)"""
    if row is None or row["state"] != "running":
        return None
    if inside_hum is not None and inside_hum <= row["baseline"] - VENT_DROP:
        return "done"
    base_tvoc = row.get("baseline_tvoc")
    if inside_tvoc is not None and base_tvoc is not None and inside_tvoc <= base_tvoc * VENT_TVOC_RATIO:
        return "done"
    return "expired" if now - row["started_at"] > VENT_WINDOW else None


def _recent(row, now, seconds):
    return bool(row and row.get("done_at") and now - row["done_at"] < seconds)


def mission_states(now, weather_, inside, desics, rows, demo=False):
    """오늘 보여줄 미션 목록 (조건이 맞거나 진행·완료 직후인 것만)."""
    out = []

    def add(mid, state):
        m = MISSIONS[mid]
        action = m["action"] if state in ("available", "claimable") else None
        out.append({"id": mid, "title": m["title"], "desc": m["desc"], "state": state, "action": action,
                    "reward": {"xp": m["xp"], "coins": m["coins"]}})

    row = rows.get("brief")
    day = lambda t: (t + DAY_OFFSET) // 86400
    add("brief", "cooldown" if row and row.get("done_at") and day(row["done_at"]) == day(now) else "available")

    sky = weather_ and weather_["sky"]
    row = rows.get("rain_window")
    if _recent(row, now, MISSIONS["rain_window"]["cooldown"]):
        add("rain_window", "cooldown")
    elif demo or sky in ("rain", "thunder"):
        add("rain_window", "available")

    row = rows.get("ventilate")
    if row and row["state"] == "running":
        add("ventilate", "running")
    elif _recent(row, now, MISSIONS["ventilate"]["cooldown"]):
        add("ventilate", "cooldown")
    elif demo or (weather_ and inside and sky not in WET_SKIES and inside["hum"] >= VENT_MIN_INSIDE
          and weather_["hum"] is not None and weather_["hum"] < inside["hum"] - VENT_OUTSIDE_GAP):
        add("ventilate", "available")

    row = rows.get("desiccant")
    done_at = (row or {}).get("done_at") or 0
    if any(d["replaced_at"] and d["replaced_at"] > done_at for d in desics) and now - done_at >= DESIC_CLAIM_GAP:
        add("desiccant", "claimable")
    elif _recent(row, now, DESIC_CLAIM_GAP):
        add("desiccant", "cooldown")
    elif demo or any(d["saturation"] >= SATURATED for d in desics):
        add("desiccant", "available")  # 교체는 센서가 알아챈다: 버튼 없음
        out[-1]["action"] = None
    return out


def mood_line(now, missions, desics, rows):
    st = {m["id"]: m["state"] for m in missions}
    if st.get("rain_window") == "available":
        return "angry", "오늘 비 온대! 창문 열려 있으면 당장 확인해!"
    if st.get("desiccant") == "claimable":
        return "happy", "제습제를 바꿨네! 미션에서 보상을 받아 줘."
    if st.get("desiccant") == "available":
        return "worried", "제습제가 거의 다 찼어. 새 걸로 바꿔 줘!"
    if st.get("ventilate") == "running":
        return "calm", "환기 중이야. 센서에서 습도와 공기질 변화를 확인하고 있어."
    if st.get("ventilate") == "available":
        return "calm", "바깥 습도가 낮아. 환기 미션을 시작해 볼까?"
    if any(_recent(r, now, 600) for r in rows.values()):
        return "happy", "미션을 완료했어! 같이 관리해 줘서 고마워."
    if st.get("brief") == "available":
        return "calm", "오늘 옷장 상태를 같이 확인해 볼까?"
    return "calm", "지금은 괜찮아. 이대로만 유지하자."


# ── DB·날씨를 쓰는 부분 ──
def _desics(raw):
    return [{"node": d["node"], "weight": d["last_weight"], "replaced_at": d["replaced_at"],
             "saturation": round(saturation(d["last_weight"], DESICCANT_BASE_G), 2)} for d in raw]


def update_desiccant(node, weight):
    """tcp_server가 무게 있는 측정을 저장한 뒤 부른다."""
    res = detect_replacement(db.get_desiccant(node), weight)
    if res:
        db.upsert_desiccant(node, *res)


def _player(user_id):
    p = db.ensure_player(user_id)
    lv, nxt = level_of(p["xp"])
    return {"xp": p["xp"], "coins": p["coins"], "level": lv, "next_xp": nxt, "title": TITLE}


def _context(user_id, now, sky=None, day=None):
    """현재 상태를 모으고, 끝났거나 만료된 환기를 정리한다."""
    w = weather.get_current(sky, day)
    inside = db.inside_max_humidity()
    rows = db.get_missions(user_id)
    outcome = vent_outcome(rows.get("ventilate"), inside and inside["hum"], now, inside and inside["tvoc"])
    if outcome == "done" and db.finish_mission(user_id, "ventilate", now, rows["ventilate"]):
        db.add_reward(user_id, MISSIONS["ventilate"]["xp"], MISSIONS["ventilate"]["coins"])
    elif outcome == "expired":
        db.clear_mission(user_id, "ventilate")
    if outcome:
        rows = db.get_missions(user_id)
    return w, inside, _desics(db.get_desiccants()), rows


def snapshot(user_id, sky=None, day=None, now=None):
    now = int(now or time.time())
    w, inside, desics, rows = _context(user_id, now, sky, day)
    missions = mission_states(now, w, inside, desics, rows, DEMO)
    mood, line = mood_line(now, missions, desics, rows)
    player = _player(user_id)
    owned = db.furniture_list(user_id)
    if "bookcase" not in owned:
        try:
            db.purchase_furniture(user_id, "bookcase", 0, None)
        except ValueError:
            pass  # A room with no available space can still be opened and edited.
        owned = db.furniture_list(user_id)
    return {
        "player": player, "weather": w, "sensor_source": "device",
        "inside": inside, "desiccants": desics, "missions": missions, "mood": mood, "line": line,
        "window_closed": any(m["id"] == "rain_window" and m["state"] == "cooldown" for m in missions),
        "furniture": {"owned": owned, "placements": db.furniture_placements(user_id) if owned else {},
                      "shop": [{"id": k, "name": n, "price": p, "owned": k in owned}
                                               for k, (n, p) in SHOP.items()]},
    }


def do_mission(user_id, mid, now=None, sky=None, day=None):
    """(ok, 메시지, 보상 또는 None)"""
    now = int(now or time.time())
    w, inside, desics, rows = _context(user_id, now, sky, day)
    m = next((m for m in mission_states(now, w, inside, desics, rows, DEMO) if m["id"] == mid), None)
    if not m or m["state"] not in ("available", "claimable") or not m["action"]:
        return False, {"cooldown": "지금은 다시 할 수 없어요.", "running": "이미 진행 중이에요."}.get(
            m and m["state"], "지금은 할 수 없는 미션이에요."), None
    if mid == "ventilate":
        db.set_mission(user_id, mid, "running", now, None, inside["hum"], inside["tvoc"])
        return True, "창문을 열어 주세요. 1시간 안에 습도가 3%p 내려가거나 공기질이 좋아지면 완료돼요.", None
    if not db.finish_mission(user_id, mid, now, rows.get(mid)):
        return False, "이미 처리됐어요.", None  # 동시에 온 다른 요청이 먼저 완료함
    db.add_reward(user_id, m["reward"]["xp"], m["reward"]["coins"])
    return True, "완료! 보상을 받았어요.", m["reward"]


def buy(user_id, item, position=None):
    """(ok, 메시지)"""
    if item not in SHOP:
        return False, "없는 물건이에요."
    name, price = SHOP[item]
    db.ensure_player(user_id)
    result = db.purchase_furniture(user_id, item, price, position)
    if result == "owned":
        return False, f"{name}은(는) 이미 있어요."
    if result == "insufficient":
        return False, "코인이 모자라요."
    return True, f"{name}을(를) 샀어요!"


def player_info(user_id):
    return _player(user_id)
