"""Synthetic isolated CLI integration tests. No network or personal records."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import finance
import review
from test_review import CFG


class AnalystTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.private = self.root/'private'
        self.private.mkdir()
        (self.private/'settings.json').write_text(json.dumps(CFG))
        rows = [('2027-01-01','Revolut','Shop','€',-500),
                ('2027-02-01','Revolut','Shop','€',-700),
                ('2027-02-02','Revolut','Unknown','£',-100),
                ('2027-02-03','Current','PAYROLL','€',100000),
                ('2027-02-04','Current','RENT','€',-50000),
                ('2027-02-05','Savings','Deposit','€',5000),
                ('2027-02-06','Broker','Deposit','€',1000)]
        for mock in (patch.object(review,'ROOT',self.root),
                     patch.object(review,'PRIVATE',self.private),
                     patch.object(review,'load',return_value=(rows,{'Current':'2027-02-28'})),
                     patch.object(review.broker.os,'getenv',side_effect=AssertionError('online access'))):
            mock.start()
            self.addCleanup(mock.stop)

    def cli(self,command,data=None,fail=False):
        out = StringIO()
        with patch.object(sys,'argv',['finance.py',*command.split()]), \
             patch.object(sys,'stdin',StringIO(json.dumps(data))), redirect_stdout(out):
            status = finance.main()
        obj = json.loads(out.getvalue())
        if fail:
            self.assertEqual(status,1)
            return obj['error']
        self.assertEqual(status,0,obj)
        return obj['result']

    def test_compare(self):
        self.assertEqual(self.cli('status')['months'],['2027-01','2027-02'])
        report = self.cli('compare 2027-02 --against 2027-01')
        self.assertEqual(self.cli('trends 2027-02')['delta']['spend'],50320)
        self.assertEqual(report['after']['spend'],50820)
        self.assertEqual(report['after']['pay_margin_pct'],49.18)
        self.assertEqual(report['category_delta']['Food'],200)
        self.assertIsNone(report['change_pct']['pay'])
        self.assertIn('Savings',report['after']['missing_cutoffs'])
        self.assertEqual(self.cli('recurring 2027-02')[0]['total'],1200)

    def test_edit(self):
        row = self.cli('transactions 2027-02 --unresolved')['rows'][0]
        self.assertNotIn('description',row)
        self.assertEqual(row['amount'],-120)
        update = {row['id']:'Work'}
        cmd = 'categorize 2027-02'
        self.assertEqual(self.cli(cmd,update)['after']['spend'],50700)
        self.cli(cmd+' --apply',dict(update,missing='Food'),fail=True)
        self.assertFalse((self.private/'overrides.json').exists())
        self.cli(cmd+' --apply',update)
        self.assertEqual(self.cli('summary 2027-02')['spend'],50700)
        self.cli(cmd+' --apply',{row['id']:None})
        self.assertEqual(self.cli('summary 2027-02')['spend'],50820)

    def test_memory(self):
        self.cli('remember',{'text':'Fixed utilities'})
        self.assertEqual(self.cli('memory')['context'][0]['text'],'Fixed utilities')
        for n in (1,2):
            self.assertEqual(self.cli('save-review 2027-02',{'text':'<test>'})['version'],n)
        self.assertEqual(len(self.cli('memory 2027-02')['reviews']),2)
        self.cli('dashboard')
        self.assertIn('&lt;test&gt;', (self.root/'Monthly-Review.html').read_text())

    def test_simulation(self):
        data = dict(pay=100000,spend=85000,saved=20000,invested=5000)
        self.assertEqual(self.cli('simulate',data)['buffer'],-10000)
        self.cli('simulate',dict(data,pay=1.5),fail=True)
