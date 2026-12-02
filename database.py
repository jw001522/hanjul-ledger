"""One SQLite file on the server; a fresh short-lived connection per operation."""
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, timezone
from pathlib import Path

from domain import CATEGORIES, normalize, validate_record

class ConflictError(ValueError):
    pass

def timestamp():
    return datetime.now(timezone.utc).isoformat(timespec='microseconds')

def data_dir():
    return Path(os.environ.get('HANJUL_DATA_DIR',Path(__file__).resolve().parent/'runtime')).resolve()

class LedgerDB:
    def __init__(self,path=None):
        self.path=Path(path) if path else data_dir()/'ledger.sqlite3'
        self.path.parent.mkdir(parents=True,exist_ok=True)
        with self.connection() as db:
            db.execute('PRAGMA journal_mode=WAL')
            db.executescript('''
                CREATE TABLE IF NOT EXISTS expenses (
                    id TEXT PRIMARY KEY, description TEXT NOT NULL,
                    amount INTEGER NOT NULL CHECK(amount BETWEEN 1 AND 100000000),
                    category TEXT NOT NULL, date TEXT NOT NULL,
                    device TEXT NOT NULL DEFAULT '', revision INTEGER NOT NULL DEFAULT 1,
                    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
                CREATE INDEX IF NOT EXISTS expenses_date ON expenses(date);
                CREATE TABLE IF NOT EXISTS feedback (
                    normalized TEXT PRIMARY KEY, text TEXT NOT NULL, category TEXT NOT NULL,
                    updated_at TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS budgets (month TEXT PRIMARY KEY, amount INTEGER NOT NULL CHECK(amount>=0));
                CREATE TABLE IF NOT EXISTS auth (id INTEGER PRIMARY KEY CHECK(id=1), salt TEXT NOT NULL, digest TEXT NOT NULL, version INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS login_failures (at REAL NOT NULL);
                PRAGMA user_version=2;
            ''')

    @contextmanager
    def connection(self,write=False):
        db=sqlite3.connect(str(self.path),timeout=15,isolation_level=None)
        db.row_factory=sqlite3.Row
        db.execute('PRAGMA busy_timeout=15000')
        db.execute('PRAGMA foreign_keys=ON')
        try:
            if write: db.execute('BEGIN IMMEDIATE')
            yield db
            if write: db.commit()
        except BaseException:
            if write: db.rollback()
            raise
        finally: db.close()

    @staticmethod
    def _remember(db,text,category):
        if category not in CATEGORIES or not 1<=len(text)<=100: raise ValueError('학습 항목을 확인해 주세요.')
        norm=normalize(text)
        if not norm: raise ValueError('학습할 설명을 입력해 주세요.')
        db.execute('''INSERT INTO feedback VALUES (?,?,?,?) ON CONFLICT(normalized)
            DO UPDATE SET text=excluded.text,category=excluded.category,updated_at=excluded.updated_at''',
            (norm,text,category,timestamp()))

    def add(self,record,remember=False):
        return bool(self.add_many([(record, remember)]))

    def add_many(self, entries):
        entries = [(validate_record(record), remember) for record, remember in entries]
        inserted = 0
        with self.connection(write=True) as db:
            for record, remember in entries:
                if self._store_expense(db, record, remember):
                    inserted += 1
        return inserted

    def _store_expense(self, db, record, remember):
        identifier = record.get('id')
        if not isinstance(identifier, str) or not 1 <= len(identifier) <= 100:
            raise ValueError('기록 ID가 올바르지 않아요.')
        existing = db.execute('SELECT * FROM expenses WHERE id=?', (identifier,)).fetchone()
        if existing:
            if any(existing[field] != record[field] for field in ('description', 'amount', 'category', 'date')):
                raise ConflictError('같은 기록 ID에 다른 내용이 있어요. 새 입력으로 다시 시도해 주세요.')
            return False
        device = str(record.get('device', '내 기기'))[:40]
        now = timestamp()
        db.execute('INSERT INTO expenses VALUES (?,?,?,?,?,?,1,?,?)',
                   (identifier, record['description'], record['amount'], record['category'], record['date'], device, now, now))
        if remember:
            self._remember(db, record['description'], record['category'])
        return True

    def update(self,identifier,revision,changes,remember=False):
        record=validate_record(changes)
        with self.connection(write=True) as db:
            cursor=db.execute('''UPDATE expenses SET description=?,amount=?,category=?,date=?,
                revision=revision+1,updated_at=? WHERE id=? AND revision=?''',
                (record['description'],record['amount'],record['category'],record['date'],timestamp(),identifier,revision))
            if cursor.rowcount!=1: raise ConflictError('다른 기기에서 이미 수정하거나 삭제했어요. 최신 내역을 확인하고 다시 수정해 주세요.')
            if remember: self._remember(db,record['description'],record['category'])

    def delete(self,identifier,revision):
        with self.connection(write=True) as db:
            cursor=db.execute('DELETE FROM expenses WHERE id=? AND revision=?',(identifier,revision))
            if cursor.rowcount!=1: raise ConflictError('다른 기기에서 바뀐 기록이에요. 최신 내역을 확인해 주세요.')

    def records(self,month=None):
        with self.connection() as db:
            if month:
                return [dict(row) for row in db.execute('SELECT * FROM expenses WHERE substr(date,1,7)=? ORDER BY date DESC,created_at DESC',(month,))]
            return [dict(row) for row in db.execute('SELECT * FROM expenses ORDER BY date DESC,created_at DESC')]

    def feedback(self):
        with self.connection() as db:
            return [dict(row) for row in db.execute('SELECT text,category FROM feedback ORDER BY updated_at')]

    def monthly_totals(self, first_month, last_month):
        with self.connection() as db:
            rows = db.execute(
                """SELECT substr(date, 1, 7) AS month, sum(amount) AS amount
                   FROM expenses
                   WHERE date BETWEEN ? AND ?
                   GROUP BY month""",
                (f"{first_month}-01", f"{last_month}-31"),
            )
            return {row["month"]: row["amount"] for row in rows}

    def budget(self,month):
        with self.connection() as db:
            row=db.execute('SELECT amount FROM budgets WHERE month=?',(month,)).fetchone()
            return row['amount'] if row else 0

    def set_budget(self,month,amount):
        import re
        if not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])',month) or type(amount) is not int or not 0<=amount<=100_000_000:
            raise ValueError('예산과 조회 월을 확인해 주세요.')
        with self.connection(write=True) as db:
            db.execute('INSERT INTO budgets VALUES (?,?) ON CONFLICT(month) DO UPDATE SET amount=excluded.amount',(month,amount))

    def export(self):
        with self.connection() as db:
            db.execute('BEGIN')
            payload={'version':2,'records':[dict(r)for r in db.execute('SELECT * FROM expenses')],
                'feedback':[dict(r)for r in db.execute('SELECT text,category FROM feedback')],
                'budgets':{r['month']:r['amount']for r in db.execute('SELECT * FROM budgets')}}
            db.commit()
        return json.dumps(payload,ensure_ascii=False,indent=2).encode('utf-8')

    def import_backup(self,raw):
        if len(raw)>5_000_000: raise ValueError('5MB 이하의 백업 파일을 선택해 주세요.')
        try: data=json.loads(raw)
        except (ValueError,UnicodeDecodeError): raise ValueError('JSON 백업 형식을 확인해 주세요.') from None
        if not isinstance(data,dict) or data.get('version') not in (1,2) or not isinstance(data.get('records'),list) or len(data['records'])>10000:
            raise ValueError('한줄가계부 백업 파일을 선택해 주세요.')
        rows=[];ids=set()
        for row in data['records']:
            if not isinstance(row,dict): raise ValueError('지출 내역 형식을 확인해 주세요.')
            clean=validate_record(row);identifier=clean.get('id')
            if not isinstance(identifier,str) or not 1<=len(identifier)<=100 or identifier in ids: raise ValueError('중복되거나 잘못된 기록 ID가 있어요.')
            ids.add(identifier);rows.append(clean)
        feedback=data.get('feedback',[])
        if not isinstance(feedback,list) or len(feedback)>500: raise ValueError('학습 기록이 너무 많거나 형식이 다릅니다.')
        for f in feedback:
            if not isinstance(f,dict) or not isinstance(f.get('text'),str) or not 1<=len(f['text'])<=100 or f.get('category') not in CATEGORIES or not normalize(f['text']):
                raise ValueError('학습 기록 형식을 확인해 주세요.')
        budgets=data.get('budgets',{}) if data['version']==2 else {date.today().strftime('%Y-%m'):data.get('budget',0)}
        import re
        if not isinstance(budgets,dict) or len(budgets)>1200: raise ValueError('예산 형식을 확인해 주세요.')
        for month,amount in budgets.items():
            if not isinstance(month,str) or not re.fullmatch(r'\d{4}-(0[1-9]|1[0-2])',month) or type(amount)is not int or not 0<=amount<=100_000_000:
                raise ValueError('예산 형식을 확인해 주세요.')
        added=0;skipped=0
        with self.connection(write=True) as db:
            for row in rows:
                now=timestamp();cur=db.execute('INSERT OR IGNORE INTO expenses VALUES (?,?,?,?,?,?,1,?,?)',
                    (row['id'],row['description'],row['amount'],row['category'],row['date'],str(row.get('device','백업'))[:40],now,now))
                added+=cur.rowcount;skipped+=not cur.rowcount
            for f in feedback: self._remember(db,f['text'],f['category'])
            for month,amount in budgets.items():
                db.execute('INSERT OR IGNORE INTO budgets VALUES (?,?)',(month,amount))
        return added,skipped
