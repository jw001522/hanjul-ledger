"""Local server administration. Secrets never go into source or a URL."""
import argparse
import getpass
import secrets
from database import LedgerDB
from security import auth_version, set_password

def ask_password():
    print('원하는 접속 암호를 10~128자로 정하세요. 입력 중에는 글자나 별표가 표시되지 않습니다.')
    while True:
        first=getpass.getpass('새 접속 암호: ')
        second=getpass.getpass('한 번 더 입력: ')
        if first!=second:
            print('두 암호가 다릅니다. 다시 입력해 주세요.')
            continue
        if not 10<=len(first)<=128:
            print('암호는 10~128자로 입력해 주세요.')
            continue
        return first

def initialize(choose_password=False):
    db=LedgerDB()
    if auth_version(db)is not None:
        print('접속 암호가 이미 설정되어 있어요. 바꾸려면 change_password.bat을 실행하세요.')
        return
    if choose_password:
        set_password(db,ask_password())
        print('직접 정한 접속 암호를 저장했습니다. 같은 암호로 PC와 휴대폰에서 로그인하세요.')
        return
    password=secrets.token_urlsafe(12)
    set_password(db,password)
    print('\n첫 실행용 가계부 접속 암호 (이번 한 번만 표시):')
    print(password)
    print('이 암호를 휴대폰·다른 PC의 로그인 화면에서 사용하세요. API 키는 아닙니다.\n')

def main():
    parser=argparse.ArgumentParser();parser.add_argument('command',choices=['init','password','status']);parser.add_argument('--choose-password',action='store_true');args=parser.parse_args()
    if args.command=='init':initialize(args.choose_password)
    elif args.command=='password':
        set_password(LedgerDB(),ask_password());print('변경했습니다. 기존 기기는 새 암호로 다시 로그인해야 합니다. 지출 내역은 유지됩니다.')
    else:
        db=LedgerDB();print('DB:',db.path);print('기록:',len(db.records()),'건');print('접속 암호 설정:',auth_version(db)is not None)

if __name__=='__main__':main()
