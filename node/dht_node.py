"""센서 노드: DHT11(온습도) + HX711 로드셀(제습제 무게) + SGP30(TVOC)을 읽어 서버로 보낸다 (라즈베리파이).

설치: pip install adafruit-circuitpython-dht   (+ sudo apt install libgpiod2)
실행: SERVER_HOST=192.168.0.10 NODE_NAME=closet1 python3 dht_node.py
SGP30(I2C, SDA 3번·SCL 5번 핀, 주소 0x58): pip install adafruit-circuitpython-sgp30
  확인: sudo i2cdetect -y 1 (58이 보여야 함). 없거나 SGP30=0이면 tvoc 없이 동작, 켠 뒤 15초는 안 보냄
로드셀 보정(처음 한 번): python3 dht_node.py calibrate  → 나온 HX711_OFFSET, HX711_SCALE을 환경변수로
  보정값이 없으면 무게는 보내지 않는다 (엉터리 값 저장 방지)

프로토콜은 tcp_server.py 상단 참고: 한 줄에 JSON 하나 보내고 OK / ERR 응답을 받는다.
"""
import json
import os
import socket
import sys
import time

import adafruit_dht
import board

SERVER = (os.environ.get("SERVER_HOST", "127.0.0.1"), int(os.environ.get("SERVER_PORT", 9000)))
NODE = os.environ.get("NODE_NAME", "closet1")
INTERVAL = float(os.environ.get("INTERVAL", 5))
PIN = getattr(board, os.environ.get("DHT_PIN", "D4"))  # GPIO4

sensor = adafruit_dht.DHT11(PIN)

# 로드셀: DT=GPIO5(29번 핀), SCK=GPIO6(31번 핀) 기본
HX_DT = getattr(board, os.environ.get("HX711_DT", "D5"))
HX_SCK = getattr(board, os.environ.get("HX711_SCK", "D6"))
HX_OFFSET = os.environ.get("HX711_OFFSET")
HX_SCALE = os.environ.get("HX711_SCALE")
scale = None
if HX_OFFSET and HX_SCALE:
    from hx711 import HX711, to_grams

    scale = HX711(HX_DT, HX_SCK)

# SGP30: 없어도 노드는 돌아가야 해서 실패하면 tvoc만 빼고 계속한다
sgp = None
SGP_WARMUP = 15  # 켠 직후 값이 불안정한 시간(초)
sgp_ready_at = 0
if os.environ.get("SGP30") != "0":
    try:
        import adafruit_sgp30

        sgp = adafruit_sgp30.Adafruit_SGP30(board.I2C())
        sgp.iaq_init()
        sgp_ready_at = time.time() + SGP_WARMUP
    except Exception as e:
        print(f"SGP30 초기화 실패, TVOC 없이 계속: {e}")


def read_tvoc():
    if sgp is None or time.time() < sgp_ready_at:
        return None
    try:
        return sgp.TVOC
    except Exception as e:
        print(f"SGP30 읽기 실패: {e}")
        return None


def read_weight():
    if scale is None:
        return None
    try:
        return round(to_grams(scale.read_median(), float(HX_OFFSET), float(HX_SCALE)), 1)
    except RuntimeError as e:
        print(f"로드셀 읽기 실패: {e}")
        return None


def calibrate():
    from hx711 import HX711

    hx = HX711(HX_DT, HX_SCK)
    input("1) 저울판을 비우고 Enter... ")
    offset = hx.read_median(15)
    grams = float(input("2) 무게를 아는 물건을 올리고 그 무게(g)를 입력: "))
    raw = hx.read_median(15)
    if grams <= 0 or raw == offset:
        sys.exit("값이 변하지 않았어요. 배선과 물건을 확인하고 다시 해 주세요.")
    print("\n아래 두 줄을 .env에 넣거나 실행할 때 붙이세요:")
    print(f"HX711_OFFSET={offset}")
    print(f"HX711_SCALE={(raw - offset) / grams:.4f}")


def read_dht():
    # DHT11은 읽기 실패가 잦아서 몇 번 다시 시도한다
    for _ in range(5):
        try:
            t, h = sensor.temperature, sensor.humidity
            if t is not None and h:  # 첫 읽기에 가끔 나오는 습도 0은 버린다
                return t, h
        except RuntimeError:
            pass
        time.sleep(2)
    return None


def main():
    while True:
        try:
            with socket.create_connection(SERVER, timeout=10) as sock:
                f = sock.makefile("rwb")
                print(f"서버 연결됨: {SERVER}")
                while True:
                    reading = read_dht()
                    if reading:
                        t, h = reading
                        msg = {"node": NODE, "temp": t, "hum": h}
                        if os.environ.get("NODE_TOKEN"):
                            msg["token"] = os.environ["NODE_TOKEN"]
                        w = read_weight()
                        if w is not None:
                            msg["weight"] = w
                        v = read_tvoc()
                        if v is not None:
                            msg["tvoc"] = v
                        f.write((json.dumps(msg) + "\n").encode())
                        f.flush()
                        reply = f.readline().decode().strip()
                        print(f"{t}°C {h}%" + (f" {w}g" if w is not None else "") + (f" {v}ppb" if v is not None else "") + f" -> {reply}")
                        if not reply:
                            raise ConnectionError("서버가 연결을 끊음")
                    time.sleep(INTERVAL)
        except (OSError, ConnectionError) as e:
            print(f"연결 실패: {e} - 5초 뒤 다시 연결")
            time.sleep(5)


if __name__ == "__main__":
    calibrate() if sys.argv[1:] == ["calibrate"] else main()
