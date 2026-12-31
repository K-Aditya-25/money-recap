"""Parse text-based PDF statements. All native amounts are signed cents."""
from collections import Counter
from datetime import datetime
from decimal import Decimal
import re
import subprocess


def cents(value):
    return int(Decimal(value.replace(',', '')) * 100)


def date(value):
    return datetime.strptime(value.replace('Sept ', 'Sep '), '%d %b %Y').date().isoformat()


def require(ok, message):
    if not ok:
        raise ValueError(message)


def revolut(text):
    rows = []
    summary = {}
    seen = Counter()
    end = None
    for line in text.splitlines():
        if line.strip().startswith('Total '):
            amounts = re.findall(r'([€£₹$])([\d,]+\.\d\d)', line)
            if len(amounts) == 4:
                currency = amounts[0][0]
                opening, out, inc, closing = [cents(a) for _, a in amounts]
                require(opening + inc - out == closing, 'Invalid Revolut totals')
                if currency in '€£':
                    summary[currency] = (out, inc)
                else:
                    require(not (out or inc), 'Unsupported active currency')
            elif 'AED' in line:
                require(not any(cents(n) for n in re.findall(r'[\d,]+\.\d\d', line)), 'Active AED')
        if line.startswith('Account transactions from '):
            end = datetime.strptime(line.split(' to ')[1].strip(), '%d %B %Y').date().isoformat()
        match = re.match(r'^\s*(\d+ \w+ \d{4})\s+(.+?)\s{2,}([€£])([\d,]+\.\d\d)\s+([€£])([\d,]+\.\d\d)\s*$', line)
        if not match:
            continue
        day, name, cur, value, _, balance = match.groups()
        amount = cents(value)
        # Compare with the running balance to identify refunds and top-ups.
        if cur not in seen:
            header = next(l for l in text.splitlines() if re.match(r'^\s*Total\s+' + cur, l))
            seen[cur] = cents(re.search(cur + r'([\d,]+\.\d\d)', header)[1])
        delta = cents(balance) - seen[cur]
        require(abs(delta) == amount, 'Revolut running balance mismatch on ' + day)
        seen[cur] = cents(balance)
        rows.append((date(day), 'Revolut', name.strip(), cur, delta))
    require('€' in summary and end, 'Missing Revolut summary or period')
    for cur, expected in summary.items():
        values = [r[4] for r in rows if r[3] == cur]
        require(expected == (-sum(v for v in values if v < 0), sum(v for v in values if v > 0)),
                'Revolut debit/credit mismatch ' + cur)
    return rows, end


def aib(text, account):
    rows = []
    balance = None
    checked = False
    end = None
    for line in text.splitlines():
        stamp = re.search(r'\s{3,}(\d+ [A-Za-z]+ \d{4})\s*$', line)
        if stamp:
            end = date(stamp[1])
        day = re.match(r'^\s*(\d+ [A-Za-z]+ \d{4})\s+', line)
        if day:
            current = date(day[1])
        for number in re.finditer(r'(?<!\S)([\d,]+\.\d\d)(dr)?(?=\s|$)', line, re.I):
            pos = number.end()
            if pos < 72:
                continue
            value = cents(number[1]) * (-1 if number[2] else 1)
            if pos > 106:
                if balance is None:
                    require('BALANCE FORWARD' in line, 'Missing opening balance')
                    balance = value
                require(balance == value, 'AIB running balance mismatch on ' + current)
                checked = True
            else:
                require(balance is not None, 'Missing AIB balance')
                name = line[day.end() if day else 0:number.start()].strip()
                delta = value if pos > 88 else -value
                balance += delta
                checked = False
                rows.append((current, account, name, '€', delta))
    require(checked and end, 'Incomplete AIB statement')
    return rows, end


def trading(text):
    section = text.split('\nTransactions\n')[-1].split('\nDividends')[0]
    rows = [(day, 'Broker', name.strip(), '€', cents(value))
            for day, name, value in re.findall(
                r'^(\d{4}-\d\d-\d\d) \d+:\d+:\d+\s+(.+?)\s+€(-?[\d,]+\.\d\d)\s*$', section, re.M)]
    for label, sign in [('Deposits', 1), ('Withdrawals', -1)]:
        total = re.search(label + r'\s+€([\d,]+\.\d\d)', text)
        require(total and cents(total[1]) == sum(abs(r[4]) for r in rows if r[4]*sign > 0),
                'Broker PDF mismatch for ' + label)
    end = re.search(r' to (\d\d\.\d\d\.\d{4})', text)[1]
    return rows, datetime.strptime(end, '%d.%m.%Y').date().isoformat()


def load(folder):
    all_rows = Counter()
    ends = {}
    for account, subdir in [('Current','AIB/Current'), ('Savings','AIB/Savings'),
                            ('Revolut','Revolut'), ('Broker','Investment')]:
        for path in sorted((folder/subdir).glob('*.[pP][dD][fF]')):
            text = subprocess.check_output(['pdftotext','-layout',str(path),'-'], encoding='utf8')
            try:
                if account == 'Broker':
                    rows, end = trading(text)
                elif account == 'Revolut':
                    rows, end = revolut(text)
                else:
                    rows, end = aib(text, account)
            except Exception as error:
                raise ValueError(f'{path.name}: {error}') from error
            ends[account] = max(ends.get(account, ''), end)
            # Union by multiplicity retains genuine identical purchases in a single export.
            all_rows |= Counter(rows)
    return sorted(all_rows.elements()), ends
