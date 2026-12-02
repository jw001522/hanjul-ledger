"""Start one shared Python server and optional private/temporary remote access."""
import argparse
import json
import os
from pathlib import Path
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import urllib.request

from database import data_dir
from manage import initialize

ROOT=Path(__file__).resolve().parent

def find_program(name):
    portable=ROOT/'tools'/(name+'.exe')
    if portable.exists():return str(portable)
    found=shutil.which(name)
    if found:return found
    if name=='tailscale':
        candidate=Path(os.environ.get('ProgramFiles','C:/Program Files'))/'Tailscale/tailscale.exe'
        if candidate.exists():return str(candidate)
    return None

def write_connection(mode,url):
    target=data_dir()/'connection.json';target.parent.mkdir(parents=True,exist_ok=True)
    target.write_text(json.dumps({'mode':mode,'url':url},ensure_ascii=False),encoding='utf-8')

def lan_ip():
    sock=socket.socket(socket.AF_INET,socket.SOCK_DGRAM)
    try:sock.connect(('192.0.2.1',9));return sock.getsockname()[0]
    except OSError:return 'PC의_IP주소'
    finally:sock.close()

def wait_server(port,process):
    for _ in range(80):
        if process.poll()is not None:raise RuntimeError('Python 앱 서버가 종료되었습니다. 오류 메시지를 확인하세요.')
        try:
            with urllib.request.urlopen(f'http://127.0.0.1:{port}/healthz',timeout=1)as response:
                if response.read()==b'hanjul-flask-ready':return
        except OSError:pass
        time.sleep(.25)
    raise RuntimeError('앱 서버가 준비되지 않았습니다.')

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--mode',choices=['local','lan','tailscale','tunnel'],default='local');parser.add_argument('--port',type=int,default=8501);args=parser.parse_args()
    # Refuse to attach a remote tunnel to an unrelated existing service.
    with socket.socket()as probe:
        if probe.connect_ex(('127.0.0.1',args.port))==0:
            raise SystemExit(f'{args.port}번 포트가 사용 중입니다. 이전 앱을 종료하거나 --port 번호를 바꾸세요.')
    initialize(choose_password=True);write_connection(args.mode,'')
    stop_request=data_dir()/'stop.request'
    stop_request.unlink(missing_ok=True)
    address='0.0.0.0'if args.mode=='lan'else'127.0.0.1'
    env = {**os.environ, 'HANJUL_HTTPS': '1' if args.mode in ('tunnel', 'tailscale') else '0'}
    app=subprocess.Popen(
        [sys.executable, '-m', 'waitress', '--host', address, '--port', str(args.port), '--call', 'app:create_app'],
        cwd=ROOT, env=env,
    )
    tunnel=None
    try:
        wait_server(args.port,app)
        url=f'http://localhost:{args.port}'
        print('\nPC 접속 주소:',url)
        if args.mode=='lan':
            url=f'http://{lan_ip()}:{args.port}';print('같은 Wi-Fi의 기기 접속 주소:',url)
        elif args.mode=='tailscale':
            binary=find_program('tailscale')
            if not binary:raise RuntimeError('Tailscale을 PC와 휴대폰에 설치하고 같은 계정으로 로그인하세요: https://tailscale.com/download . 이후 이 실행 파일을 다시 실행하세요.')
            status=subprocess.run([binary,'status','--json'],capture_output=True,text=True,check=True)
            info=json.loads(status.stdout)
            if info.get('BackendState')!='Running':raise RuntimeError('Tailscale에서 먼저 로그인하고 연결을 켜 주세요.')
            # Foreground serve is owned by this launcher and removed on stop.
            # Use a separate HTTPS port rather than replacing another service on 443.
            check=subprocess.run([binary,'serve','status','--json'],capture_output=True,text=True)
            if check.returncode==0 and check.stdout.strip():
                current=json.loads(check.stdout)
                if '8443'in json.dumps(current):raise RuntimeError('Tailscale Serve 8443번 설정이 이미 있습니다. 기존 서비스를 확인한 뒤 수동으로 연결하세요.')
            dns=info.get('Self',{}).get('DNSName','').rstrip('.')
            if not dns:raise RuntimeError('Tailscale 기기 이름을 확인할 수 없습니다. MagicDNS 설정을 확인하세요.')
            tunnel=subprocess.Popen([binary,'serve','--https=8443',f'http://127.0.0.1:{args.port}'])
            url=f'https://{dns}:8443';print('내 Tailscale 기기에서 사용할 주소:',url)
            print('HTTPS 활성화 안내가 나오면 표시된 Tailscale 설정 화면에서 완료하세요.')
        elif args.mode=='tunnel':
            binary=find_program('cloudflared')
            if not binary:
                from install_tunnel import install
                binary=str(install())
            tunnel=subprocess.Popen([binary,'tunnel','--url',f'http://127.0.0.1:{args.port}','--no-autoupdate'],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace')
            def read_tunnel():
                for line in tunnel.stdout:
                    match=re.search(r'https://[a-z0-9-]+\.trycloudflare\.com',line)
                    if match:
                        remote=match.group();write_connection('tunnel',remote)
                        print('\n집 밖 기기 접속 주소:',remote,flush=True)
                        print('가계부 접속 암호를 입력해야 기록을 볼 수 있습니다.',flush=True)
                    elif 'ERR'in line:print(line.strip(),flush=True)
            threading.Thread(target=read_tunnel,daemon=True).start()
            print('임시 HTTPS 주소를 발급하는 중입니다. 주소는 실행할 때 바뀔 수 있어요.')
        if args.mode!='tunnel':write_connection(args.mode,url)
        print('서버 PC와 이 창을 켜 두세요. 종료하려면 Ctrl+C.',flush=True)
        while app.poll()is None:
            if stop_request.exists():
                stop_request.unlink(missing_ok=True)
                break
            if tunnel and tunnel.poll()is not None:raise RuntimeError('외부 접속 연결이 종료되었습니다. 다시 실행해 주세요.')
            time.sleep(.5)
    except KeyboardInterrupt:print('\n종료합니다.')
    except (RuntimeError,subprocess.SubprocessError,ValueError)as error:print('\n연결을 마치지 못했습니다:',error)
    finally:
        write_connection(args.mode,'')
        if tunnel and tunnel.poll()is None:
            tunnel.terminate()
            try:tunnel.wait(5)
            except subprocess.TimeoutExpired:tunnel.kill()
        if app.poll()is None:
            app.terminate()
            try:app.wait(5)
            except subprocess.TimeoutExpired:app.kill()

if __name__=='__main__':main()
