"""HX711 로드셀 앰프 읽기. lgpio(Blinka가 이미 설치함)로 직접 읽어서 추가 라이브러리가 필요 없다.
채널 A, 게인 128 고정.
"""
import gc
import statistics
import time


def to_signed24(v):
    """HX711의 24비트 2의 보수 값을 정수로."""
    return v - (1 << 24) if v & 0x800000 else v


def to_grams(raw, offset, scale):
    """보정값으로 원시값 → 그램. offset = 빈 저울 값, scale = 1g당 원시값."""
    return (raw - offset) / scale


class HX711:
    def __init__(self, dt_pin, sck_pin, chip=0):
        # Blinka(digitalio)는 핀 한 번 바꾸는 데 수십 µs라 SCK가 60µs를 넘기면 HX711이 절전에 들어가
        # -1·8388607 같은 값이 나온다. lgpio로 직접 쳐서 몇 µs로 줄인다. chip 0 = 라즈베리파이 4
        import lgpio  # 라즈베리파이에서만 있는 모듈이라 여기서 불러온다

        self.io = lgpio
        self.h = lgpio.gpiochip_open(chip)
        self.dt, self.sck = getattr(dt_pin, "id", dt_pin), getattr(sck_pin, "id", sck_pin)  # board.D5 → 5
        lgpio.gpio_claim_input(self.h, self.dt)
        lgpio.gpio_claim_output(self.h, self.sck, 0)

    def read_raw(self, timeout=1.0):
        io, h, dt, sck = self.io, self.h, self.dt, self.sck
        end = time.monotonic() + timeout
        while io.gpio_read(h, dt):  # DT가 LOW가 되면 측정값 준비 완료
            if time.monotonic() > end:
                raise RuntimeError("HX711 응답 없음 (DT·SCK 배선과 전원 확인)")
            time.sleep(0.001)
        # SCK HIGH 구간을 쓰기 두 번 사이로만 줄인다: 데이터는 다음 상승까지 유지돼 내린 뒤 읽어도 되고,
        # LOW로 오래 멈추는 건 HX711에 문제가 없다. 그 사이 GC가 끼어들지 않게 잠깐 끈다.
        # shortcut: 그래도 OS가 HIGH 순간에 멈추면 가끔 튐 → read_median이 거른다, 심하면 C 기반으로 교체
        gc_on = gc.isenabled()
        gc.disable()
        try:
            v = 0
            for _ in range(24):
                io.gpio_write(h, sck, 1)
                io.gpio_write(h, sck, 0)
                v = (v << 1) | io.gpio_read(h, dt)
            io.gpio_write(h, sck, 1)   # 25번째 펄스: 다음 측정도 채널 A·게인 128
            io.gpio_write(h, sck, 0)
        finally:
            if gc_on:
                gc.enable()
        return to_signed24(v)

    def read_median(self, n=9):
        """튀는 값을 줄이려고 여러 번 읽어 중앙값. -1(24비트 전부 1 = 읽다가 절전에 들어감)은 버린다."""
        vals = [v for v in (self.read_raw() for _ in range(n)) if v != -1]
        if not vals:
            raise RuntimeError("HX711 값이 모두 튀었어요 (배선·전원 확인)")
        return statistics.median(vals)
