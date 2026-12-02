from datetime import date
from html.parser import HTMLParser
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app import create_app
from database import LedgerDB
from security import set_password


class HiddenInputs(HTMLParser):
    def __init__(self, markup):
        super().__init__()
        self.values = {}
        self.choices = []
        self.feed(markup)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "input" and attrs.get("type") == "hidden" and "name" in attrs:
            self.values[attrs["name"]] = attrs.get("value", "")
        if tag == "input" and attrs.get("name") == "selected":
            self.choices.append(attrs["value"])


class FlaskFlowTests(unittest.TestCase):
    def test_batch_review_saves_only_checked_records_and_retries_safely(self):
        with TemporaryDirectory() as directory, patch("app.SimilarExpenses") as similarity:
            runtime = Path(directory)
            db = LedgerDB(runtime / "ledger.sqlite3")
            set_password(db, "isolated-batch-test-password")
            similarity.return_value.find.return_value = []
            client = create_app(runtime).test_client()
            login = HiddenInputs(client.get("/login").get_data(as_text=True)).values
            client.post("/login", data={**login, "password": "isolated-batch-test-password"})
            client.get("/chat")
            with client.session_transaction() as session:
                csrf = session["csrf"]

            review = client.post("/chat", data={"csrf": csrf, "text": (
                "시내버스 1,550원, 아메리카노 4,500원\n점심 김치찌개 9천원\n택시"
            )}).get_data(as_text=True)
            self.assertIn("3건의 지출을 찾았어요", review)
            self.assertIn("1건은 확인이 필요해요", review)
            form = HiddenInputs(review)
            bus, coffee, lunch = form.choices
            self.assertFalse(db.records())
            selection = {
                "csrf": csrf, "proposal": form.values["proposal"], "selected": [bus, lunch],
                f"category-{bus}": "교통비", f"category-{coffee}": "카페·간식",
                f"category-{lunch}": "잘못된 분류", f"remember-{coffee}": "on", f"remember-{lunch}": "on",
            }
            result = client.post("/chat/save-batch", data=selection, headers={"Accept": "application/json"})
            self.assertEqual(result.status_code, 422)
            self.assertFalse(db.records())
            selection[f"category-{lunch}"] = "생활·고정비"
            result = client.post("/chat/save-batch", data=selection, follow_redirects=True)
            self.assertIn("선택한 지출 2건을 기록했어요.", result.get_data(as_text=True))
            self.assertEqual({r["id"]: r["category"] for r in db.records()}, {bus: "교통비", lunch: "생활·고정비"})
            self.assertEqual(db.feedback(), [{"text": "점심 김치찌개", "category": "생활·고정비"}])
            client.post("/chat/save-batch", data=selection)
            self.assertEqual(len(db.records()), 2)

    def test_chroma_correction_shared_database_and_demo_isolation(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            runtime = Path(directory)
            # Use the same sqlite3 schema as the earlier Python app.
            db = LedgerDB(runtime / "ledger.sqlite3")
            set_password(db, "isolated-web-test-password")
            db.set_budget(date.today().strftime("%Y-%m"), 200000)
            app = create_app(runtime)
            phone, pc = app.test_client(), app.test_client()

            def login(client):
                form = HiddenInputs(client.get("/login").get_data(as_text=True)).values
                result = client.post("/login", data={**form, "password": "isolated-web-test-password"})
                self.assertEqual(result.location, "/")
                client.get("/")
                with client.session_transaction() as session:
                    return session["csrf"]

            def propose(client, csrf, text):
                result = client.post("/chat", data={"csrf": csrf, "text": text, "device": "휴대폰"})
                self.assertEqual(result.status_code, 200)
                return result.get_data(as_text=True)

            self.assertEqual(phone.get("/records?partial=1").status_code, 401)
            self.assertEqual(phone.post("/login", data={"password": "isolated-web-test-password"}).status_code, 400)
            phone_csrf, pc_csrf = login(phone), login(pc)
            self.assertIn("200,000원", pc.get("/").get_data(as_text=True))

            suggestion = propose(phone, phone_csrf, "출근길 시내버스 1,550원")
            self.assertIn("비슷한 지출 사례", suggestion)
            self.assertIn("시내버스 요금", suggestion)
            self.assertIn("학습 예시", suggestion)
            proposal = HiddenInputs(suggestion).values["proposal"]
            saved = {"csrf": phone_csrf, "proposal": proposal, "category": "교통비", "remember": "on"}
            self.assertEqual(pc.post("/chat/save", data={**saved, "csrf": pc_csrf}).status_code, 302)
            self.assertEqual(len(db.records()), 0)
            self.assertEqual(phone.post("/chat/save", data=saved).status_code, 302)
            self.assertEqual(phone.post("/chat/save", data=saved).status_code, 302)
            self.assertEqual(len(db.records()), 1)
            self.assertIn("1,550원", pc.get("/records?partial=1").get_data(as_text=True))
            after = propose(pc, pc_csrf, "출근길 시내버스 2,000원")
            self.assertIn("기억한 나의 분류", after)
            self.assertIn("내가 확인한 분류", after)
            self.assertTrue((runtime / "chroma" / "chroma.sqlite3").exists())

            row = db.records()[0]
            db.update(row["id"], row["revision"], {**row, "category": "생활·고정비"}, remember=True)
            corrected = propose(pc, pc_csrf, "출근길 시내버스 2,000원")
            self.assertIn('<option selected>생활·고정비</option>', corrected)
            self.assertIn("내가 확인한 분류", corrected)
            self.assertEqual(pc.get("/records.csv").status_code, 200)
            self.assertEqual(pc.get("/backup").get_json()["records"][0]["amount"], 1550)

            self.assertEqual(pc.post("/demo", data={"csrf": pc_csrf}).status_code, 302)
            demo = propose(pc, pc_csrf, "출근길 시내버스 2,000원")
            self.assertNotIn("내가 확인한 분류", demo)
            self.assertIn("예시 모드", demo)
            set_password(db, "rotated-web-test-password")
            self.assertEqual(phone.get("/records?partial=1").status_code, 401)


if __name__ == "__main__":
    unittest.main()
