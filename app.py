import os
import re
from datetime import timedelta
from functools import wraps

import pymysql
from flask import Flask, flash, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import db
import game

app = Flask(__name__)
# SECRET_KEY가 없으면 매 실행마다 새로 만들어져 재시작 시 로그인이 풀린다
app.secret_key = os.environ.get("SECRET_KEY") or os.urandom(32)
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",  # 다른 사이트에서 보낸 POST에 쿠키가 안 붙게 (CSRF 완화)
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
)

USERNAME_RE = re.compile(r"^[A-Za-z0-9_]{3,30}$")


def login_required(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        if "user_id" not in session:
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapper


@app.route("/")
def index():
    if "user_id" in session:
        return redirect(url_for("dashboard"))
    return render_template("landing.html")


@app.errorhandler(pymysql.MySQLError)
@app.errorhandler(RuntimeError)  # PyMySQL이 cryptography 패키지가 없을 때 내는 에러
def db_error(e):
    # 원인은 서버 터미널에, 사용자에게는 안내 문구만
    app.logger.exception("DB 오류")
    if request.method == "POST":
        flash("DB에 연결할 수 없어요. 잠시 후 다시 시도해 주세요.", "error")
        return redirect(request.path)
    return "DB에 연결할 수 없어요.", 503


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        user = db.find_user(username) if username else None
        if user and check_password_hash(user["password_hash"], password):
            session.clear()
            session["user_id"] = user["id"]
            session["username"] = user["username"]
            session.permanent = bool(request.form.get("remember"))
            return redirect(url_for("dashboard"))
        # 아이디가 없는지 비밀번호가 틀렸는지 구분하지 않는다
        flash("아이디 또는 비밀번호가 맞지 않아요.", "error")
        return render_template("login.html", username=username), 401
    return render_template("login.html")


@app.route("/signup", methods=["GET", "POST"])
def signup():
    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        password2 = request.form.get("password2", "")

        error = None
        if not USERNAME_RE.match(username):
            error = "아이디는 영문, 숫자, _ 로 3~30자여야 해요."
        elif len(password) < 8:
            error = "비밀번호는 8자 이상이어야 해요."
        elif password != password2:
            error = "비밀번호가 서로 달라요."
        elif not db.create_user(username, generate_password_hash(password)):
            error = "이미 사용 중인 아이디예요."

        if error:
            flash(error, "error")
            return render_template("signup.html", username=username), 400
        flash("가입이 완료됐어요. 로그인해 주세요.", "ok")
        return redirect(url_for("login"))
    return render_template("signup.html")


@app.route("/dashboard")
@login_required
def dashboard():
    return render_template("dashboard.html", username=session["username"])


@app.route("/history")
@login_required
def history():
    return render_template("history.html")


@app.route("/api/latest")
@login_required
def api_latest():
    # shortcut: 5초 폴링. 실시간 푸시가 필요해지면 Flask-SocketIO로 교체
    try:
        rows = db.latest_measurements()
    except Exception:
        return jsonify(error="DB에 연결할 수 없어요."), 503
    return jsonify([
        {"node": r["node"], "temp": r["temperature"], "hum": r["humidity"],
         "weight": r["weight"], "tvoc": r["tvoc"], "ts": int(r["ts"])}
        for r in rows
    ])


# 기간: (전체 초, 구간 초) - 어느 기간이든 점이 100개 안쪽이 되게
RANGES = {"1h": (3600, 60), "24h": (86400, 900), "7d": (604800, 7200)}


@app.route("/api/history")
@login_required
def api_history():
    seconds, step = RANGES.get(request.args.get("range"), RANGES["24h"])
    try:
        now, rows = db.humidity_history(seconds, step)
    except Exception:
        return jsonify(error="DB에 연결할 수 없어요."), 503

    # 빈 구간도 x축에 남겨야 시간 간격이 왜곡되지 않는다 (값은 null)
    last = now // step
    buckets = list(range(last - seconds // step + 1, last + 1))
    index = {b: i for i, b in enumerate(buckets)}
    series = {}
    for r in rows:
        i = index.get(int(r["b"]))
        if i is not None:
            series.setdefault(r["node"], [None] * len(buckets))[i] = round(float(r["hum"]), 1)
    return jsonify(
        times=[b * step for b in buckets],
        series=[{"node": n, "hum": series[n]} for n in sorted(series)],
    )


def _db_message(e):
    # 테이블이 없으면(1146) 배포 단계를 빠뜨린 것이므로 그렇게 알려 준다
    if isinstance(e, pymysql.err.ProgrammingError) and e.args and e.args[0] == 1146:
        return "DB 테이블이 없어요. schema.sql을 다시 실행해 주세요."
    return "DB에 연결할 수 없어요."


def _demo():
    # 시연용 ?sky=rain[&day=0]: DEMO=1일 때만 먹는다
    if os.environ.get("DEMO") != "1":
        return None, None
    return request.args.get("sky"), (request.args.get("day") != "0") if "day" in request.args else None


@app.route("/api/game")
@login_required
def api_game():
    try:
        return jsonify(game.snapshot(session["user_id"], *_demo()))
    except Exception as e:
        app.logger.exception("game 오류")
        return jsonify(error=_db_message(e)), 503


@app.route("/api/missions/<mid>", methods=["POST"])
@login_required
def api_mission(mid):
    if mid not in game.MISSIONS:
        return jsonify(ok=False, message="없는 미션이에요."), 400
    try:
        ok, message, reward = game.do_mission(session["user_id"], mid, None, *_demo())
        return jsonify(ok=ok, message=message, reward=reward, player=game.player_info(session["user_id"])), (200 if ok else 400)
    except Exception:
        app.logger.exception("game 오류")
        return jsonify(ok=False, message="DB에 연결할 수 없어요."), 503


@app.route("/api/shop/<item>", methods=["POST"])
@login_required
def api_shop(item):
    if item not in game.SHOP:
        return jsonify(ok=False, message="없는 물건이에요."), 400
    try:
        ok, message = game.buy(session["user_id"], item)
        return jsonify(ok=ok, message=message, player=game.player_info(session["user_id"]),
                       owned=db.furniture_list(session["user_id"])), (200 if ok else 400)
    except Exception:
        app.logger.exception("game 오류")
        return jsonify(ok=False, message="DB에 연결할 수 없어요."), 503


@app.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("login"))


if __name__ == "__main__":
    import threading

    import tcp_server

    # 노드 TCP 수신기를 같은 프로세스에서 함께 띄운다
    tcp = tcp_server.make_server()
    threading.Thread(target=tcp.serve_forever, daemon=True).start()
    print(f"[tcp] {tcp.server_address[1]}번 포트에서 노드 기다리는 중")
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
