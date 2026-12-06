import os

import pymysql

from furniture_layout import default_position, validate_layout


def connect():
    # 접속 정보는 환경변수로 받는다 (비밀번호를 코드에 넣지 않기 위해)
    return pymysql.connect(
        host=os.environ.get("DB_HOST", "localhost"),
        port=int(os.environ.get("DB_PORT", 3306)),
        user=os.environ.get("DB_USER", "gompang"),
        password=os.environ.get("DB_PASSWORD", ""),
        database=os.environ.get("DB_NAME", "gompang"),
        charset="utf8mb4",
        cursorclass=pymysql.cursors.DictCursor,
        autocommit=True,
    )


def find_user(username):
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT id, username, password_hash FROM users WHERE username = %s", (username,))
        return cur.fetchone()


def create_user(username, password_hash):
    """새 사용자 저장. 아이디가 이미 있으면 False."""
    try:
        with connect() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO users (username, password_hash) VALUES (%s, %s)",
                (username, password_hash),
            )
        return True
    except pymysql.err.IntegrityError:
        return False


def save_measurement(node, temperature, humidity, weight=None, tvoc=None):
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "INSERT INTO measurements (node, temperature, humidity, weight, tvoc) VALUES (%s, %s, %s, %s, %s)",
            (node, temperature, humidity, weight, tvoc),
        )


def latest_measurements():
    """노드별 가장 최근 측정값 하나씩."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT m.node, m.temperature, m.humidity, m.weight, m.tvoc, UNIX_TIMESTAMP(m.measured_at) AS ts
            FROM measurements m
            JOIN (SELECT node, MAX(id) AS id FROM measurements GROUP BY node) last ON last.id = m.id
            ORDER BY m.node
            """
        )
        return cur.fetchall()


def humidity_history(seconds, step, node=None):
    """최근 seconds초 동안의 습도를 step초 구간별 평균으로.
    반환: (지금 epoch, [{node, b(구간 번호 = epoch // step), hum}])"""
    condition = " AND node = %s" if node is not None else ""
    params = (step, seconds, node) if node is not None else (step, seconds)
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT UNIX_TIMESTAMP(NOW()) AS now")
        now = int(cur.fetchone()["now"])
        cur.execute(
            f"""
            SELECT node, FLOOR(UNIX_TIMESTAMP(measured_at) / %s) AS b, AVG(humidity) AS hum
            FROM measurements
            WHERE measured_at >= NOW() - INTERVAL %s SECOND{condition}
            GROUP BY node, b
            """,
            params,
        )
        return now, cur.fetchall()


# ── 가상 집 게임 ──  시각은 모두 epoch 초(UNIX_TIMESTAMP)로 주고받는다
def ensure_player(user_id):
    with connect() as conn, conn.cursor() as cur:
        cur.execute("INSERT IGNORE INTO players (user_id, xp, coins) VALUES (%s, 0, 0)", (user_id,))
        cur.execute("SELECT xp, coins FROM players WHERE user_id = %s", (user_id,))
        return cur.fetchone()


def leaderboard(user_id):
    """공동 순위를 포함한 상위 30명과 현재 플레이어."""
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """WITH ranked AS (
                 SELECT p.user_id, p.xp,
                        RANK() OVER (ORDER BY p.xp DESC) AS place,
                        ROW_NUMBER() OVER (ORDER BY p.xp DESC, p.user_id) AS row_no
                 FROM players p JOIN users u ON u.id = p.user_id
               )
               SELECT user_id, xp, place FROM ranked
               WHERE row_no <= 30 OR user_id = %s
               ORDER BY row_no""",
            (user_id,),
        )
        return cur.fetchall()


def add_reward(user_id, xp, coins):
    with connect() as conn, conn.cursor() as cur:
        cur.execute("UPDATE players SET xp = xp + %s, coins = coins + %s WHERE user_id = %s", (xp, coins, user_id))


def get_missions(user_id):
    """{미션 id: {state, started_at, done_at, baseline}}"""
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            SELECT mission, state, UNIX_TIMESTAMP(started_at) AS started_at,
                   UNIX_TIMESTAMP(done_at) AS done_at, baseline, baseline_tvoc
            FROM missions WHERE user_id = %s
            """,
            (user_id,),
        )
        return {r["mission"]: r for r in cur.fetchall()}


def set_mission(user_id, mission, state, started_at=None, done_at=None, baseline=None, baseline_tvoc=None):
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO missions (user_id, mission, state, started_at, done_at, baseline, baseline_tvoc)
            VALUES (%s, %s, %s, FROM_UNIXTIME(%s), FROM_UNIXTIME(%s), %s, %s)
            ON DUPLICATE KEY UPDATE state = VALUES(state), started_at = VALUES(started_at),
                                    done_at = VALUES(done_at), baseline = VALUES(baseline),
                                    baseline_tvoc = VALUES(baseline_tvoc)
            """,
            (user_id, mission, state, started_at, done_at, baseline, baseline_tvoc),
        )


def finish_mission(user_id, mission, now, prev):
    """미션을 완료로 바꾼다. 읽은 뒤(prev) 다른 요청이 먼저 바꿨으면 False → 보상 중복 지급 방지."""
    with connect() as conn, conn.cursor() as cur:
        if prev is None:
            return cur.execute(
                """INSERT IGNORE INTO missions (user_id, mission, state, started_at, done_at)
                   VALUES (%s, %s, 'done', FROM_UNIXTIME(%s), FROM_UNIXTIME(%s))""",
                (user_id, mission, now, now),
            ) == 1
        return cur.execute(
            """UPDATE missions SET state = 'done', done_at = FROM_UNIXTIME(%s)
               WHERE user_id = %s AND mission = %s AND state = %s AND done_at <=> FROM_UNIXTIME(%s)""",
            (now, user_id, mission, prev["state"], prev["done_at"]),
        ) == 1


def clear_mission(user_id, mission):
    with connect() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM missions WHERE user_id = %s AND mission = %s", (user_id, mission))


def get_desiccants():
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            "SELECT node, base_weight, last_weight, UNIX_TIMESTAMP(replaced_at) AS replaced_at FROM desiccants ORDER BY node"
        )
        return cur.fetchall()


def get_desiccant(node):
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT node, base_weight, last_weight FROM desiccants WHERE node = %s", (node,))
        return cur.fetchone()


def upsert_desiccant(node, base, last, replaced):
    with connect() as conn, conn.cursor() as cur:
        cur.execute(
            """
            INSERT INTO desiccants (node, base_weight, last_weight, replaced_at)
            VALUES (%s, %s, %s, IF(%s, NOW(), NULL))
            ON DUPLICATE KEY UPDATE base_weight = VALUES(base_weight), last_weight = VALUES(last_weight),
                                    replaced_at = IF(%s, NOW(), replaced_at)
            """,
            (node, base, last, int(replaced), int(replaced)),
        )


def furniture_list(user_id):
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT item FROM furniture WHERE user_id = %s ORDER BY item", (user_id,))
        return [r["item"] for r in cur.fetchall()]


def _furniture_placements(cur, user_id):
    cur.execute(
        """SELECT p.item, p.x, p.floor FROM furniture_placements p
           JOIN furniture f ON f.user_id = p.user_id AND f.item = p.item
           WHERE p.user_id = %s""",
        (user_id,),
    )
    return {r["item"]: {"x": float(r["x"]), "floor": float(r["floor"])} for r in cur.fetchall()}


def furniture_placements(user_id):
    with connect() as conn, conn.cursor() as cur:
        return _furniture_placements(cur, user_id)


def save_furniture_placements(user_id, placements):
    with connect() as conn, conn.cursor() as cur:
        conn.begin()
        cur.execute("SELECT user_id FROM players WHERE user_id = %s FOR UPDATE", (user_id,))
        cur.fetchone()
        cur.execute("SELECT item FROM furniture WHERE user_id = %s", (user_id,))
        owned = {row["item"] for row in cur.fetchall()}
        if not placements.keys() <= owned:
            conn.rollback()
            return False
        validate_layout(owned, _furniture_placements(cur, user_id), placements)
        cur.executemany(
            """INSERT INTO furniture_placements (user_id, item, x, floor) VALUES (%s, %s, %s, %s)
               ON DUPLICATE KEY UPDATE x = VALUES(x), floor = VALUES(floor)""",
            [(user_id, item, pos["x"], pos["floor"]) for item, pos in placements.items()],
        )
        conn.commit()
        return True


def purchase_furniture(user_id, item, price, position):
    """Charge and install together, including the selected floor position."""
    with connect() as conn, conn.cursor() as cur:
        conn.begin()
        cur.execute("SELECT coins FROM players WHERE user_id = %s FOR UPDATE", (user_id,))
        coins = cur.fetchone()["coins"]
        cur.execute("SELECT item FROM furniture WHERE user_id = %s", (user_id,))
        owned = {row["item"] for row in cur.fetchall()}
        if item in owned:
            conn.rollback()
            return "owned"
        if coins < price:
            conn.rollback()
            return "insufficient"
        saved = _furniture_placements(cur, user_id)
        if position is None:
            position = default_position(item, owned, saved)
        else:
            validate_layout(owned, saved, {item: position})
        cur.execute("INSERT INTO furniture (user_id, item) VALUES (%s, %s)", (user_id, item))
        cur.execute("UPDATE players SET coins = coins - %s WHERE user_id = %s", (price, user_id))
        cur.execute(
            """INSERT INTO furniture_placements (user_id, item, x, floor) VALUES (%s, %s, %s, %s)
               ON DUPLICATE KEY UPDATE x = VALUES(x), floor = VALUES(floor)""",
            (user_id, item, position["x"], position["floor"]),
        )
        conn.commit()
        return "purchased"


def inside_max_humidity():
    """노드별 최신 습도 중 가장 높은 것과 TVOC 최댓값: {hum, node, tvoc}. 측정값이 없으면 None."""
    rows = latest_measurements()
    if not rows:
        return None
    top = max(rows, key=lambda r: r["humidity"])
    tvocs = [r["tvoc"] for r in rows if r.get("tvoc") is not None]
    return {"hum": float(top["humidity"]), "node": top["node"], "tvoc": max(tvocs) if tvocs else None}
