"""Rebuild the local report from scratch. No financial data in the repository."""
import calendar
import json
import os
from collections import Counter, defaultdict
from decimal import Decimal, ROUND_HALF_UP
from html import escape
from pathlib import Path
import broker
from statements import load

ROOT = Path(__file__).resolve().parent.parent
PRIVATE = ROOT/'private'


def classify(account, name, value, cfg):
    upper = name.upper()
    if account == 'Broker':
        return 'Invested'
    if account == 'Savings':
        return 'Saved'
    if account == 'Current':
        if upper.startswith(cfg['pay_prefix']) and value > 0:
            return 'Pay'
        if upper.startswith('RENT') and value < 0:
            return 'Housing'
        if upper.startswith(('VDP-REVOLUT','VDP-TRADING 212')) or (
                upper == cfg['own_transfer'] and value < 0):
            return 'Transfer'
        if upper.startswith('*MOBI') and any(w in upper for w in ('SAVING','SAVER','LONDON TRIP')):
            return 'Transfer'
        if upper.startswith('WS EXPS'):
            return 'Work credit'
        if upper.startswith(('ACCOUNT FEE','FEES REFUNDED')):
            return 'Bank fees'
    if account == 'Revolut':
        if upper.startswith(('APPLE PAY TOP-UP','OPEN BANKING TOP-UP','EXCHANGED TO','EXCHANGED FROM')):
            return 'Transfer'
        if upper.startswith(('TRANSFER TO ','TRANSFER FROM ','PAYMENT FROM ','TO ')):
            return 'Check debit' if value < 0 else 'Check credit'
        if name.lower() in cfg['merchants']:
            return cfg['merchants'][name.lower()]
    return 'Check debit' if value < 0 else 'Check credit'


def analyse(rows, cfg, baseline, overrides):
    months = defaultdict(Counter)
    details = defaultdict(list)
    for month, values in baseline.items():
        months[month].update(values)
    ids = Counter()
    for day, account, name, cur, value in rows:
        month = day[:7]
        if month < '2027-01' and month not in baseline:
            continue
        category = classify(account, name, value, cfg)
        if month in baseline and category not in ('Pay','Saved','Invested'):
            continue
        identity = (day, account, name, cur, value)
        ids[identity] += 1
        key = json.dumps([*identity,ids[identity]], ensure_ascii=False)
        category = overrides.get(key) or category
        amount = value if cur=='€' else int((Decimal(cfg['gbp_eur'])*value).quantize(1,ROUND_HALF_UP))
        m = months[month]
        if month not in baseline:
            details[month].append((key, day, account, name, amount, category))
        if category in ('Pay','Saved','Invested'):
            m[category] += amount
        elif category == 'Housing':
            utilities = cfg['utilities']*100
            m['Rent'] += -amount - utilities
            m['Utilities'] += utilities
        elif category not in ('Transfer','Work credit','Work','Check credit','Other income'):
            m[category] -= amount
    for month, pay in cfg.get('missing_pay', {}).items():
        if month in months and not months[month]['Pay']:
            months[month]['Pay'] = pay
    return months, details


def eur(v):
    return f'{"−" if v < 0 else ""}€{abs(v)/100:,.2f}'


def table(head, rows):
    return ('<div class="scroll"><table><thead><tr>' +
            ''.join(f'<th>{escape(h)}</th>' for h in head) + '</tr></thead><tbody>' +
            ''.join('<tr>'+''.join(f'<td>{escape(str(x))}</td>' for x in row)+'</tr>' for row in rows)
            + '</tbody></table></div>')


def metrics(m):
    pay, saved, invested = [m[k] for k in ('Pay','Saved','Invested')]
    spending = sum(m.values())-pay-saved-invested
    return pay, spending, pay-spending, saved, invested


def targets(cfg, month):
    def cents(value):
        return int((Decimal(str(value))*100).quantize(1, ROUND_HALF_UP))
    return dict(spend=cents(cfg['monthly_budget'])+cents(cfg['extras'].get(month,0)),
                saved=cents(cfg.get('savings_targets',{}).get(month,cfg['savings_goal'])),
                invested=cents(cfg['invest_goal']))


def render(months, details, cfg, ends, source, notes=None):
    if not months:
        raise ValueError('No supported transactions found')
    latest = max(months)
    active = [m for m in sorted(months) if m.startswith(latest[:4])]
    totals = [sum(col) for col in zip(*(metrics(months[m]) for m in active))]
    pay, spent, left, saved, invested = totals
    title = f'{active[0]} — {latest}'
    html = """<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Monthly review</title><style>
*{box-sizing:border-box}body{max-width:970px;margin:32px auto;padding:0 4%;background:#f7f7f2;color:#163b35;font:16px/1.5 system-ui;font-variant-numeric:tabular-nums}
header{background:#123d35;color:white;border-radius:20px;padding:5%;margin:24px 0}
h1{font-size:clamp(28px,5vw,47px);line-height:1.12;letter-spacing:-.04em;margin:15px 0;color:#d4f592}
nav{display:flex;justify-content:space-between}a{color:inherit}.scroll{overflow:auto}table{width:100%;border-collapse:collapse;font-size:14px}td,th{white-space:nowrap;padding:10px 6px;text-align:right;border-bottom:1px solid #d6dfdb}td:first-child,th:first-child{text-align:left}
summary{font-weight:650;cursor:pointer}details{background:white;padding:16px;margin:10px 0;border-radius:10px}small{color:#48635a}.flag{color:#9a411c}progress{accent-color:#21755c;width:100%}h2{margin-bottom:5px}
</style><nav><b>Monthly review</b><a href="Money-Wrapped.html">2026 &amp; plan</a></nav>"""
    html += f'<header>{title} · {len(active)} months recorded<h1>{eur(abs(left))} {"left from pay" if left>=0 else "spent above pay"}</h1>Average spending {eur(round(spent/len(active)))}/month · Net savings transfers {eur(saved)} · Net invested {eur(invested)}</header>'
    html += '<small>Statement cutoffs · '+ ' · '.join(f'{k} {v}' for k,v in ends.items()) + f' · Trading 212 {source}</small>'
    if latest < '2027-01':
        html += '<p>2026 baseline · Add January bank PDFs to begin tracking 2027.</p>'
    html += '<h2>Cash flow</h2>'+table(['Month','Net pay','Spending','Pay less spend','To savings','To broker'],
        [[month,*map(eur,metrics(m))] for month,m in sorted(months.items(), reverse=True)])
    html += '<p><small>Estimates. Savings and broker deposits are transfers. Missing data can appear as zero. Check statement dates and unresolved entries before relying on totals.</small></p>'
    for month,m in sorted(months.items(), reverse=True):
        year,num = map(int,month.split('-'))
        end = month+'-'+str(calendar.monthrange(year,num)[1])
        pending = [a for a in ('Current','Savings','Revolut','Broker') if ends.get(a,'') < end]
        checks = [r for r in details[month] if r[-1] in ('Check credit','Check debit','Work credit')]
        status = (f' · {len(checks)} to review' if checks else '') + (' · partial' if pending else '')
        html += f'<details {"open" if month==latest else ""}><summary>{month}{status}</summary>'
        if (notes or {}).get(month):
            note = notes[month][-1]
            html += '<h3>Analyst review</h3>'
            if note['metrics'] != list(metrics(m)) or note['categories'] != dict(m):
                html += '<p class="flag">Figures changed since this review.</p>'
            html += '<p style="white-space:pre-wrap">'+escape(note['text'])+'</p>'
        if pending:
            html += '<p class="flag">Month-end coverage missing for '+', '.join(pending)+'</p>'
        if month >= '2027-01':
            if not m['Pay'] or not m['Rent']:
                html += '<p class="flag">Check for missing salary or rent before closing this month.</p>'
            plan = targets(cfg,month)
            html += table(['Target','Actual','Plan','Actual − plan'],
                [[label,eur(v),eur(goal),eur(v-goal)] for label,v,goal in [
                ('Spending',metrics(m)[1],plan['spend']),('Savings',m['Saved'],plan['saved']),
                ('Investments',m['Invested'],plan['invested'])]])
        html += table(['Personal spending','Net cost'],[(k,eur(v)) for k,v in m.most_common()
                      if k not in ('Pay','Saved','Invested') and v])
        if details[month]:
            html += '<details><summary>Transactions · unresolved first</summary>'+table(
                ['Date','Source','Entry','EUR','Category'], [(d,a,n,eur(v),c) for _,d,a,n,v,c in
                checks+[x for x in details[month] if x not in checks]])+'</details>'
        html += '</details>'
    return html + f'<small>Reviewed 2026 categories retained. GBP estimate €{escape(str(cfg["gbp_eur"]))} per £1. Unknown debits included, unknown credits excluded. Work credits need matching. Cutoffs do not detect gaps between files.</small></html>'


def dataset(online=False):
    os.umask(0o077)
    PRIVATE.mkdir(mode=0o700,exist_ok=True)
    cfg = json.loads((PRIVATE/'settings.json').read_text())
    baseline = json.loads((PRIVATE/'baseline.json').read_text()) if (PRIVATE/'baseline.json').exists() else {}
    rows, ends = load(ROOT/'statements')
    api, cutoff, source = broker.sync(PRIVATE, online=online)
    if api is not None:
        # Preserve reviewed PDF history. Never add API and PDF deposits for the same period.
        rows = [r for r in rows if r[1]!='Broker' or r[0]<'2027-01-01']
        rows += [r for r in api if r[0]>='2027-01-01']
        ends['Broker'] = cutoff
    overrides = PRIVATE/'overrides.json'
    corrections = json.loads(overrides.read_text()) if overrides.exists() else {}
    return sorted(rows),cfg,baseline,corrections,ends,source


def publish(data, months, details):
    rows,cfg,baseline,corrections,ends,source = data
    memory = PRIVATE/'analyst.json'
    notes = json.loads(memory.read_text())['reviews'] if memory.exists() else {}
    report = render(months,details,cfg,ends,source,notes)
    overrides = PRIVATE/'overrides.json'
    if not overrides.exists():
        overrides.write_text('{}')
    keys = {key:corrections.get(key,'') for entries in details.values() for key,*_ in entries}
    (PRIVATE/'entries.json').write_text(json.dumps(keys,indent=2,ensure_ascii=False))
    output = ROOT/'Monthly-Review.html'
    tmp = output.with_suffix('.tmp')
    tmp.write_text(report)
    tmp.replace(output)
    return output


def main():
    data = dataset(online=True)
    rows,_,_,_,ends,source = data
    output = publish(data, *analyse(*data[:4]))
    print(f'{len(rows)} entries · Trading 212 {source} · {ends}')
    print(output)


if __name__ == '__main__':
    main()
