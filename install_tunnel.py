"""Portable cloudflared from Cloudflare's official GitHub release, digest checked."""
import hashlib
import json
from pathlib import Path
import platform
import urllib.request

def install():
    if platform.system()!='Windows' or platform.machine().lower()not in ('amd64','x86_64'):
        raise RuntimeError('자동 내려받기는 Windows x64용입니다. 공식 문서에서 cloudflared를 설치해 주세요.')
    folder=Path(__file__).resolve().parent/'tools';folder.mkdir(exist_ok=True)
    request=urllib.request.Request('https://api.github.com/repos/cloudflare/cloudflared/releases/latest',headers={'User-Agent':'hanjul-ledger-setup'})
    with urllib.request.urlopen(request,timeout=30)as response:release=json.load(response)
    asset=next(a for a in release['assets']if a['name']=='cloudflared-windows-amd64.exe')
    expected=asset.get('digest','')
    if not expected.startswith('sha256:'):raise RuntimeError('공식 릴리스의 SHA-256 값을 확인하지 못했습니다. 수동 설치해 주세요.')
    url=asset['browser_download_url']
    if not url.startswith('https://github.com/cloudflare/cloudflared/releases/download/'):
        raise RuntimeError('공식 Cloudflare 다운로드 주소가 아닙니다.')
    target=folder/'cloudflared.exe'
    if target.exists()and hashlib.sha256(target.read_bytes()).hexdigest()==expected[7:]:return target
    print('Cloudflare 공식 실행 파일을 이 프로젝트의 tools 폴더에 내려받습니다. 시스템에는 설치하지 않습니다.',flush=True)
    temporary=folder/'cloudflared.download'
    with urllib.request.urlopen(url,timeout=90)as response,temporary.open('wb')as file:
        while chunk:=response.read(1024*1024):file.write(chunk)
    if hashlib.sha256(temporary.read_bytes()).hexdigest()!=expected[7:]:
        temporary.unlink();raise RuntimeError('다운로드 파일의 SHA-256 값이 다릅니다.')
    temporary.replace(target);print('SHA-256 확인 완료:',release['tag_name'],flush=True)
    return target

if __name__=='__main__':print(install())
