"""Pure Python input rules, shared by the UI, database and tests."""
import csv
import io
import re
from datetime import date, timedelta

CATEGORIES = ['식비', '카페·간식', '교통비', '쇼핑', '생활·고정비', '여가', '건강']
COLORS = ['#f58f71', '#e9b649', '#637af1', '#9b79e7', '#47b99b', '#ed82b1', '#45aaca']
CHAT_TEXT_LIMIT = 1200
CHAT_EXPENSE_LIMIT = 10
AMOUNT = re.compile(r'(\d[\d,]*(?:\.\d+)?)\s*(만\s*원?|천\s*원?|원)?')
RECORD_BREAK = re.compile(r'[\r\n;；]+')
ITEM_BREAK = re.compile(r'(?<!\d)[,，]|[,，](?!\d)|\s+(?:그리고|하고|이랑|/)\s+')
CONNECTOR = re.compile(r'^(?:그리고\s+|(?:하고|이랑|랑|와|과)\s+)')

def normalize(text):
    return re.sub(r'\s+', ' ', re.sub(r'[^가-힣a-z0-9\s]', ' ', text.lower())).strip()

def validate_record(record):
    result = dict(record)
    description = result.get('description')
    if not isinstance(description, str) or not description.strip() or len(description)>100:
        raise ValueError('사용 내역을 1~100자로 입력해 주세요.')
    result['description'] = description.strip()
    amount=result.get('amount')
    if type(amount) is not int or not 1<=amount<=100_000_000:
        raise ValueError('금액은 1원~1억 원의 정수여야 해요.')
    if result.get('category') not in CATEGORIES:
        raise ValueError('분류를 확인해 주세요.')
    value=result.get('date')
    if not isinstance(value,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',value):
        raise ValueError('날짜 형식을 확인해 주세요.')
    try: date.fromisoformat(value)
    except ValueError: raise ValueError('실제로 존재하는 날짜를 입력해 주세요.') from None
    return result

def parse_expense(text, selected_date=None):
    if len(text)>180: raise ValueError('한 번에 한 건을 짧게 입력해 주세요.')
    when=selected_date or date.today()
    if isinstance(when,str): when=date.fromisoformat(when)
    text=text.strip()
    if re.search(r'[-−]\s*\d',text): raise ValueError('현재는 지출만 지원해요. 환불·음수는 따로 기록할 수 없어요.')
    if text.startswith('어제'):
        when-=timedelta(days=1);text=re.sub(r'^어제\s*','',text)
    else: text=re.sub(r'^오늘\s*','',text)
    found=list(AMOUNT.finditer(text))
    if not found: raise ValueError('금액을 함께 적어 주세요. 예: 버스 1,550원')
    if len(found)!=1: raise ValueError('금액의 구분을 확인해 주세요. 여러 지출은 쉼표나 줄바꿈으로 나눠 주세요.')
    match=found[0];number,unit=match.group(1),match.group(2) or ''
    if ',' in number and not re.fullmatch(r'\d{1,3}(,\d{3})+(\.\d+)?',number):
        raise ValueError('금액의 쉼표 위치를 확인해 주세요.')
    from decimal import Decimal
    amount=Decimal(number.replace(',',''))*(10000 if unit.startswith('만') else 1000 if unit.startswith('천') else 1)
    if amount!=int(amount) or not 1<=amount<=100_000_000: raise ValueError('금액은 1원~1억 원의 정수로 적어 주세요.')
    description=re.sub(r'\s+',' ',text[:match.start()]+' '+text[match.end():]).strip()
    if len(normalize(description))<2 or len(description)>100: raise ValueError('사용 내역을 함께 적어 주세요. 예: 버스 1,550원')
    return {'description':description,'amount':int(amount),'date':when.isoformat()}


def expense_fragments(text):
    for line in RECORD_BREAK.split(text):
        # A comma within a description or between amount digits stays in place.
        chunks = []
        start = 0
        for separator in ITEM_BREAK.finditer(line):
            head = line[start:separator.start()]
            if AMOUNT.search(head) and normalize(AMOUNT.sub('', head)):
                chunks.append(head)
                start = separator.end()
        chunks.append(line[start:])
        for chunk in chunks:
            start = 0
            amounts = list(AMOUNT.finditer(chunk))
            for amount in amounts[:-1]:
                # A unit makes a boundary explicit in casual text with no punctuation.
                if amount[2] and chunk[start:amount.start()].strip():
                    yield chunk[start:amount.end()].strip()
                    start = amount.end()
            tail = chunk[start:].strip()
            if tail:
                yield tail


def parse_chat_expenses(text, selected_date):
    if len(text) > CHAT_TEXT_LIMIT:
        raise ValueError(f'메시지를 {CHAT_TEXT_LIMIT:,}자 이하로 적어 주세요.')
    try:
        anchor = date.fromisoformat(selected_date)
    except ValueError:
        raise ValueError('기록 날짜를 확인해 주세요.') from None
    fragments = list(expense_fragments(text))
    if not fragments:
        raise ValueError('사용 내역과 금액을 함께 적어 주세요. 예: 버스 1,550원')
    if len(fragments) > CHAT_EXPENSE_LIMIT:
        raise ValueError(f'한 메시지에 최대 {CHAT_EXPENSE_LIMIT}건까지 적을 수 있어요.')

    expenses, issues = [], []
    current_date = anchor
    for index, fragment in enumerate(fragments):
        if index:
            fragment = CONNECTOR.sub('', fragment)
        explicit_date = fragment.startswith(('어제', '오늘'))
        try:
            expense = parse_expense(fragment, anchor if explicit_date else current_date)
        except (ValueError, OverflowError) as error:
            message = str(error) if isinstance(error, ValueError) else '기록 날짜를 확인해 주세요.'
            issues.append((fragment, message))
        else:
            expenses.append(expense)
            current_date = date.fromisoformat(expense['date'])
    return expenses, issues

def records_csv(records):
    output=io.StringIO(newline='');writer=csv.writer(output)
    writer.writerow(['날짜','사용 내역','금액','분류','입력 기기'])
    for row in records:
        def safe(value):
            value=str(value)
            return "'"+value if value.startswith(('=','+','-','@','\t','\r')) else value
        writer.writerow([row['date'],safe(row['description']),row['amount'],row['category'],safe(row.get('device',''))])
    return ('\ufeff'+output.getvalue()).encode('utf-8')
