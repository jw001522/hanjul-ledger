from database import data_dir
target=data_dir()/'stop.request';target.parent.mkdir(parents=True,exist_ok=True)
target.write_text('stop',encoding='utf-8')
print('이 프로젝트의 서버에 종료를 요청했습니다. 지출 DB는 그대로 유지됩니다.')
