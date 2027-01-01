"""Read-only regression. Every prospective log (including CLI tests) stays in memory."""
import io
import json
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import role_event as m
t = m.t
REF = FILE = 'notes.md'
FIXED = datetime.fromisoformat('2001-06-15T18:00:00+08:00')


def arg(event, tm, **kw):
    kind = event
    opts = dict(id='C1', event=kind, ref=REF, at='2001-06-'+tm+'+08:00', src='虚构测试')
    if kind in ('交件','派验','验回','换办法','停件'):
        opts.update(v='v1',round=1)
    if kind in ('交件','验回'):
        opts.update(reviewer='验方乙')
    if kind=='交件':
        opts.update(writer='写方甲',flow='完整')
    if kind=='验回':
        opts.update(result='通过')
    if kind=='首报':
        opts.update(kind='普通重要',v='v1',participants=['协调人'],
                    check='null',mark='已标未复核')
    opts.update(kw)
    argv = []
    for k,v in opts.items():
        if v is not None:
            for x in v if isinstance(v,list) else [v]:
                argv.extend(['--'+k.replace('_','-'),str(x)])
    return argv


def cli(text, argv):
    out, err = io.StringIO(), io.StringIO()
    with patch.object(t,'read_log',return_value=text.encode()), redirect_stdout(out), redirect_stderr(err):
        try:
            rc=m.main(argv)
        except SystemExit as exc:
            rc=exc.code
    return rc,out.getvalue(),err.getvalue()


class Event(unittest.TestCase):
    def setUp(self):
        self.s='前文无末尾换行'
        self.d=arg('交件','03T10:00',seq=1)
        self.p=arg('派验','03T10:01')
        self.r=arg('验回','03T10:02')
        self.k=arg('发前核','03T10:00',reviewer='挑错方丙',original='true',v='v1')
        self.w=arg('等起','03T10:05',pair='w',who='写方甲',wait_for='验',free='true')
        self.b=arg('等止','03T10:06',pair='w',why='画图完成')
        self.a=arg('首报','03T10:01')

    def add(self, argv):
        opts=m.parse_args(argv)
        if opts['id'] not in {e['id'] for e in t.parse(self.s)[0].values()}:
            opts=m.parse_args(argv+['--new-id'])
        line, self.s = m.generate(opts,self.s,FIXED)
        self.assertEqual(line.splitlines(),[line])
        return json.loads(line[len(t.PREFIX):])

    def reject(self, argv, cause=''):
        with redirect_stderr(io.StringIO()) as diag:
            try:
                m.generate(m.parse_args(argv),self.s,FIXED)
            except (ValueError,SystemExit) as exc:
                self.assertIn(cause,str(exc)+diag.getvalue())
                return
        self.fail('未拒绝 '+repr(argv))

    def test_all_kinds(self):
        self.assertEqual(set(m.FIELDS),set(t.TYPES))
        self.add(self.d);self.add(self.p)
        self.add(arg('验回','03T10:02',result='退回',blocks=['B1','B2']))
        self.add(arg('换办法','03T10:03',why='先做折纸样品'))
        self.add(arg('停件','03T10:04',why='更换纸型'))
        self.add(self.w);self.add(self.b)
        k=self.add(arg('发前核','03T10:00',id='R',reviewer='验方乙',original='true',v='r1'))
        self.add(arg('首报','03T10:03',id='R',v='r1',check=k['eid'],mark='不适用'))
        self.add(arg('说重','04T10:10',id='R',why='证据不齐'))
        self.add(arg('回告','04T10:12',id='R',corrected='true'))
        totals,issues,*_=t.tally(self.s,t.date(2001,5,28))
        self.assertEqual(issues,[])
        self.assertEqual(totals['写验']['写等验'],1)
        self.assertEqual(totals['汇报']['其中已更正'],1)
        self.assertEqual(totals['汇报']['发前独核'],1)

    def test_incomplete_delivery(self):
        self.reject(arg('交件','01T08:17:03',writer='验方乙',flow=None,reviewer=None),'flow, reviewer')

    def test_free_text_result(self):
        self.add(self.d);self.add(self.p)
        self.reject(arg('验回','03T10:02',result='回头再看'),'附条件')
        r=self.add(arg('验回','03T10:02',result='附条件',blocks=['箭头颜色需复核']))
        self.add(arg('验回','03T10:03',replaces=r['eid']))
        self.assertEqual(t.tally(self.s,t.date(2001,5,28))[0]['写验']['首轮过'],1)

    def test_machine_clock_sha_and_dry_only_stderr(self):
        args=['--new-id','--event','交件','--id','EXAMPLE','--writer','写方甲','--reviewer','验方乙',
              '--ref',FILE,'--v','v1','--round','1','--flow','小事','--dry-run']
        before=t.read_log(t.DEFAULT_LOG)
        out,err=io.StringIO(),io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(m.main(args),0)
        self.assertEqual(len(out.getvalue().splitlines()),1)
        e=next(iter(t.parse(out.getvalue())[0].values()))
        self.assertEqual(e['ref'],FILE+'#'+sha256(t.read_evidence(FILE)).hexdigest())
        self.assertIn('new_issues=0',err.getvalue())
        self.assertIn('log=example.ledger',err.getvalue())
        self.assertEqual(e['src'],'机器时钟')
        self.assertEqual(before,t.read_log(t.DEFAULT_LOG))

    def test_eid_replaced_also_reserved(self):
        with patch.object(m,'token_hex',return_value='fixed'):
            a=self.add(self.d)
            self.reject(self.p,'eid')
        self.add(self.d+['--replaces',a['eid']])
        with patch.object(m,'token_hex',return_value='fixed'):
            self.reject(self.p,'eid')

    def test_order(self):
        self.reject(self.p,'缺交件')
        self.add(self.d);self.reject(self.r,'缺派验')
        self.reject(arg('派验','03T09:59'),'早于')
        self.add(self.p);self.reject(self.p,'重复')
        self.reject(arg('验回','03T10:00:59'),'早于')
        self.add(self.r);self.reject(self.r,'重复')
        self.reject(arg('交件','03T11:11',round=2),'已通过')

    def test_same_minute(self):
        self.add(self.d)
        self.reject(arg('派验','03T10:00:59'),'seq')
        self.reject(arg('派验','03T10:00',seq=1),'seq')
        self.add(arg('派验','03T10:00',seq=2))
        self.add(arg('验回','03T10:00',seq=3))

    def test_roles_version_round(self):
        self.reject(arg('交件','03T09:59',round=0))
        self.reject(arg('交件','03T09:59',round=2))
        self.reject(arg('交件','03T09:59',writer='验方乙'),'配对')
        self.add(self.d)
        self.reject(arg('交件','03T10:03',round=2),'未验回')
        self.reject(arg('派验','03T10:01',v='v2'),'版本')
        self.reject(arg('派验','03T10:01',reviewer='挑错方丙'))
        self.add(self.p)
        self.reject(arg('验回','03T10:02',reviewer='写方甲'))
        self.reject(arg('验回','03T10:02',blocks=['B1']),'blocks')

    def test_replaces(self):
        self.reject(self.d+['--replaces','lost'])
        d=self.add(self.d)['eid']
        self.reject(self.p+['--replaces',d])
        self.reject(arg('交件','03T10:00',id='other',replaces=d))
        self.add(self.p)
        self.reject(arg('交件','03T10:02',replaces=d))
        self.add(self.d+['--replaces',d])
        self.reject(self.d+['--replaces',d])

    def test_wait(self):
        self.add(self.d)
        self.reject(self.b)
        self.reject(arg('等起','03T10:03',pair='w',who='写方甲',wait_for='写',free='true'))
        self.add(self.w)
        self.reject(arg('等止','03T10:05',pair='w',why='结束',seq=5))
        self.add(self.b);self.reject(self.b)

    def test_eligible(self):
        x=self.add(self.k)
        self.reject(self.a)
        for extra in (dict(kind='专项'),dict(v='v2'),dict(participants=['挑错方丙']),dict(id='other')):
            self.reject(arg('首报','03T11:01',check=x['eid'],mark='不适用',**extra))
        self.add(arg('首报','03T11:01',check=x['eid'],mark='不适用'))
        self.reject(arg('发前核','03T11:02',reviewer='挑错方丙',original='true',v='v1',replaces=x['eid']))

    def test_first(self):
        self.reject(arg('回告','03T10:10',corrected='true'))
        self.reject(arg('首报','03T10:01',mark='不适用'))
        self.add(self.a);self.reject(self.a)
        self.reject(self.d)
        self.reject(arg('回告','03T10:10',corrected='true'))
        self.reject(arg('说重','03T10:00',why='夸大'))

    def test_cli_errors_no_stdout(self):
        for args in [self.d+['--id','A'],self.d+['--why','多余'],arg('交件','01T00:00',src=None),
                     arg('交件','01T00:00',ref='example.ledger'),arg('交件','01T00:00',ref='sub/note.md'),
                     arg('交件','01T00:00',ref='../x.txt'),arg('交件','01T00:00',v='a\nb'),
                     self.p, arg('验回','01T00:00',result='回头再看')]:
            rc,out,err=cli('',args)
            self.assertNotEqual(rc,0)
            self.assertFalse(out)
            self.assertTrue(err)

    def test_bad_log(self):
        self.s=t.PREFIX+'{"id":"oops"}'
        self.reject(self.d,'L1')

    def test_week_preview(self):
        self.add(self.d);self.add(self.w)
        _,s=m.generate(m.parse_args(arg('等止','04T11:00',pair='w',why='结束')),self.s,FIXED)
        err=io.StringIO()
        with redirect_stderr(err):
            m.preview(self.s,s,'C1')
        self.assertIn('week=2001-05-28',err.getvalue())
        self.assertIn('week=2001-06-04',err.getvalue())
        self.assertIn('resolved=1',err.getvalue())

    def test_unknown_not_zero(self):
        self.add(arg('首报','01T00:00',check='UNKNOWN',mark='UNKNOWN'))
        totals,issues,*_=t.tally(self.s,t.date(2001,5,28))
        self.assertEqual(totals['汇报']['未标'],t.U)
        self.assertEqual(len(issues),1)

    def test_stop_notice(self):
        self.add(self.d);self.add(self.p);self.add(arg('验回','03T10:02',result='退回',blocks=['箭头缺失']))
        self.add(arg('交件','03T10:03',round=2,v='v2',writer='验方乙',reviewer='写方甲'))
        self.add(arg('派验','03T10:04',round=2,v='v2'))
        _,s=m.generate(m.parse_args(arg('验回','03T10:05',round=2,v='v2',reviewer='写方甲',
                                         result='附条件',blocks=['待补'])),self.s,FIXED)
        err=io.StringIO()
        with redirect_stderr(err):
            m.preview(self.s,s,'C1')
        self.assertIn('new_issues=1',err.getvalue())
        self.assertIn('缺换办法',err.getvalue())


    def test_plain_output_and_custom_log(self):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(t, 'read_log', return_value=b'') as reader, redirect_stdout(out), redirect_stderr(err):
            stat_for = Path.lstat
            def fake_stat(path):
                if path == t.ROOT / 'practice.ledger':
                    return stat_for(t.ROOT / t.DEFAULT_LOG)
                return stat_for(path)
            with patch.object(Path, 'lstat', fake_stat):
                self.assertEqual(m.main(self.d + ['--new-id','--log','practice.ledger']), 0)
        self.assertEqual([c.args for c in reader.call_args_list], [('practice.ledger',)] * 2)
        self.assertEqual(err.getvalue(), 'log=practice.ledger\n')
        self.assertEqual(len(out.getvalue().splitlines()), 1)
        self.assertTrue(out.getvalue().startswith(t.PREFIX))

    def test_changed_ledger(self):
        out, err = io.StringIO(), io.StringIO()
        with patch.object(t,'read_log',side_effect=[b'',b'changed']), redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(m.main(self.d+['--new-id']),2)
        self.assertFalse(out.getvalue())
        self.assertIn('日志已变化',err.getvalue())

    def test_file_scope(self):
        for name in ('../other.ledger','sub/file.ledger','roles.json','.old.ledger',
                     str(t.ROOT / t.DEFAULT_LOG), 'a' + chr(92) + 'b.ledger'):
            with self.assertRaises(ValueError):
                t.read_log(name)
        with patch.object(t.os, 'open', side_effect=AssertionError('路径未提前拦截')):
            self.reject(arg('交件','02T09:00',ref='../other.md'))

    def test_missing_check_is_not_null(self):
        self.add(arg('首报','02T10:00',check='UNKNOWN',mark='UNKNOWN'))
        totals,issues,*_=t.tally(self.s,t.date(2001,5,28),confirmed=True)
        self.assertEqual(totals['汇报']['没核先说'], t.U)
        self.assertTrue(issues)


    def test_each_nonpass_requires_reasons(self):
        self.add(self.d); self.add(self.p)
        start=self.s
        for result in ('附条件','退回','待核'):
            with self.subTest(result=result):
                self.s=start
                a=arg('验回','03T10:02',result=result)
                self.reject(a,'--block')
                for bad in ('','   ','UNKNOWN'):
                    self.reject(a+['--block',bad])
                self.reject(a+['--block','重复','--block','重复'],'重复项')
                e=self.add(a+['--block','说明一','--block','说明二'])
                self.assertEqual(e['blocks'],['说明一','说明二'])
                self.reject(a+['--replaces',e['eid']],'--block')

    def test_explicit_new_id(self):
        a=arg('交件','01T00:00')
        rc,out,err=cli('',a)
        self.assertEqual((rc,out),(2,''))
        self.assertIn('--new-id',err)
        rc,out,err=cli('',a+['--new-id'])
        self.assertEqual(rc,0,err)
        self.assertNotIn('new_id',json.loads(out[len(t.PREFIX):]))
        self.s=out
        self.reject(self.p+['--new-id'],'已有编号')
        self.add(self.p)

    def test_alias_cannot_start_another_chain(self):
        self.add(self.d)
        for alias in ('c1','Ｃ1','ｃ１','C１'):
            for flag in ([],['--new-id']):
                self.reject(arg('交件','03T10:00',id=alias)+flag,'C1')
        self.add(self.p)
        self.assertEqual(self.add(arg('交件','03T10:00',id='c2'))['id'],'c2')
        self.reject(arg('交件','03T10:00',id='Ｃ２')+['--new-id'],'c2')
        self.add(arg('派验','03T10:02',id='c2'))

    def test_log_identity_and_recheck(self):
        for bad in ('example.ledger','EXAMPLE.ledger','ｅxample.ledger'):
            self.reject(arg('交件','03T10:00',ref=bad)+['--new-id'],'活动日志')
        for answer in ([True], [False,True]):
            with patch.object(m,'samestat',side_effect=answer):
                rc,out,err=cli('',self.d+['--new-id'])
                self.assertEqual((rc,out),(2,''))
                self.assertIn('同一文件',err)
        self.assertEqual(cli('',self.d+['--new-id'])[0],0)

    def test_identity_uses_selected_log(self):
        seen=[]
        def alias(path):
            seen.append(path.name)
            return real_stat(t.ROOT / FILE)
        real_stat=Path.lstat
        with patch.object(Path,'lstat',alias):
            rc,out,err=cli('',self.d+['--new-id','--log','practice.ledger'])
        self.assertEqual((rc,out),(2,''))
        self.assertIn('同一文件',err)
        self.assertEqual(seen,[FILE,'practice.ledger'])

    def test_seq_warning_separate_from_line(self):
        self.add(arg('交件','01T00:00',seq=5))
        for seq in (1,5,6,None):
            rc,out,err=cli(self.s,arg('派验','01T00:01',seq=seq))
            self.assertEqual(rc,0,err)
            self.assertEqual(len(out.splitlines()),1)
            self.assertEqual('SEQ_BACKWARDS' in err,seq==1)
            self.assertTrue(out.startswith(t.PREFIX))
        err=io.StringIO()
        with redirect_stderr(err):
            self.add(arg('交件','03T10:01',seq=1,id='C2'))
        self.assertFalse(err.getvalue())

    def test_seq_backfill_and_seconds(self):
        a=self.add(arg('交件','03T10:00:01',seq=1))
        self.add(arg('派验','03T10:00:30',seq=2))
        err=io.StringIO()
        with redirect_stderr(err):
            self.add(arg('交件','03T10:00:01',seq=4,replaces=a['eid']))
        self.assertIn('SEQ_BACKWARDS',err.getvalue())
        self.reject(arg('验回','03T10:00:30',seq=1),'seq')

    def test_refuse_ambiguous_ledger(self):
        for lead in ('\ufeff- TEAM ', '1. TEAM ', '- ＴＥＡＭ '):
            rc,out,err=cli(lead+'{"id":"test"}', self.d+['--new-id'])
            self.assertEqual((rc,out),(2,''))
            self.assertIn('result=REFUSED',err)

    def test_midnight(self):
        for tm in ('24:00','24:00:00'):
            self.reject(arg('交件','03T'+tm),'at')
        self.add(arg('交件','03T23:59:59'))


if __name__=='__main__':
    unittest.main()
