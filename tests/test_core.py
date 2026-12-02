import csv
import json
from pathlib import Path
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from database import LedgerDB,ConflictError
from domain import parse_chat_expenses,parse_expense,records_csv
from classifier import predict,base_model
from security import set_password,authenticate,auth_version

class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.path=Path(self.temp.name)/'ledger.sqlite3';self.db=LedgerDB(self.path)
    def tearDown(self):self.temp.cleanup()
    def record(self,identifier='one',**changes):return {'id':identifier,'description':'버스','amount':1550,'date':'2026-11-17','category':'교통비','device':'PC',**changes}
    def test_independent_clients_and_restart_read_one_database(self):
        phone=LedgerDB(self.path);self.db.add(self.record(),remember=True)
        self.assertEqual(phone.records()[0]['amount'],1550)
        self.assertEqual(phone.feedback()[0]['category'],'교통비')
        phone.set_budget('2026-11',300000)
        self.assertEqual(LedgerDB(self.path).budget('2026-11'),300000)
    def test_concurrent_writers_and_retry_do_not_lose_or_duplicate(self):
        clients=[LedgerDB(self.path),LedgerDB(self.path)]
        def save(i):return clients[i%2].add(self.record(str(i),device=f'device-{i%2}'))
        with ThreadPoolExecutor(max_workers=12)as pool:self.assertTrue(all(pool.map(save,range(120))))
        self.assertEqual(len(self.db.records()),120)
        self.assertFalse(clients[1].add(self.record('0')))
        self.assertEqual(sum(r['amount']for r in self.db.records()),120*1550)
    def test_edit_conflict_does_not_overwrite_another_device(self):
        self.db.add(self.record());phone=LedgerDB(self.path)
        old=phone.records()[0]
        self.db.update('one',1,self.record(amount=2000))
        with self.assertRaises(ConflictError):phone.update('one',old['revision'],self.record(amount=3000))
        with self.assertRaises(ConflictError):phone.delete('one',1)
        self.assertEqual(self.db.records()[0]['amount'],2000)
    def test_atomic_feedback_and_backup_validation(self):
        with self.assertRaises(ValueError):self.db.add(self.record(description='@@'),remember=True)
        self.assertEqual(self.db.records(),[])
        self.db.add(self.record(),remember=True);self.db.set_budget('2026-11',250000)
        target=LedgerDB(Path(self.temp.name)/'other.sqlite3');self.assertEqual(target.import_backup(self.db.export()),(1,0))
        self.assertEqual(target.import_backup(self.db.export()),(0,1))
        self.assertEqual(target.budget('2026-11'),250000)
        bad=json.loads(self.db.export());bad['records'][0]['amount']=-1
        with self.assertRaises(ValueError):target.import_backup(json.dumps(bad).encode())
        self.assertEqual(len(target.records()),1)
        self.assertNotIn('digest',json.loads(self.db.export()))
    def test_legacy_browser_backup_migration(self):
        data={'version':1,'records':[self.record()],'feedback':[{'text':'버스','category':'교통비'}],'budget':300000}
        self.assertEqual(self.db.import_backup(json.dumps(data).encode()),(1,0))
        self.assertEqual(self.db.feedback()[0]['text'],'버스')
    def test_amount_dates_and_csv(self):
        self.assertEqual(parse_expense('버스 1,550원','2026-11-17')['amount'],1550)
        self.assertEqual(parse_expense('커피 1.5만원')['amount'],15000)
        self.assertEqual(parse_expense('어제 버스 1550','2026-03-01')['date'],'2026-02-28')
        for text in ['버스','1550원','버스 -1550원','버스 1,55원','버스 1550 점심 9000','커피 1만5천원']:
            with self.assertRaises(ValueError,msg=text):parse_expense(text)
        self.assertIn("'=SUM(A1)",records_csv([self.record(description='=SUM(A1)')]).decode('utf-8'))
    def test_chat_message_splits_amounts_and_reports_invalid_items(self):
        records, issues = parse_chat_expenses(
            '어제 버스 1,550원, 점심 김치찌개 9천원 그리고 오늘 아메리카노 4,500원\n택시 1,55원\n저녁',
            '2026-11-17',
        )
        self.assertEqual([(r['description'], r['amount'], r['date']) for r in records], [
            ('버스', 1550, '2026-11-16'), ('점심 김치찌개', 9000, '2026-11-16'),
            ('아메리카노', 4500, '2026-11-17'),
        ])
        self.assertEqual([text for text, _ in issues], ['택시 1,55원', '저녁'])
        for text in ('버스 1550원 커피 4500원', '버스 1550 그리고 커피 4500'):
            records, issues = parse_chat_expenses(text, '2026-11-17')
            self.assertEqual([r['amount'] for r in records], [1550, 4500])
            self.assertFalse(issues)
        records, _ = parse_chat_expenses('햄버거, 감자튀김 9000원', '2026-11-17')
        self.assertEqual(records[0]['description'], '햄버거, 감자튀김')
        with self.assertRaises(ValueError):
            parse_chat_expenses('\n'.join(['버스 1,550원'] * 11), '2026-11-17')
    def test_password_hash_and_session_revocation(self):
        set_password(self.db,'test-only-passphrase')
        self.assertEqual(authenticate(self.db,'test-only-passphrase'),1)
        self.assertFalse(authenticate(self.db,'incorrect'))
        set_password(self.db,'second-test-passphrase')
        self.assertEqual(auth_version(self.db),2)
        self.assertFalse(authenticate(self.db,'test-only-passphrase'))
    def test_fixed_model_and_shared_feedback(self):
        self.assertEqual(predict('버스')['category'],'교통비')
        self.assertTrue(predict('쿠팡')['review'])
        self.db.add(self.record(description='따릉이 이용'),remember=True)
        other=LedgerDB(self.path)
        result=predict('따릉이 이용',other.feedback())
        self.assertEqual(result['category'],'교통비');self.assertTrue(result['remembered'])
        with(Path(__file__).resolve().parents[1]/'data/expenses.csv').open(encoding='utf-8-sig')as file:
            rows=[r for r in csv.DictReader(file)if r['split']=='test']
        vec,model=base_model();pred=model.predict(vec.transform([r['text']for r in rows]))
        self.assertEqual(sum(a==r['category']for a,r in zip(pred,rows)),68)

if __name__=='__main__':unittest.main()
