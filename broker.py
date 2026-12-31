"""Trading 212 Invest. History and CSV reports only, no order endpoints."""
from base64 import b64encode
from datetime import datetime, timezone
from decimal import Decimal
import json
import subprocess
import sys
import os
import time
from urllib.request import build_opener, HTTPRedirectHandler, Request

HOST = 'https://live.trading212.com'
PATH = '/api/v0/equity/history/transactions'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def history(key, secret, get=build_opener(NoRedirect).open, pause=time.sleep):
    auth = b64encode(f'{key}:{secret}'.encode()).decode()
    path = PATH + '?limit=50'
    seen = set()
    events = {}
    while path:
        if path.startswith('/equity/'):
            path = '/api/v0' + path
        if not path.startswith(PATH + '?') or path in seen:
            raise ValueError('Unexpected Trading 212 pagination')
        if seen:
            pause(3.2)
        seen.add(path)
        req = Request(HOST + path, headers={'Authorization': 'Basic ' + auth})
        with get(req, timeout=30) as response:
            page = json.load(response, parse_float=Decimal)
        for event in page['items']:
            ref = event['reference']
            if not ref or (ref in events and events[ref] != event):
                raise ValueError('Missing or conflicting transaction reference')
            events[ref] = event
        path = page.get('nextPagePath')
    return list(events.values())


def deposits(events):
    rows = []
    for e in events:
        if e['type'] not in ('DEPOSIT', 'WITHDRAW'):
            continue
        if e['currency'] != 'EUR':
            raise ValueError('Broker cash flows must be in EUR')
        day = datetime.fromisoformat(e['dateTime'].replace('Z','+00:00')).astimezone(timezone.utc).date()
        amount = abs(int(Decimal(str(e['amount'])) * 100))
        rows.append((day.isoformat(), 'Broker', e['type'], '€',
                     amount if e['type'] == 'DEPOSIT' else -amount))
    return rows


def sync(folder, *, online=True):
    if not online:
        return cached(folder)
    key, secret = os.getenv('T212_KEY'), os.getenv('T212_SECRET')
    if not key and not secret and sys.platform == 'darwin' and (folder/'use-keychain').exists():
        def read(account):
            return subprocess.check_output(
                ['security','find-generic-password','-s','finance-trading212','-a',account,'-w'],
                text=True).strip()
        key, secret = read('key'), read('secret')
    cache = folder/'trading212.json'
    if key or secret:
        if not (key and secret):
            raise ValueError('Set both T212_KEY and T212_SECRET')
        data = {'as_of': datetime.now(timezone.utc).date().isoformat(),
                'events': history(key, secret)}
        rows = deposits(data['events'])
        tmp = cache.with_suffix('.tmp')
        tmp.write_text(json.dumps(data, default=str))
        tmp.replace(cache)
        try:
            status = archive(folder,key,secret,datetime.now(timezone.utc))
        except (OSError,ValueError,KeyError,TypeError) as error:
            status = 'unavailable · check report permissions (' + type(error).__name__ + ')'
        return rows, data['as_of'], 'API · CSV ' + status
    return cached(folder)


def cached(folder):
    cache = folder/"trading212.json"
    if cache.exists():
        data = json.loads(cache.read_text())
        return deposits(data['events']), data['as_of'], 'cached API'
    return None, None, 'PDF only'


def archive(folder, key, secret, now, request=build_opener(NoRedirect).open, pause=time.sleep):
    """Retrieve the last completed UTC month's activity CSV once per month."""
    from datetime import timedelta
    from urllib.parse import urlsplit
    from urllib.error import URLError
    end = now.replace(day=1,hour=0,minute=0,second=0,microsecond=0) - timedelta(milliseconds=1)
    start = end.replace(day=1,hour=0,minute=0,second=0,microsecond=0)
    target = folder/f'activity-{start:%Y-%m}.csv'
    if target.exists():
        return 'already saved'
    state = target.with_suffix('.request')
    def reports(payload=None):
        auth = b64encode(f'{key}:{secret}'.encode()).decode()
        req = Request(HOST + '/api/v0/equity/history/exports',
                      data=json.dumps(payload).encode() if payload else None,
                      headers={'Authorization':'Basic '+auth,'Content-Type':'application/json'})
        with request(req,timeout=30) as reply:
            return json.load(reply)
    if not state.exists():
        fields = ['includeDividends','includeInterest','includeOrders','includeTransactions']
        result = reports({'timeFrom':start.isoformat(timespec='milliseconds').replace('+00:00','Z'),
                          'timeTo':end.isoformat(timespec='milliseconds').replace('+00:00','Z'),
                          'dataIncluded':dict.fromkeys(fields,True)})
        state.write_text(str(result['reportId']))
        pause(5)
    for attempt in range(2):
        if attempt:
            pause(61)
        item = next((r for r in reports() if str(r['reportId'])==state.read_text()),None)
        if not item or item['status'] in ('Canceled','Failed'):
            state.unlink()
            return 'report unavailable, retry on next run'
        if item['status']!='Finished':
            continue
        link = item['downloadLink']
        url = urlsplit(link)
        if url.scheme != 'https' or not url.hostname or url.username:
            raise ValueError('Invalid report URL')
        # Never send broker credentials to a signed download URL.
        try:
            with request(Request(link),timeout=45) as reply:
                content = reply.read()
        except URLError:
            state.unlink()
            return 'download failed, retry on next run'
        if not content.strip() or content.lstrip().startswith((b'<', b'{')):
            raise ValueError('Unexpected CSV response')
        temp = target.with_suffix('.part')
        temp.write_bytes(content)
        temp.replace(target)
        state.unlink()
        return 'saved '+target.name
    return 'processing, rerun later'
