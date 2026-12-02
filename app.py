"""Flask routes for a single shared ledger accessible from desktop and mobile."""
from datetime import date, timedelta
import hmac
import io
import json
import os
from pathlib import Path
import re
import secrets
import uuid

from flask import (Flask, abort, flash, g, get_flashed_messages, redirect, render_template, request,
                   send_file, session, url_for)
from itsdangerous import BadSignature, URLSafeTimedSerializer

from classifier import predict
from database import LedgerDB, data_dir
from domain import CHAT_EXPENSE_LIMIT, CHAT_TEXT_LIMIT, CATEGORIES, COLORS, parse_chat_expenses, records_csv
from security import authenticate, auth_version
from similar import SimilarExpenses

ROOT = Path(__file__).resolve().parent
DEMO_ROWS = [
    ("버스", 1550, "교통비"), ("아메리카노", 4500, "카페·간식"),
    ("점심 김치찌개", 9000, "식비"), ("넷플릭스 구독", 13500, "여가"),
    ("지하철", 1550, "교통비"), ("저녁 초밥", 18000, "식비"),
    ("샴푸", 12900, "생활·고정비"), ("새 운동화", 69000, "쇼핑"),
    ("약국 감기약", 6500, "건강"), ("친구와 영화", 15000, "여가"),
    ("카페 라떼", 5200, "카페·간식"), ("김밥 한 줄", 4500, "식비"),
]
CHAT_EXAMPLES = ["시내버스 1,550원", "점심 김치찌개 9,000원", "시내버스 1,550원, 아메리카노 4,500원"]


def selected_month(value):
    if re.fullmatch(r"[0-9]{4}-(0[1-9]|1[0-2])", value) and value[:4] != "0000":
        return value
    return date.today().strftime("%Y-%m")


def month_series(month, count=6):
    year, number = map(int, month.split("-"))
    index = (year - 1) * 12 + number - 1
    return [f"{i // 12 + 1:04d}-{i % 12 + 1:02d}" for i in range(max(0, index - count + 1), index + 1)]


def seed_demo(db, today):
    months = month_series(today.strftime("%Y-%m"))
    # Spread example expenses across several months so both charts can be explored.
    for month, factor in zip(months, [0.68, 0.91, 0.76, 1.14, 0.87, 1][-len(months):]):
        last_day = today.day if month == months[-1] else 28
        for number, (description, amount, category) in enumerate(DEMO_ROWS):
            day = last_day - number * (last_day - 1) // (len(DEMO_ROWS) - 1)
            db.add(dict(id=f"demo-{month}-{number}", description=description,
                        amount=round(amount * factor / 10) * 10, category=category,
                        date=f"{month}-{day:02d}", device="가상 예시"))
        db.set_budget(month, 250000)


def create_app(runtime=None):
    runtime = Path(runtime) if runtime else data_dir()
    real_db = LedgerDB(runtime / "ledger.sqlite3")
    search = SimilarExpenses(runtime / "chroma")
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=secrets.token_hex(32), SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax", SESSION_COOKIE_NAME="hanjul_flask",
        SESSION_REFRESH_EACH_REQUEST=False,
        SESSION_COOKIE_SECURE=os.environ.get("HANJUL_HTTPS") == "1",
        MAX_CONTENT_LENGTH=5_100_000, PERMANENT_SESSION_LIFETIME=timedelta(hours=12),
    )
    proposals = URLSafeTimedSerializer(app.secret_key, salt="expense-proposal")

    @app.template_filter("won")
    def won(value):
        return f"{value:,}원"

    @app.after_request
    def headers(response):
        if request.endpoint != "static":
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        return response

    @app.before_request
    def guard():
        if request.method == "POST":
            expected = session.get("csrf", "")
            submitted = request.form.get("csrf", "")
            if not expected or not hmac.compare_digest(expected.encode(), submitted.encode()):
                abort(400, description="페이지를 다시 열고 시도해 주세요.")
        if request.endpoint in {"login", "static", "health"} or request.endpoint is None:
            return
        current = auth_version(real_db)
        if current is None or session.get("auth_version") != current:
            session.clear()
            if request.args.get("partial"):
                return "", 401
            return redirect(url_for("login"))
        g.demo = bool(session.get("demo"))
        g.db = LedgerDB(runtime / "examples" / f"{session['demo']}.sqlite3") if g.demo else real_db

    @app.context_processor
    def page_context():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(32)
        return dict(csrf=session["csrf"], categories=CATEGORIES, colors=dict(zip(CATEGORIES, COLORS)),
                    demo=getattr(g, "demo", False))

    @app.get("/healthz")
    def health():
        return "hanjul-flask-ready"

    @app.route("/login", methods=["GET", "POST"])
    def login():
        configured = auth_version(real_db) is not None
        if request.method == "POST" and configured:
            try:
                version = authenticate(real_db, request.form.get("password", ""))
                if version:
                    session.clear()
                    session.permanent = True
                    session["auth_version"] = version
                    return redirect(url_for("dashboard"))
                flash("접속 암호를 확인해 주세요.", "error")
            except ValueError as error:
                flash(str(error), "error")
        return render_template("login.html", configured=configured)

    @app.post("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    @app.post("/demo")
    def demo_mode():
        if g.demo:
            session.pop("demo", None)
        elif session.get("demo_id"):
            session["demo"] = session["demo_id"]
        else:
            identifier = str(uuid.uuid4())
            db = LedgerDB(runtime / "examples" / f"{identifier}.sqlite3")
            seed_demo(db, date.today())
            session["demo_id"] = identifier
            session["demo"] = identifier
        return redirect(url_for("dashboard"))

    @app.get("/")
    def dashboard():
        month = selected_month(request.args.get("month", ""))
        rows = g.db.records(month)
        total = sum(row["amount"] for row in rows)
        budget = g.db.budget(month)
        today = date.today().isoformat()
        breakdown = dict.fromkeys(CATEGORIES, 0)
        for row in rows:
            breakdown[row["category"]] += row["amount"]
        offset = 0
        segments = []
        for category, color in zip(CATEGORIES, COLORS):
            if breakdown[category]:
                end = offset + 100 * breakdown[category] / total
                segments.append(f"{color} {offset:.4f}% {end:.4f}%")
                offset = end
        months = month_series(month)
        sums = g.db.monthly_totals(months[0], month)
        bars = [(key, sums.get(key, 0)) for key in months]
        prior = bars[-2][1] if len(bars) > 1 else 0
        today_rows = rows if month == today[:7] else g.db.records(today[:7])
        context = dict(
            month=month, month_label=f"{int(month[:4])}년 {int(month[5:])}월",
            rows=rows[:5], count=len(rows), total=total, budget=budget,
            today_total=sum(row["amount"] for row in today_rows if row["date"] == today),
            breakdown=sorted(breakdown.items(), key=lambda item: -item[1]),
            segments=", ".join(segments), bars=bars, prior=prior,
            budget_percent=min(round(100 * total / budget), 100) if budget else 0,
            bar_max=max(1, *(value for _, value in bars)),
            top=max(breakdown, key=breakdown.get) if total else "첫 기록",
        )
        template = "_dashboard.html" if request.args.get("partial") else "dashboard.html"
        return render_template(template, **context)

    @app.post("/budget")
    def set_budget():
        month = selected_month(request.form.get("month", ""))
        try:
            g.db.set_budget(month, int(request.form.get("amount", "")))
            flash("월 예산을 저장했어요.")
        except ValueError:
            flash("월 예산을 0~1억 원 사이로 입력해 주세요.", "error")
        return redirect(url_for("dashboard", month=month))

    @app.route("/chat", methods=["GET", "POST"])
    def chat():
        text = ""
        today = date.today().isoformat()
        context = dict(today=today, text=text, device=session.get("device", ""),
                       cards=[], issues=[], text_limit=CHAT_TEXT_LIMIT, expense_limit=CHAT_EXPENSE_LIMIT)
        if request.method == "POST":
            text = request.form.get("text", "")
            when = request.form.get("date", today)
            device = request.form.get("device", "").strip()[:40] or "내 기기"
            session["device"] = device
            context.update(text=text[:CHAT_TEXT_LIMIT], today=when, device=device)
            try:
                expenses, issues = parse_chat_expenses(text, when)
            except ValueError as error:
                flash(str(error), "error")
            else:
                cards = []
                if expenses:
                    feedback = g.db.feedback()
                    for expense in expenses:
                        description = expense["description"]
                        record = {**expense, "id": str(uuid.uuid4()), "device": device}
                        cards.append(dict(record=record, prediction=predict(description, feedback),
                                          examples=search.find(description, None if g.demo else g.db.feedback)))
                    if len(cards) == 1:
                        context["token"] = sign_proposal(record=cards[0]["record"])
                    else:
                        context["token"] = sign_proposal(records=[card["record"] for card in cards])
                context.update(cards=cards, issues=issues)
        context.update(examples_to_try=CHAT_EXAMPLES, messages=get_flashed_messages(with_categories=True))
        return render_template("chat.html", **context)

    def sign_proposal(**payload):
        return proposals.dumps(dict(**payload, mode=session.get("demo"), csrf=session["csrf"]))

    def read_proposal(field):
        proposal = proposals.loads(request.form.get("proposal", ""), max_age=1800)
        if proposal["mode"] != session.get("demo") or proposal["csrf"] != session.get("csrf") or field not in proposal:
            raise BadSignature("Invalid proposal for this session")
        return proposal[field]

    @app.post("/chat/save")
    def save_expense():
        try:
            record = {**read_proposal("record"), "category": request.form.get("category")}
            if g.db.add(record, remember="remember" in request.form):
                flash(f"{record['category']}에 {won(record['amount'])}을 기록했어요.")
            else:
                flash("이미 저장한 기록이에요.")
        except BadSignature:
            flash("분류 확인 시간이 지났어요. 다시 입력해 주세요.", "error")
        except ValueError as error:
            flash(str(error), "error")
        return redirect(url_for("chat"))

    @app.post("/chat/save-batch")
    def save_expenses():
        try:
            records = read_proposal("records")
            selected = set(request.form.getlist("selected"))
            if not selected:
                raise ValueError("저장할 지출에 체크해 주세요.")
            if selected.difference(record["id"] for record in records):
                raise ValueError("저장할 지출을 다시 확인해 주세요.")
            entries = []
            for record in records:
                identifier = record["id"]
                if identifier in selected:
                    chosen = {**record, "category": request.form.get(f"category-{identifier}")}
                    entries.append((chosen, f"remember-{identifier}" in request.form))
            inserted = g.db.add_many(entries)
        except (BadSignature, ValueError) as error:
            message = "분류 확인 시간이 지났어요. 다시 입력해 주세요." if isinstance(error, BadSignature) else str(error)
            if request.accept_mimetypes.best == "application/json":
                return {"error": message}, 422
            flash(message, "error")
        else:
            flash(f"선택한 지출 {inserted}건을 기록했어요." if inserted else "이미 저장한 기록이에요.")
        return redirect(url_for("chat"))

    def filtered_rows():
        month = selected_month(request.args.get("month", ""))
        term = request.args.get("q", "")[:100]
        category = request.args.get("category", "")
        rows = [
            row for row in g.db.records(month)
            if term.casefold() in row["description"].casefold()
            and (category not in CATEGORIES or row["category"] == category)
        ]
        return month, term, category, rows

    @app.get("/records")
    def records():
        month, term, category, rows = filtered_rows()
        template = "_records.html" if request.args.get("partial") else "records.html"
        return render_template(template, month=month, term=term, category=category, rows=rows,
                               total=sum(row["amount"] for row in rows))

    @app.get("/records.csv")
    def csv_export():
        month, _, _, rows = filtered_rows()
        return send_file(io.BytesIO(records_csv(rows)), mimetype="text/csv", as_attachment=True,
                         download_name=f"한줄가계부_{month}.csv")

    @app.route("/edit/<path:identifier>", methods=["GET", "POST"])
    def edit(identifier):
        with g.db.connection() as db:
            row = db.execute("SELECT * FROM expenses WHERE id=?", (identifier,)).fetchone()
        if row is None:
            flash("다른 기기에서 이미 삭제한 기록이에요.", "error")
            return redirect(url_for("records"))
        row = dict(row)
        if request.method == "POST":
            try:
                revision = int(request.form.get("revision", ""))
                if request.form.get("action") == "delete":
                    if "confirm_delete" not in request.form:
                        raise ValueError("삭제 확인란을 선택해 주세요.")
                    g.db.delete(identifier, revision)
                    flash("기록 한 건을 삭제했어요.")
                else:
                    changes = dict(description=request.form.get("description"),
                                   amount=int(request.form.get("amount", "")),
                                   category=request.form.get("category"), date=request.form.get("date"))
                    g.db.update(identifier, revision, changes, remember="remember" in request.form)
                    flash("기록을 수정했어요.")
            except ValueError as error:
                flash(str(error), "error")
                return redirect(url_for("edit", identifier=identifier))
            return redirect(url_for("records", month=row["date"][:7]))
        return render_template("edit.html", row=row)

    @app.get("/learning")
    def learning():
        metrics = json.loads((ROOT / "data/metrics.json").read_text(encoding="utf-8"))
        return render_template("learning.html", metrics=metrics, feedback=g.db.feedback())

    @app.get("/connection")
    def connection():
        try:
            url = json.loads((runtime / "connection.json").read_text(encoding="utf-8")).get("url")
        except (OSError, ValueError):
            url = None
        return render_template("connection.html", connect_url=url)

    @app.get("/backup")
    def backup():
        return send_file(io.BytesIO(g.db.export()), mimetype="application/json", as_attachment=True,
                         download_name="한줄가계부_백업.json")

    @app.post("/backup/import")
    def import_backup():
        file = request.files.get("backup")
        if file and "confirm_import" in request.form:
            try:
                added, skipped = g.db.import_backup(file.read())
                flash(f"{added}건을 불러왔어요. 같은 ID의 기존 기록 {skipped}건은 유지했어요.")
            except ValueError as error:
                flash(str(error), "error")
        else:
            flash("백업 파일을 선택하고 병합 확인란을 선택해 주세요.", "error")
        return redirect(url_for("connection"))

    return app
