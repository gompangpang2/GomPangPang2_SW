# GomPangPang2_SW

곰팡이 방지 시스템 웹 서버입니다. Flask와 MySQL(라즈베리파이에서는 MariaDB)을 씁니다.

## 맥에서 UI만 바로 확인하기

DB와 센서 서버가 없어도 랜딩, 로그인, 회원가입, 메인 화면과 게임 UI를 확인할 수 있습니다.

```bash
./start-local.sh
```

브라우저에서 `http://127.0.0.1:8088`을 여세요. HTML 파일을 Finder에서 직접 열면 Jinja 문법과 CSS가 처리되지 않으므로 반드시 위 주소로 접속해야 합니다. 로컬 모드의 날씨·센서·미션·상점 값은 화면 확인용 시연 데이터이며, 실제 서버 실행 방식은 아래 설명을 따릅니다.

## 맥에서 실제 계정으로 로그인하기

1. 맥에서 이 프로젝트 전용 MySQL 데이터베이스를 준비하고 관리자 계정으로 `schema.sql`을 적용합니다. 앱에는 `gompang` 데이터베이스에 접근할 전용 계정을 사용합니다.
2. `requirements.txt`의 패키지를 설치한 환경에서 아래 명령을 실행하기 전에 `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`를 환경변수로 설정합니다. MySQL 8의 기본 인증을 사용한다면 `PyMySQL[rsa]`도 설치합니다. 서버를 재시작해도 로그인 세션을 유지하려면 로컬 환경에 고정된 `SECRET_KEY`를 설정합니다.

```bash
python -m flask --app app run --host 127.0.0.1 --port 8088
```

브라우저에서 `http://127.0.0.1:8088/login`을 엽니다. 같은 포트를 쓰는 UI 미리보기 서버가 실행 중이면 먼저 종료합니다. 이 실행 방식에는 센서 TCP 수신기가 포함되지 않습니다.

### 라즈베리파이의 기존 데이터 가져오기

1. 기존 DB에 접속해 계정(`users`), XP·코인(`players`), 미션(`missions`), 가구(`furniture`)를 데이터 전용 덤프로 백업합니다. 필요하면 가구 배치(`furniture_placements`), 센서 기록(`measurements`), 제습제 상태(`desiccants`)도 원본에 해당 테이블이 있는 경우 함께 가져옵니다.
2. 원본과 대상의 열 구성을 비교하고 대상 테이블이 비어 있는지 확인한 뒤 가져옵니다. `mysqldump`를 사용할 때는 `--single-transaction --no-create-info --complete-insert --skip-triggers --skip-add-locks --skip-disable-keys` 옵션으로 테이블 구조를 유지하고 열 이름을 명시합니다. 사용자 ID는 계정과 게임 기록의 연결에 사용되므로 그대로 유지합니다. 대상에 기존 데이터가 있으면 가져오기 전에 ID와 아이디 충돌을 확인합니다.
3. 양쪽 테이블의 행 수를 비교하고 기존 아이디와 비밀번호로 로그인해 진행 기록을 확인합니다. 백업에는 비밀번호 해시와 센서 기록이 포함되므로 로컬에 보관합니다.

## 라즈베리파이에서 실행하기

### 1. 코드와 패키지

```bash
git clone https://github.com/gompangpang2/GomPangPang2_SW.git
cd GomPangPang2_SW
sudo apt install -y mariadb-server python3-flask python3-pymysql
```

### 2. DB 만들기

먼저 테이블을 만듭니다.

```bash
sudo mysql < schema.sql
```

그다음 앱이 쓸 DB 계정을 만듭니다. 비밀번호는 원하는 값으로 바꾸세요.

```bash
sudo mysql -e "CREATE USER IF NOT EXISTS 'gompang'@'localhost' IDENTIFIED BY '비밀번호'; GRANT ALL ON gompang.* TO 'gompang'@'localhost';"
```

### 3. 서버 한 번에 켜기 (추천)

```bash
./start.sh
```

이 명령 하나로 DB 컨테이너(`my-db-server`), 웹 서버(5001번), DHT 센서 노드가 모두 켜집니다. tmux 안에서 실행되므로 SSH가 끊겨도 계속 동작합니다.

- 화면 보기: `tmux attach -t gompang` (빠져나오기: `Ctrl+B`를 누른 뒤 `D`)
- 끄기: `./start.sh stop`
- 센서 없이 웹만 켜기: `NODE=0 ./start.sh`
- 처음 한 번 설치: `sudo apt install -y tmux`

DB 비밀번호는 실행할 때 물어봅니다. 매번 입력하기 번거로우면 프로젝트 폴더에 `.env` 파일을 만들어 두면 됩니다. 이 파일은 `.gitignore`에 들어 있어 GitHub에 올라가지 않습니다.

```
DB_PASSWORD=실제비밀번호
SECRET_KEY=아무_긴_문자열
KMA_SERVICE_KEY=공공데이터포털_일반_인증키
```

기상청 인증키는 Flask 서버에서만 사용하며 브라우저에는 보내지 않습니다. 기본 예보 위치는 부산시청 부근 격자 `(98, 76)`이고 `KMA_PLACE`, `KMA_NX`, `KMA_NY`로 바꿀 수 있습니다. 나머지 설정은 `.env.example`을 참고하세요.

### 3-1. 직접 실행하기

```bash
export DB_PASSWORD='비밀번호'
export SECRET_KEY="$(python3 -c 'import secrets;print(secrets.token_hex(32))')"
python3 app.py
```

웹은 5000번, 노드 TCP 수신은 9000번 포트로 함께 뜹니다. 같은 와이파이에 있는 기기에서 `http://<파이 IP>:5000` 으로 접속합니다. 파이 IP는 `hostname -I`로 확인합니다.

### 환경변수

| 이름 | 기본값 | 설명 |
| --- | --- | --- |
| `DB_HOST` | `localhost` | DB 주소 |
| `DB_PORT` | `3306` | DB 포트 |
| `DB_USER` | `gompang` | DB 계정 |
| `DB_PASSWORD` | (없음) | DB 비밀번호 |
| `DB_NAME` | `gompang` | DB 이름 |
| `PORT` | `5000` | 웹 포트 |
| `TCP_PORT` | `9000` | 노드가 접속할 TCP 포트 |
| `SECRET_KEY` | 실행마다 랜덤 | 로그인 세션 암호화 키. 고정하지 않으면 서버를 재시작할 때 로그인이 풀립니다. |
| `KMA_SERVICE_KEY` | (없음) | 공공데이터포털 기상청 단기예보 일반 인증키 |
| `KMA_PLACE` | `부산` | 화면에 표시할 지역명 |
| `KMA_NX` | `98` | 기상청 격자 X(기본: 부산시청 부근) |
| `KMA_NY` | `76` | 기상청 격자 Y(기본: 부산시청 부근) |

## 노드 ↔ 서버 프로토콜

노드는 서버의 9000번 포트에 TCP로 접속하고, 한 줄에 JSON 하나씩 보냅니다. 줄 끝은 `\n`입니다.

```
{"node": "closet1", "temp": 24.0, "hum": 62.0}
```

| 필드 | 형식 |
| --- | --- |
| `node` | 노드 이름. 영문, 숫자, `_`, `-`로 1~30자 |
| `temp` | 온도(°C). -40~80 |
| `hum` | 습도(%). 0~100 |
| `weight` | (선택) 제습제 무게(g). -100~20000. 로드셀이 없으면 빼면 된다 |
| `tvoc` | (선택) 공기질 TVOC(ppb). 0~60000. SGP30이 없으면 빼면 된다 |

서버는 줄마다 한 줄로 답합니다.

| 응답 | 뜻 |
| --- | --- |
| `OK` | 저장됨 |
| `ERR json` | JSON 형식이 아님 |
| `ERR node` | 노드 이름이 틀림 |
| `ERR temp/hum` | 온도나 습도가 숫자가 아님 |
| `ERR range` | 값이 범위를 벗어남 |
| `ERR auth` | `NODE_TOKEN`이 정해져 있는데 메시지의 `token`이 다름 |
| `ERR weight` | 무게가 숫자가 아니거나 범위를 벗어남 |
| `ERR tvoc` | TVOC가 숫자가 아니거나 범위를 벗어남 |
| `ERR server` | DB 저장 실패 |

연결은 끊지 않고 계속 보내도 됩니다.

**노드 토큰(권장)**: 같은 네트워크의 누구나 9000번으로 가짜 센서값을 보낼 수 있어서, 미션 보상을 조작할 수 있습니다. `.env`에 `NODE_TOKEN=아무_긴_문자열`을 넣으면 서버는 그 토큰이 든 줄만 받고, 노드(`start.sh`로 켠 경우)는 자동으로 토큰을 붙여 보냅니다. 다른 파이에서 노드를 켤 때는 같은 `NODE_TOKEN`을 환경변수로 주면 됩니다.

### 노드 예시 (DHT11)

`node/dht_node.py`를 센서가 달린 파이에서 실행합니다. 이 코드는 DHT11 데이터 핀이 GPIO4에 연결되어 있다고 가정합니다.

```bash
pip install adafruit-circuitpython-dht && sudo apt install -y libgpiod2
SERVER_HOST=<서버 파이 IP> NODE_NAME=closet1 python3 node/dht_node.py
```

### 로드셀 (HX711, 제습제 무게)

HX711 앰프를 같은 노드 파이에 연결한다. 추가 라이브러리는 필요 없고, DHT11과 같은 Blinka로 읽는다.

| HX711 | 라즈베리파이 핀 |
| --- | --- |
| VCC | 1번 (3.3V) |
| GND | 9번 (GND) |
| DT | 29번 (GPIO5) — 다르면 `HX711_DT=D번호` |
| SCK | 31번 (GPIO6) — 다르면 `HX711_SCK=D번호` |

**처음 한 번 보정** (로드셀마다 값이 달라서 꼭 필요):

```bash
python3 node/dht_node.py calibrate
```

빈 저울 → Enter → 무게를 아는 물건을 올리고 그 무게(g) 입력 순서로 진행한다. 나온 `HX711_OFFSET`, `HX711_SCALE` 두 줄을 `.env`에 넣으면 `./start.sh`가 노드에 넘겨 준다. 보정값이 없으면 무게는 보내지 않는다.

**이미 만든 DB에는 칸을 하나 추가**해야 한다 (새로 만드는 DB는 `schema.sql`에 포함됨):

```sql
ALTER TABLE gompang.measurements ADD COLUMN weight FLOAT NULL AFTER humidity;
ALTER TABLE gompang.measurements ADD COLUMN tvoc FLOAT NULL AFTER weight;
```

### 공기질 (SGP30, TVOC)

SGP30을 같은 노드 파이의 I2C에 연결한다 (SDA 3번 핀, SCL 5번 핀, VCC 1번 핀 3.3V, GND 9번 핀). 파이에서 I2C를 켜고(`sudo raspi-config` → Interface → I2C) 센서가 보이는지 확인한다.

```bash
pip install adafruit-circuitpython-sgp30
sudo i2cdetect -y 1     # 58이 보여야 한다 (주소 0x58)
```

전원을 켠 뒤 약 15초는 값이 불안정해서 그동안은 보내지 않는다. 센서가 없거나 초기화에 실패하면 메시지만 찍고 TVOC 없이 계속 돈다 (`SGP30=0`이면 아예 끈다). 환기 미션은 습도가 3%p 내려가거나 TVOC가 시작 때의 70% 이하가 되면 완료된다.

## 가상 집 게임

대시보드의 눅눅이 집에서 날씨와 센서 값으로 미션을 수행하고 XP·코인으로 가구를 산다. 규칙은 `game.py` 한 곳에 있다.

| 미션 | 조건 | 완료 | 보상 XP/코인 | 재실행 |
| --- | --- | --- | --- | --- |
| `brief` | 항상 | 버튼 | 5/5 | 하루 1번 |
| `rain_window` | 비·천둥 | 버튼 | 10/10 | 6시간 |
| `ventilate` | 비·눈·안개 아님, 바깥 습도 < 실내 최고 습도 − 5, 실내 60% 이상 | 시작 후 60분 안에 실내 습도 3%p 하락 시 자동 | 30/30 | 3시간 |
| `desiccant` | 제습제 포화도 0.8 이상 | 로드셀이 교체(30g 이상 감소)를 감지하면 "보상 받기" | 50/50 | 다음 교체까지 |

레벨은 XP 0/100/250/500/1000 기준 Lv1~5. 가구: 화분 40, 침대 80, 제습기 120 코인.

| 환경변수 | 기본 | 뜻 |
| --- | --- | --- |
| `DESICCANT_CAPACITY_G` | 200 | 제습제가 가득 찼을 때 늘어나는 무게(g). 포화도 = (무게 − 기준) / 이 값 |
| `DEMO` | 없음 | `1`이면 `/dashboard?sky=rain&day=0`처럼 날씨를 강제로 바꿔 시연할 수 있다 |

**배포**: 새 테이블(`players`, `missions`, `desiccants`, `furniture`, `furniture_placements`)은 모두 `CREATE TABLE IF NOT EXISTS`라서 `mysql -u root -p < schema.sql`을 다시 실행하면 된다. 서버가 기상청 단기예보를 10분 캐시로 직접 가져온다.

## 테스트

MySQL 없이 돌아갑니다. `test_auth.py`는 회원가입부터 로그인, 로그아웃까지, `test_sensor.py`는 TCP 수신부터 저장, API까지, `test_game.py`는 게임 규칙을, `test_weather.py`는 기상청 응답 변환을 확인합니다.

```bash
python3 test_auth.py && python3 test_sensor.py && python3 test_game.py && python3 test_weather.py
```
