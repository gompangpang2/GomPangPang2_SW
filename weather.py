"""바깥 날씨 (Open-Meteo, 키 필요 없음). 10분 캐시, 실패하면 None."""
import json
import time
import urllib.request

PLACE = {"name": "부산", "lat": 35.18, "lon": 129.08}
# WMO 날씨 코드 → (sky, 라벨). templates/dashboard.html의 SKY 표와 같다
SKY = [
    ([0], "clear", "맑음"), ([1, 2], "partly", "구름 조금"), ([3], "cloudy", "흐림"), ([45, 48], "fog", "안개"),
    ([51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82], "rain", "비"),
    ([71, 73, 75, 77, 85, 86], "snow", "눈"), ([95, 96, 99], "thunder", "천둥번개"),
]
LABELS = {sky: label for _, sky, label in SKY}
CACHE_SEC = 600

_cache = {"at": 0, "data": None}


def _fetch():
    url = (f"https://api.open-meteo.com/v1/forecast?latitude={PLACE['lat']}&longitude={PLACE['lon']}"
           "&current=temperature_2m,relative_humidity_2m,weather_code,is_day&timezone=auto")
    with urllib.request.urlopen(url, timeout=5) as r:
        c = json.load(r)["current"]
    sky, label = next(((s, l) for codes, s, l in SKY if c["weather_code"] in codes), ("cloudy", "흐림"))
    return {"sky": sky, "day": c["is_day"] == 1, "temp": round(c["temperature_2m"]),
            "hum": c["relative_humidity_2m"], "label": label, "place": PLACE["name"]}


def get_current(override_sky=None, override_day=None):
    """{sky, day, temp, hum, label, place} 또는 None. override_*는 시연용."""
    now = time.time()
    if now - _cache["at"] > CACHE_SEC:
        try:
            _cache["data"] = _fetch()
        except Exception:  # 네트워크, JSON, 키 오류 전부: 날씨 없이도 게임은 돌아가야 한다
            _cache["data"] = None
        _cache["at"] = now  # 실패해도 10분은 다시 안 두드린다
    data = _cache["data"]
    if override_sky in LABELS:
        data = dict(data or {"temp": 20, "hum": 50, "place": PLACE["name"], "day": True})
        data.update(sky=override_sky, label=LABELS[override_sky] + " (시연)")
        if override_day is not None:
            data["day"] = bool(override_day)
    return data
