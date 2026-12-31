from io import BytesIO
import json
import unittest
from unittest.mock import patch
from pathlib import Path
from broker import history, deposits
from review import analyse, metrics, render
from statements import load, revolut, aib

CFG = dict(pay_prefix='PAYROLL', own_transfer='SELF', merchants={'shop':'Food'},
           utilities=20, gbp_eur='1.20', monthly_budget=900, extras={},
           savings_goal=50, invest_goal=10)


class TestReview(unittest.TestCase):
    def test_api(self):
        item = dict(dateTime='2027-01-03T13:00:00Z', type='DEPOSIT',
                    currency='EUR', amount=30, reference='a')
        pages = iter([dict(items=[item], nextPagePath='/api/v0/equity/history/transactions?cursor=2'),
                      dict(items=[item,dict(item,reference='b',type='WITHDRAW',amount=5)])])
        def request(req,timeout):
            self.assertEqual(req.get_method(),'GET')
            self.assertTrue(req.full_url.startswith('https://live.trading212.com/'))
            return BytesIO(json.dumps(next(pages)).encode())
        events = history('test','test',request,lambda _:None)
        self.assertEqual(sum(r[4] for r in deposits(events)),2500)

    def test_untrusted_pagination(self):
        with self.assertRaises(ValueError):
            history('x','y',lambda *a,**k:BytesIO(b'{"items":[],"nextPagePath":"https://example.org"}'))

    def test_review(self):
        rows = [('2027-01-10',account,name,'€',v) for account,name,v in [
            ('Current','PAYROLL',100000),('Current','RENT',-60000),
            ('Current','SELF',-10000),('Revolut','Open banking top-up',10000),
            ('Savings','Deposit',5000),('Broker','DEPOSIT',1000),
            ('Revolut','Shop',-1300),('Revolut','Shop',300),
            ('Revolut','<script>',-100),('Revolut','Friend',200)]]
        months, details = analyse(rows, CFG, {}, {})
        m = months['2027-01']
        self.assertEqual(metrics(m),(100000,61100,38900,5000,1000))
        self.assertEqual(m['Rent'],58000)
        self.assertEqual(m['Utilities'],2000)
        self.assertNotIn('<script>',render(months, details, CFG, {}, 'fixture'))
        self.assertEqual(analyse(rows,CFG,{}, {details['2027-01'][-2][0]:'Work'})[0]['2027-01']['Check debit'],0)

    def test_baseline(self):
        m,_ = analyse([],dict(CFG,missing_pay={'2026-10':500}),{'2026-10':{'Food':400}}, {})
        self.assertEqual(metrics(m['2026-10'])[2],100)

    def test_revolut(self):
        text = """ Total €20.00 €2.00 €0.00 €18.00
Account transactions from 1 January 2027 to 31 January 2027
 3 Jan 2027   Shop    €1.00    €19.00
 3 Jan 2027   Shop    €1.00    €18.00"""
        self.assertEqual(len(revolut(text)[0]),2)
        with self.assertRaises(ValueError):
            revolut(text.replace('€19.00','€15.00'))
        with patch.object(Path,'glob',return_value=[Path('a.pdf'),Path('b.pdf')]), \
             patch('statements.subprocess.check_output',return_value=text), \
             patch('statements.trading',return_value=([],'')),patch('statements.aib',return_value=([],'')):
            self.assertEqual(len(load(Path('.'))[0]),2)

    def test_aib(self):
        text = 'Statement    31 Jan 2027\n'+'1 Jan 2027 BALANCE FORWARD'.ljust(110)+'100.00\n'
        text += '2 Jan 2027 SHOP'.ljust(77)+'10.00'.ljust(33)+'90.00'
        self.assertEqual(aib(text,'Current')[0][0][-1],-1000)
        with self.assertRaises(ValueError):
            aib(text.replace('90.00','95.00'),'Current')

    def test_archive(self):
        from datetime import datetime, timezone
        from tempfile import TemporaryDirectory
        from broker import archive
        calls = []
        def request(req,timeout):
            calls.append(req)
            if req.data:
                self.assertEqual(json.loads(req.data)['timeFrom'],'2027-01-01T00:00:00.000Z')
                return BytesIO(b'{"reportId":21}')
            if req.full_url.endswith('exports'):
                return BytesIO(b'[{"reportId":21,"status":"Finished","downloadLink":"https://example.org/a"}]')
            self.assertFalse(req.has_header('Authorization'))
            return BytesIO(b'Action,Time,Total\n')
        with TemporaryDirectory() as folder:
            for _ in range(2):
                archive(Path(folder),'test','test',datetime(2027,2,1,tzinfo=timezone.utc),request,lambda _:None)
            self.assertTrue((Path(folder)/'activity-2027-01.csv').exists())
            self.assertEqual(len(calls),3)
