"""Local JSON tools for a human or model conducting a finance review."""
import argparse
import calendar
from collections import Counter, defaultdict
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
import os
import re
import sys
import tempfile

import review

FIELDS = ('pay', 'spend', 'pay_less_spend', 'saved', 'invested')
CHECK = ('Check credit', 'Check debit', 'Work credit')
LOCKED = ('Saved', 'Invested')
TOOLS = ('status','summary','trends','transactions','compare','recurring','simulate',
         'categorize','memory','remember','save-review','dashboard','sync')


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def write_json(path, obj):
    with tempfile.NamedTemporaryFile('w',dir=path.parent,delete=False) as f:
        json.dump(obj,f,ensure_ascii=False,indent=2)
    os.replace(f.name,path)


def row_id(key):
    return hashlib.sha256(key.encode()).hexdigest()[:20]


def ratio(n,d):
    if d <= 0:
        return None
    return float((Decimal(n)*100/d).quantize(Decimal('0.01'),ROUND_HALF_UP))


def summary(month, months, cfg, details, ends):
    m = months[month]
    pay, spend, left, saved, invested = review.metrics(m)
    result = dict(zip(FIELDS, review.metrics(m)))
    year, number = map(int,month.split('-'))
    end = month+'-'+str(calendar.monthrange(year,number)[1])
    result.update(month=month, pay_margin_pct=ratio(left,pay),
                  net_savings_transfer_pct=ratio(saved,pay),
                  investment_deposit_pct=ratio(invested,pay),
                  categories={k:v for k,v in m.most_common() if k not in (*LOCKED,'Pay')},
                  missing_cutoffs=[a for a in ('Revolut','Current','Savings','Broker')
                                   if ends.get(a,'') < end],
                  unresolved=dict(Counter(r[-1] for r in details.get(month,[]) if r[-1] in CHECK)),
                  missing_expected=[k for k in ('Pay','Rent') if not m[k]])
    if month >= '2027-01':
        plan = review.targets(cfg,month)
        result['targets'] = plan
        result['actual_minus_target'] = {k:result[k]-v for k,v in plan.items()}
    return result


def entries(details, month, names=False):
    for key,day,account,name,value,cat in details.get(month,[]):
        item = dict(id=row_id(key),date=day,account=account,amount=value,category=cat)
        if names:
            item['description'] = name
        yield item


def recurring(details, month, names):
    groups = defaultdict(list)
    for period,rows in details.items():
        if period > month:
            continue
        for key,day,account,name,value,cat in rows:
            if value < 0 and cat not in ('Transfer','Work',*LOCKED):
                groups[account,name.casefold().strip()].append((day,-value,cat))
    result = []
    for (account,name),rows in groups.items():
        rows.sort()
        periods = {day[:7] for day,_,_ in rows}
        if len(periods)<2 or month not in periods:
            continue
        values = [v for _,v,_ in rows]
        result.append(dict(merchant=name if names else row_id(account+'|'+name),
                           category=rows[-1][-1],months=sorted(periods),count=len(rows),
                           total=sum(values),latest=values[-1],minimum=min(values),maximum=max(values),
                           once_per_observed_month=len(rows)==len(periods)))
    return sorted(result,key=lambda r:-r['total'])


def simulate(values):
    require(set(values)=={'pay','spend','saved','invested'},'Supply pay, spend, saved and invested')
    require(all(type(v) is int and v>=0 for v in values.values()),'Use nonnegative integer cents')
    capacity = values['pay']-values['spend']-values['invested']
    return dict(inputs=values,buffer=capacity-values['saved'],max_savings=max(0,capacity),
                shortfall_without_savings=max(0,-capacity))


def run(args, payload):
    tool, month = args.tool,args.month
    if tool=='simulate':
        return simulate(payload)
    memory_file = review.PRIVATE/'analyst.json'
    memory = json.loads(memory_file.read_text()) if memory_file.exists() else dict(context=[],reviews={})
    if tool=='memory':
        if month:
            return dict(context=memory['context'],reviews=memory['reviews'].get(month,[]))
        return dict(context=memory['context'],review_months=sorted(memory['reviews']))
    if tool in ('save-review','remember'):
        note = payload.get('text')
        require(isinstance(note,str) and 0<len(note.strip())<=6000,'Provide 1–6000 characters in text')
        record = dict(text=note,at=datetime.now(timezone.utc).isoformat())
        if tool=='remember':
            memory['context'].append(record)
            write_json(memory_file,memory)
            return dict(saved=True)
    data = review.dataset(online=tool=='sync')
    rows,cfg,baseline,overrides,ends,source = data
    months,details = review.analyse(*data[:4])
    if tool in ('status','sync'):
        return dict(months=sorted(months),cutoffs=ends,broker=source,
                    aggregate_only=sorted(baseline),gbp_eur=cfg['gbp_eur'])
    if tool=='dashboard':
        return dict(report=review.publish(data,months,details).name)
    require(month in months,'Select a recorded YYYY-MM from status')
    def describe(period):
        return summary(period,months,cfg,details,ends)
    if tool=='summary':
        return describe(month)
    if tool=='trends':
        prior = sorted(p for p in months if p < month)[-3:]
        require(prior,'Need an earlier recorded month')
        current = describe(month)
        history = [describe(p) for p in prior]
        def average(values):
            return int((Decimal(sum(values))/len(values)).quantize(1,ROUND_HALF_UP))
        means = {k:average([item[k] for item in history]) for k in FIELDS}
        names = sorted(set().union(*(item['categories'] for item in history+[current])))
        drivers = []
        for name in names:
            avg = average([item['categories'].get(name,0) for item in history])
            actual = current['categories'].get(name,0)
            drivers.append(dict(category=name,average=avg,current=actual,
                                delta=actual-avg,change_pct=ratio(actual-avg,avg)))
        return dict(prior_months=prior,prior_missing_cutoffs={p['month']:p['missing_cutoffs'] for p in history},
                    averages=means,current=current,delta={k:current[k]-means[k] for k in FIELDS},
                    drivers=sorted(drivers,key=lambda x:-abs(x['delta'])))
    if tool=='compare':
        require(args.against in months,'Use --against YYYY-MM')
        before,after = describe(args.against),describe(month)
        categories = before['categories'].keys() | after['categories'].keys()
        changes = {k:after['categories'].get(k,0)-before['categories'].get(k,0)
                   for k in sorted(categories)}
        return dict(before=before,after=after,delta={k:after[k]-before[k] for k in FIELDS},
                    change_pct={k:ratio(after[k]-before[k],before[k]) for k in FIELDS},
                    category_delta=dict(sorted(changes.items(),key=lambda x:-abs(x[1]))))
    if tool=='save-review':
        record.update(metrics=list(review.metrics(months[month])),categories=dict(months[month]))
        versions = memory['reviews'].setdefault(month,[])
        versions.append(record)
        write_json(memory_file,memory)
        return dict(month=month,version=len(versions))
    require(month not in baseline,'Reviewed baseline has aggregate categories only')
    if tool=='recurring':
        return recurring(details,month,args.names)
    if tool=='transactions':
        matches = [r for r in entries(details,month,args.names)
                   if (not args.unresolved or r['category'] in CHECK)
                   and (not args.category or r['category']==args.category)]
        matches.sort(key=lambda r:-abs(r['amount']))
        return dict(count=len(matches),rows=matches[args.offset:args.offset+args.limit])
    require(tool=='categorize' and payload,'Supply an object mapping transaction IDs to categories')
    keys = {row_id(r[0]):r for r in details[month]}
    modified = overrides.copy()
    for ident,label in payload.items():
        require(ident in keys,'Unknown ID for this month')
        key,_,account,_,amount,_ = keys[ident]
        require(account in ('Current','Revolut'),'Savings and broker flows are protected')
        if label is None:
            modified.pop(key,None)
            continue
        require(isinstance(label,str) and re.fullmatch(r'[\w &/().+-]{1,60}',label)
                and label.strip()==label and label not in LOCKED,'Invalid category')
        require(label!='Pay' or amount>0,'Pay must be a credit')
        require(label!='Housing' or -amount>=cfg['utilities']*100,'Invalid housing payment')
        modified[key]=label
    revised, revised_details = review.analyse(rows,cfg,baseline,modified)
    if args.apply:
        write_json(review.PRIVATE/'overrides.json',modified)
    return dict(applied=args.apply,before=describe(month),
                after=summary(month,revised,cfg,revised_details,ends))


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('tool',choices=TOOLS)
    parser.add_argument('month',nargs='?')
    parser.add_argument('--against')
    parser.add_argument('--category')
    parser.add_argument('--names',action='store_true')
    parser.add_argument('--unresolved',action='store_true')
    parser.add_argument('--apply',action='store_true')
    parser.add_argument('--limit',type=int,default=30)
    parser.add_argument('--offset',type=int,default=0)
    args = parser.parse_args()
    try:
        require(0<args.limit<=200 and args.offset>=0,'Limit 1–200 and offset >= 0')
        payload = json.load(sys.stdin) if args.tool in ('remember','save-review','categorize','simulate') else {}
        require(isinstance(payload,dict),'Expected a JSON object')
        result = run(args,payload)
        print(json.dumps(dict(currency='EUR',unit='cents',result=result),ensure_ascii=False))
        return 0
    except (ValueError, KeyError, OSError, TypeError) as error:
        print(json.dumps(dict(error=str(error) if type(error)==ValueError else type(error).__name__)))
        return 1


if __name__=='__main__':
    sys.exit(main())
