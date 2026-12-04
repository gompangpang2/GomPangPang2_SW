"""네트워크 호출 없이 기상청 응답 변환 규칙을 확인한다."""
from datetime import datetime
from zoneinfo import ZoneInfo

import weather


KST = ZoneInfo("Asia/Seoul")
items = []
for category, value in {"TMP": "18", "REH": "74", "POP": "80", "WSD": "2.5", "SKY": "4", "PTY": "1"}.items():
    items.append({"fcstDate": "20261130", "fcstTime": "1700", "category": category, "fcstValue": value})

payload = {
    "response": {
        "header": {"resultCode": "00", "resultMsg": "NORMAL_SERVICE"},
        "body": {"items": {"item": items}},
    }
}
result = weather.parse_forecast(payload, datetime(2026, 11, 30, 17, 7, tzinfo=KST))
assert result["temp"] == 18
assert result["hum"] == 74
assert result["sky"] == "rain"
assert result["label"] == "비"

base = weather.latest_base(datetime(2026, 11, 30, 1, 5, tzinfo=KST))
assert base.strftime("%Y%m%d%H%M") == "202611292300"
print("weather tests passed")
