"""HX711 로드셀 앰프 읽기. DHT11과 같은 Blinka(digitalio)로 직접 읽어서 추가 라이브러리가 필요 없다.
채널 A, 게인 128 고정.
"""
import statistics
import time


def to_signed24(v):
    """HX711의 24비트 2의 보수 값을 정수로."""
    return v - (1 << 24) if v & 0x800000 else v


def to_grams(raw, offset, scale):
    """보정값으로 원시값 → 그램. offset = 빈 저울 값, scale = 1g당 원시값."""
    return (raw - offset) / scale


class HX711:
    def __init__(self, dt_pin, sck_pin):
        import digitalio  # 라즈베리파이에서만 있는 모듈이라 여기서 불러온다

        self.dt = digitalio.DigitalInOut(dt_pin)
        self.dt.direction = digitalio.Direction.INPUT
        self.sck = digitalio.DigitalInOut(sck_pin)
        self.sck.direction = digitalio.Direction.OUTPUT
        self.sck.value = False

    def read_raw(self, timeout=1.0):
        end = time.monotonic() + timeout
        while self.dt.value:  # DT가 LOW가 되면 측정값 준비 완료
            if time.monotonic() > end:
                raise RuntimeError("HX711 응답 없음 (DT·SCK 배선과 전원 확인)")
            time.sleep(0.001)
        # shortcut: 파이썬으로 클럭을 직접 쳐서 SCK가 60µs 넘게 HIGH면 값이 튈 수 있음, 값이 자주 튀면 C 기반 라이브러리로 교체
        v = 0
        for _ in range(24):
            self.sck.value = True
            v = (v << 1) | int(self.dt.value)
            self.sck.value = False
        self.sck.value = True   # 25번째 펄스: 다음 측정도 채널 A·게인 128
        self.sck.value = False
        return to_signed24(v)

    def read_median(self, n=9):
        """튀는 값을 줄이려고 여러 번 읽어 중앙값."""
        return statistics.median(self.read_raw() for _ in range(n))
