"""Offline test: python -IB test_role_tally.py. All mutations are in memory."""
import importlib.util
from pathlib import Path
import io
from contextlib import redirect_stdout, redirect_stderr
from unittest.mock import patch
import json
import unittest
from datetime import date
from copy import deepcopy

HERE = Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location('role_tally',HERE/'role_tally.py')
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)
source = m.read_log('example.ledger').decode('utf-8')
SAMPLE = [json.loads(line[len(m.PREFIX):]) for line in source.splitlines() if line.startswith(m.PREFIX)]


def run(rows, day=1, confirmed=True):
    text='ignored - TEAM {}\n'+'\n'.join(m.PREFIX+json.dumps(r) for r in rows)
    return m.tally(text,date(2001,1,day),confirmed,lambda r:bool(r))


class Tally(unittest.TestCase):
    def setUp(self):
        self.s=deepcopy(SAMPLE)

    def test_nine(self):
        self.assertEqual(len(self.s),9)
        t,issues,_,_=run(self.s)
        self.assertFalse(issues)
        self.assertEqual(list(t['汇报'].values()),[1,1,0,0,0,1,1,1])
        self.assertEqual(t['写验']['验等写'],3)
        self.assertEqual(t['写验']['未结'],1)
        self.assertEqual(t['写验']['写等验'],m.U)

    def test_duplicate(self):
        t,_,_,counts=run(self.s*2)
        self.assertEqual(counts,(9,9,0))
        self.assertEqual(t['汇报']['重要汇报'],1)
        with self.assertRaises(ValueError):
            run(self.s+[dict(self.s[0],writer='协调人')])

    def test_correction_refs(self):
        a=dict(self.s[5],eid='new',replaces='demo-6',original=False)
        self.assertEqual(run(self.s+[a])[0]['汇报']['发前独核'],m.U)
        b=dict(a,eid='new2',replaces='new',original=True)
        self.assertEqual(run(self.s+[a,b])[0]['汇报']['发前独核'],1)
        with self.assertRaises(ValueError):
            run(self.s+[a,dict(b,replaces='demo-6')])

    def test_late_followup(self):
        self.s[-1]['at']='2001-01-08T12:24+08:00'
        self.assertEqual(run(self.s)[0]['汇报']['其中已更正'],1)
        self.assertEqual(run(self.s,8)[0]['汇报']['事后回告'],0)

    def test_wait_missing_or_busy(self):
        t,issues,*_=run(self.s[:4]+self.s[5:])
        self.assertEqual(t['写验']['验等写'],m.U)
        self.assertIn('缺等止',issues[0])
        self.s[3]['free']=False
        self.assertEqual(run(self.s)[0]['写验']['验等写样本数'],0)

    def test_same_minute(self):
        self.s[5]['at']=self.s[6]['at']
        self.assertEqual(run(self.s)[0]['汇报']['发前独核'],m.U)
        self.s[5]['seq'],self.s[6]['seq']=1,2
        self.assertEqual(run(self.s)[0]['汇报']['发前独核'],1)

    def test_all_empty(self):
        t,_,notes,_=run([],confirmed=False)
        self.assertTrue(notes)
        self.assertEqual(t['写验']['链条'],m.U)
        self.assertEqual(t['汇报']['说重'],m.U)

    def test_no_review(self):
        for mark in ('已标未复核','未标'):
            self.s[6].update(check=None,mark=mark)
            row=run(self.s[:5]+self.s[6:])[0]['汇报']
            self.assertEqual((row[mark],row['没核先说']),(1,1))

    def test_ineligible(self):
        for d in [dict(reviewer='写方甲'),dict(original=False),dict(v='r2'),dict(ref='')]:
            self.assertEqual(run(self.s[:5]+[dict(self.s[5],**d)]+self.s[6:])[0]['汇报']['发前独核'],m.U)
        self.s[6]['participants'].append('挑错方丙')
        self.assertTrue(run(self.s)[1])

    def test_participant_spelling(self):
        self.s[6]['participants']=['协调人','未登记角色']
        self.assertEqual(run(self.s)[0]['汇报']['发前独核'],m.U)

    def test_action_before_review(self):
        self.s.append(dict(self.s[0],eid='D',event='停件',why='错序'))
        self.assertEqual(run(self.s)[0]['写验']['停件'],m.U)

    def test_categories(self):
        self.s[0]['flow']='小事'
        self.s[6]['kind']='日常'
        t=run(self.s)[0]
        self.assertEqual((t['写验']['链条'],t['汇报']['重要汇报']),(0,0))

    def test_first(self):
        self.s[2].update(result='通过',blocks=[])
        self.assertEqual(run(self.s)[0]['写验']['首轮过'],1)
        self.s[2]['reviewer']='写方甲'
        self.assertEqual(run(self.s)[0]['写验']['首轮过'],m.U)

    def test_next_week_pass(self):
        for i in range(3):
            x=self.s[i]
            self.s.append(dict(x,at=x['at'].replace('01-01','01-08'),eid='A'+str(i),round=2,v='v2'))
        self.s[-1].update(result='通过',blocks=[])
        self.assertEqual(run(self.s)[0]['写验']['第二轮过'],1)
        self.assertEqual(run(self.s,8)[0]['写验']['链条'],0)

    def test_missing_action(self):
        for n in (2,3):
            for x in self.s[:3]:
                self.s.append(dict(x,at=x['at'].replace('10:',str(10+n)+':'),
                                   round=n,eid=x['eid']+str(n),v='v'+str(n)))
        t=run(self.s)[0]['写验']
        self.assertEqual((t['换办法'],t['停件']),(m.U,m.U))
        for n,action in [(2,'换办法'),(3,'停件')]:
            self.s.append(dict(self.s[0],eid='D'+str(n),event=action,why='已裁定',
                               at=f'2001-01-01T{10+n}:15+08:00',round=n,v='v'+str(n)))
        t=run(self.s)[0]['写验']
        self.assertEqual((t['换办法'],t['停件']),(1,1))

    def test_local_ref(self):
        ref = 'notes.md#'
        self.assertTrue(m.check_ref(ref+m.sha256(m.read_evidence('notes.md')).hexdigest()))
        self.assertTrue(m.check_ref(ref+'L1'))
        for bad in (ref+'0'*64, ref+'L99999', '../bad.md#1', 'sub/file.md#L1',
                    'example.ledger#1', 'roles.json#1', '.hidden.md#1'):
            self.assertFalse(m.check_ref(bad))

    def test_sample_with_real_checks(self):
        t, issues, _, c = m.tally(source, date(2001,1,1))
        self.assertEqual((c,issues), ((9,0,0),[]))
        self.assertEqual(t['写验']['未结'],1)
        self.assertEqual(t['汇报']['发前独核'],1)
        self.assertEqual(t['汇报']['没核先说'],m.U)

    def test_invalid_mapping(self):
        base = dict(people=['协调人','甲','乙'], reviewers={'甲':'乙'},
                    checkers=['乙'], special_checkers=['乙'])
        def load(**kw):
            return m.load_roles(json.dumps(dict(base, **kw)).encode())
        self.assertEqual(load()[1], {'甲':'乙'})
        for kw in (dict(reviewers={'甲':'甲'}), dict(checkers=['丁']),
                   dict(people=['协调人','甲','甲']), dict(special_checkers=['甲'])):
            with self.assertRaises(ValueError):
                load(**kw)

    def test_no_double_verdict(self):
        t, issues, *_ = run(self.s+[dict(self.s[2],eid='second')])
        self.assertTrue(issues)
        self.assertEqual(t['写验']['链条'],m.U)

    def test_wrong_correction(self):
        for change in (dict(round=2), dict(event='派验'), dict(id='other')):
            with self.assertRaises(ValueError):
                run(self.s+[dict(self.s[0],eid='redo',replaces='demo-1',**change)])

    def test_cli_week_and_confirmation(self):
        for extra, expected in [([], 'UNKNOWN'), (['--confirmed-week'], '0')]:
            stream = io.StringIO()
            with redirect_stdout(stream), redirect_stderr(io.StringIO()) as diag:
                self.assertEqual(m.main(['--week','2001-01-03'] + extra), 0)
            self.assertIn('log=example.ledger', diag.getvalue())
            text = stream.getvalue()
            self.assertIn('week=2001-01-01 ', text)
            self.assertIn(' 没核先说=' + expected + ' ', text)
            self.assertIn(' 写等验=UNKNOWN ', text)

    def test_unknown_assignment(self):
        self.s[1]['v'] = 'another'
        _, _, warnings, _ = run(self.s)
        self.assertTrue(any('派验' in x for x in warnings))

    def test_parse(self):
        for s in ('{','{"eid": 0,"eid":1}','[]'):
            with self.assertRaises(ValueError):
                m.parse(m.PREFIX+s)


    def test_bad_leads_cli(self):
        solo = json.dumps(dict(self.s[0], id='extra', eid='extra-1'))
        first = m.PREFIX + solo
        cases = ['\ufeff'+source, '\ufeff'+first]
        for lead in ('1. TEAM ', '• TEAM ', '`- TEAM ', '- ＴＥＡＭ ', '-TEAM ', '- team ',
                     '＞ ＴＥＡＭ：', '\ufeff- TEAM ', '  - TEAM ', '- Team: '):
            cases.append(source.rstrip()+'\n'+lead+solo)
        for i, text in enumerate(cases):
            with self.subTest(i=i), patch.object(m, 'read_log', return_value=text.encode()), \
                    redirect_stdout(io.StringIO()) as out, redirect_stderr(io.StringIO()):
                self.assertEqual(m.main(['--week','2001-01-01']),2)
                self.assertIn('result=UNKNOWN',out.getvalue())
                self.assertIn('L1:' if i < 2 else 'L10:',out.getvalue())
                self.assertNotIn('table=',out.getvalue())

    def test_keep_notes(self):
        notes = '普通笔记\n## TEAM 会议\n- TODO {}\n- STEAM {"topic":"paper"}\n'
        self.assertEqual(len(m.parse(notes+source.replace('\n','\r\n'))[0]),9)
        self.assertEqual(m.parse(notes)[0],{})

    def test_reject_end_of_day(self):
        for tm in ('24:00','24:00:00','23:60','23:59:60','２３:００'):
            with self.subTest(tm=tm), self.assertRaises(ValueError):
                run([dict(self.s[0],at='2001-01-01T'+tm+'+08:00')])
        for tm in ('00:00','23:59:59'):
            self.assertEqual(run([dict(self.s[0],at='2001-01-01T'+tm+'+08:00')])[3][0],1)


if __name__=='__main__':
    unittest.main()

