"""기상청 단기예보. 인증키는 서버 환경변수에서만 읽고 10분 캐시한다."""
import json
import os
import threading
import time
from datetime import datetime, timedelta
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
ENDPOINT = "https://apis.data.go.kr/1360000/VilageFcstInfoService_2.0/getVilageFcst"
ISSUE_HOURS = (2, 5, 8, 11, 14, 17, 20, 23)
LABELS = {"clear": "맑음", "partly": "구름 많음", "cloudy": "흐림", "rain": "비", "snow": "눈"}
CACHE_SEC = 600
_cache = {"at": 0.0, "data": None}
_refresh_lock = threading.Lock()
_refreshing = False


def latest_base(now=None):
    """자료 생성 지연 20분을 고려한 최근 발표시각."""
    cutoff = (now or datetime.now(KST)) - timedelta(minutes=20)
    for days_back in (0, 1):
        day = (cutoff - timedelta(days=days_back)).date()
        for hour in reversed(ISSUE_HOURS):
            candidate = datetime.combine(day, datetime.min.time(), KST).replace(hour=hour)
            if candidate <= cutoff:
                return candidate
    raise ValueError("발표시각 계산 실패")


def _number(value):
    try:
        number = float(value)
        return int(number) if number.is_integer() else number
    except (TypeError, ValueError):
        return None


def parse_forecast(payload, now=None):
    """기상청 응답 → 게임이 쓰는 {sky, day, temp, hum, label, place}."""
    now = now or datetime.now(KST)
    response = payload.get("response", {})
    if str(response.get("header", {}).get("resultCode")) != "00":
        raise ValueError(response.get("header", {}).get("resultMsg") or "기상청 응답 오류")
    groups = {}
    for item in response.get("body", {}).get("items", {}).get("item", []):
        try:
            at = datetime.strptime(
                str(item["fcstDate"]) + str(item["fcstTime"]).zfill(4), "%Y%m%d%H%M"
            ).replace(tzinfo=KST)
        except (KeyError, ValueError):
            continue
        groups.setdefault(at, {})[item.get("category")] = item.get("fcstValue")
    if not groups:
        raise ValueError("예보 데이터 없음")

    values = groups[min(groups, key=lambda at: abs((at - now).total_seconds()))]
    pty = int(_number(values.get("PTY")) or 0)
    sky_code = int(_number(values.get("SKY")) or 1)
    if pty in (1, 4, 5):
        sky, label = "rain", {1: "비", 4: "소나기", 5: "빗방울"}[pty]
    elif pty in (2, 6):
        sky, label = "snow", "비 또는 눈"
    elif pty in (3, 7):
        sky, label = "snow", "눈"
    else:
        sky, label = {1: ("clear", "맑음"), 3: ("partly", "구름 많음"), 4: ("cloudy", "흐림")}.get(
            sky_code, ("cloudy", "흐림")
        )
    return {
        "sky": sky,
        "day": 6 <= now.hour < 18,
        "temp": _number(values.get("TMP")),
        "hum": _number(values.get("REH")),
        "label": label,
        "place": os.environ.get("KMA_PLACE", "부산"),
        "source": "기상청 단기예보",
    }


def _fetch():
    key = os.environ.get("KMA_SERVICE_KEY", "").strip()
    if not key:
        raise ValueError("KMA_SERVICE_KEY 없음")
    base = latest_base()
    params = {
        "ServiceKey": key, "pageNo": 1, "numOfRows": 1000, "dataType": "JSON",
        "base_date": base.strftime("%Y%m%d"), "base_time": base.strftime("%H00"),
        "nx": int(os.environ.get("KMA_NX", 98)), "ny": int(os.environ.get("KMA_NY", 76)),
    }
    request = Request(f"{ENDPOINT}?{urlencode(params)}", headers={"User-Agent": "GomPangPang/1.0"})
    # 날씨 장애가 게임 화면 전체를 붙잡지 않도록 짧게 실패하고 캐시를 사용한다.
    with urlopen(request, timeout=3) as response:
        return parse_forecast(json.load(response))


def _apply_override(data, override_sky=None, override_day=None):
    if override_sky in LABELS:
        data = dict(data or {"temp": 20, "hum": 50, "place": os.environ.get("KMA_PLACE", "부산"), "day": True})
        data.update(sky=override_sky, label=LABELS[override_sky] + " (시연)")
        if override_day is not None:
            data["day"] = bool(override_day)
    return data


def refresh_current(override_sky=None, override_day=None):
    """기상청을 즉시 갱신한다. 실패하면 마지막 성공 캐시를 그대로 반환한다."""
    now = time.time()
    if now - _cache["at"] <= CACHE_SEC and _cache["data"] is not None:
        return _apply_override(_cache["data"], override_sky, override_day)
    with _refresh_lock:
        if time.time() - _cache["at"] > CACHE_SEC or _cache["data"] is None:
            try:
                _cache["data"] = _fetch()
            except Exception:
                # 일시 장애 때 기존 정상 값을 지우지 않는다.
                pass
            _cache["at"] = time.time()
    return _apply_override(_cache["data"], override_sky, override_day)


def _refresh_in_background():
    global _refreshing
    try:
        refresh_current()
    finally:
        _refreshing = False


def get_current(override_sky=None, override_day=None):
    """캐시를 즉시 반환하고, 오래됐으면 백그라운드에서 기상청을 갱신한다."""
    global _refreshing
    if time.time() - _cache["at"] > CACHE_SEC and not _refreshing:
        _refreshing = True
        threading.Thread(target=_refresh_in_background, name="kma-weather", daemon=True).start()
    return _apply_override(_cache["data"], override_sky, override_day)
