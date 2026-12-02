"""One shared ledger password; salted PBKDF2 hashes stay on the server."""
import hashlib
import hmac
import secrets
import time
from database import LedgerDB

ITERATIONS=600_000
def digest(password,salt):
    return hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(salt),ITERATIONS).hex()

def auth_version(db):
    with db.connection() as conn:
        row=conn.execute('SELECT version FROM auth WHERE id=1').fetchone()
        return row['version'] if row else None

def set_password(db,password):
    if not 10<=len(password)<=128: raise ValueError('접속 암호는 10~128자로 설정해 주세요.')
    salt=secrets.token_hex(16);hashed=digest(password,salt)
    with db.connection(write=True) as conn:
        conn.execute('''INSERT INTO auth VALUES (1,?,?,1) ON CONFLICT(id)
            DO UPDATE SET salt=excluded.salt,digest=excluded.digest,version=auth.version+1''',(salt,hashed))
        conn.execute('DELETE FROM login_failures')

def authenticate(db,password):
    if not isinstance(password,str) or len(password)>128:return False
    with db.connection() as conn:
        failures=conn.execute('SELECT count(*) FROM login_failures WHERE at>?',(time.time()-60,)).fetchone()[0]
        row=conn.execute('SELECT * FROM auth WHERE id=1').fetchone()
    if failures>=10: raise ValueError('로그인 시도가 많아요. 1분 후 다시 시도해 주세요.')
    if row is None:return False
    ok=hmac.compare_digest(digest(password,row['salt']),row['digest'])
    with db.connection(write=True) as conn:
        conn.execute('DELETE FROM login_failures WHERE at<?',(time.time()-60,))
        if not ok:conn.execute('INSERT INTO login_failures VALUES (?)',(time.time(),))
    return row['version'] if ok else None
