"""生成单条 TEAM 草案。标准输出只给待复核的事件行，日志不会自动追加。"""
import argparse
from collections import Counter, defaultdict
from datetime import datetime
from hashlib import sha256
import json
from pathlib import Path
import sys
from secrets import token_hex
from unicodedata import normalize
from os.path import samestat

if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='backslashreplace')

sys.dont_write_bytecode = True
HERE = Path(__file__).absolute().parent
if (HERE / 'role_tally.py').is_symlink() or not (HERE / 'role_tally.py').is_file():
    print('result=REFUSED reason=缺少同目录统计模块或模块为软链', file=sys.stderr)
    raise SystemExit(2)
sys.path.insert(0, str(HERE))
import role_tally as t

# 每个事件的必填列、可选列。共用编号、时钟、凭据和勘误列另管。
FIELDS = {
    '交件': ('round v writer reviewer flow', ''),
    '派验': ('round v', 'reviewer'),
    '验回': ('round v reviewer result', 'blocks'),
    '换办法': ('round v why', ''),
    '停件': ('round v why', ''),
    '等起': ('pair who wait_for free', ''),
    '等止': ('pair why', ''),
    '首报': ('kind v participants check mark', ''),
    '发前核': ('v reviewer original', ''),
    '说重': ('why', ''),
    '回告': ('corrected', ''),
}
ENUMS = dict(event=t.TYPES, flow=(t.SMALL,t.FULL), reviewer=t.PEOPLE,
             writer=t.PEOPLE, who=t.PEOPLE, participants=t.PEOPLE,
             wait_for=t.WAITS, result=t.RESULTS, kind=(*t.IMPORTANT,t.DAILY),
             mark=(*t.MARKS,'不适用',t.U))


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def boolean(s):
    if s not in ('true','false'):
        raise argparse.ArgumentTypeError('须为 true 或 false')
    return s == 'true'


class Once(argparse.Action):
    def __call__(self, parser, namespace, values, option_string=None):
        if hasattr(namespace, self.dest):
            parser.error(f'{option_string} 重复，拒绝用末值覆盖')
        setattr(namespace, self.dest, values)


def parse_args(argv):
    p = argparse.ArgumentParser(description=__doc__, allow_abbrev=False,
                                argument_default=argparse.SUPPRESS)
    p.add_argument('--dry-run', action='store_true', help='stderr 报各相关周试算差异')
    p.add_argument('--log', action=Once, help='同目录的 .ledger 文件名')
    p.add_argument('--new-id', action='store_true', help='仅首次使用新 id 时必加，不写入日志')
    names = set('id event ref at src seq replaces'.split())
    for req, opt in FIELDS.values():
        names.update((req+' '+opt).split())
    for k in sorted(names):
        args = ['--'+k.replace('_','-')]
        opts = dict(required=k in ('id','event','ref'), action=Once)
        if k in ENUMS:
            opts['choices'] = ENUMS[k]
        if k in ('seq','round'):
            opts['type'] = int
        if k in ('corrected','original','free'):
            opts['type'] = boolean
        if k in ('blocks','participants'):
            opts.update(action='append', help='每项给一次，可重复')
            args.append('--'+('block' if k=='blocks' else 'participant'))
        if k=='seq':
            opts['help']='同刻或同分钟先后难分时排序。可判先后但序号倒退时提示复核'
        if k=='v':
            args.append('--version')
        if k=='blocks':
            opts['help']='附条件、退回、待核必填，逐条重复 --block。通过禁填'
        if k=='ref':
            opts['help']='同目录的 .md 或 .txt 证据文件名'
        if k=='at':
            opts['help']='东八区 ISO 分或秒 +08:00，显式指定须带 --src'
        p.add_argument(*args, **opts)
    return vars(p.parse_args(argv))


def folded(value):
    """只用于排查近似写法，绝不改写日志里的标识或文件名。"""
    return normalize('NFKC', value).casefold()


def separate_files(name, log):
    # 只查本目录的单个文件名，不跟随软链。实际读文件仍由共用读取器检查。
    require(t.LOCAL_NAME.fullmatch(name) and t.LOCAL_NAME.fullmatch(log), '须提供单个文件名')
    require(folded(name) != folded(log), 'ref 不能是活动日志或其写法变体')
    require(Path(log).suffix == '.ledger' and Path(name).suffix in ('.md','.txt'), '检查日志与原件扩展名')
    require(not samestat((t.ROOT / name).lstat(), (t.ROOT / log).lstat()), 'ref 与活动日志是同一文件')


def reference(name, log):
    separate_files(name, log)
    data = t.read_evidence(name)
    require(data.strip(), '原件为空')
    ref = name + '#' + sha256(data).hexdigest()
    require(t.check_ref(ref), '原件摘要复核不符')
    separate_files(name, log)
    return ref


def fields(data, now, log):
    e = dict(data)
    req, opt = (set(s.split()) for s in FIELDS[e['event']])
    if 'at' in e:
        req.add('src')
    missing = req - e.keys()
    require(not missing, '缺字段 '+', '.join(sorted(missing)))
    extra = e.keys()-req-opt-set('id event ref seq replaces at src'.split())
    require(not extra, '本类事件不收 '+', '.join(sorted(extra)))
    for k, value in e.items():
        for val in value if isinstance(value,list) else [value]:
            if isinstance(val,str):
                require(val.isprintable() and (t.known(val) or
                        val==t.U and k in ('mark','check','v')), k+' 空、未证或含控制字符')
        if isinstance(value,list):
            require(len(value)==len(set(value)), k+' 有重复项')
    require(t.KEY.fullmatch(e['id']), 'id 格式错误')
    if 'round' in e:
        require(e['round']>=1 and t.known(e['v']), '轮次须从 1 起且 v 已知')
    if 'at' not in e:
        e['at'] = now.isoformat(timespec='seconds')
        e.setdefault('src','机器时钟')
    require(t.TIME.fullmatch(e['at']), 'at 要写 YYYY-MM-DDTHH:MM[:SS]+08:00')
    require(datetime.fromisoformat(e['at']) <= now, 'at 晚于机器时钟')
    if e['event']=='验回':
        e.setdefault('blocks',[])
        if e['result']=='通过':
            require(not e['blocks'], '通过不能带 blocks')
        else:
            require(e['result'] in t.RESULTS and isinstance(e['blocks'], list)
                    and e['blocks'] and all(t.known(b) for b in e['blocks']),
                    e['result']+' 须用 --block 写明至少一条原因或条件')
    if e['event']=='首报':
        if e['check']=='null':
            e['check'] = None
            require(e['mark'] in (*t.MARKS,t.U), '未核须填标注或 UNKNOWN')
        elif e['check']==t.U:
            require(e['mark']==t.U, 'check 未证须填 mark UNKNOWN')
        else:
            require(e['mark']=='不适用', '有发前核 eid 时 mark 填不适用')
    if e['event']=='发前核':
        require(t.known(e['v']), '发前核须有核版 v')
    e['ref'] = reference(e['ref'], log)
    return e


def earlier(a,b):
    require(t.before(a,b), f"{a['event']} 须早于 {b['event']}，同分钟顺序不明要两行都给有据的整数 seq")


def chain(items):
    rounds, waits = defaultdict(dict), defaultdict(dict)
    for e in items:
        k = e['event']
        if k in ('等起','等止'):
            group = waits[e['pair']]
        else:
            require(type(e.get('round')) is int and e['round']>0, '旧行缺轮次，请先勘误')
            group = rounds[e['round']]
        require(k not in group, '重复'+k+'，更正请用 --replaces')
        group[k] = e
    require(sorted(rounds)==list(range(1,len(rounds)+1)), '轮次须从 1 连续')
    flow, prev = None, None
    for n in sorted(rounds):
        g = rounds[n]
        d, p, r = (g.get(k) for k in ('交件','派验','验回'))
        require(d, f'第 {n} 轮缺交件')
        require(d.get('flow') in (t.SMALL,t.FULL) and flow in (None,d['flow']), '流程缺失或不同')
        flow = d['flow']
        require(d.get('reviewer') in t.PEOPLE and t.REVIEWERS.get(d.get('writer'))==d['reviewer'],
                'writer / reviewer 配对不合')
        require(t.known(d.get('v')) and all(e.get('v')==d['v'] for e in g.values()), '同轮版本不符')
        if n>1:
            require(prev and prev['result']!='通过', '前轮未验回或已通过')
            earlier(prev,d)
        if p:
            earlier(d,p)
            require(p.get('reviewer',d['reviewer'])==d['reviewer'], '派验与交件 reviewer 不同')
        if r:
            require(p, f'第 {n} 轮缺派验')
            earlier(d,r)
            earlier(p,r)
            require(r.get('reviewer')==d['reviewer'] and r.get('result') in t.RESULTS
                    and not (r['result']=='通过' and r.get('blocks')), '验回人或结论不合')
        for action in ('换办法','停件'):
            if action in g:
                require(r, action+' 缺验回')
                earlier(r,g[action])
        prev = r
    for pair,g in waits.items():
        a, b = g.get('等起'), g.get('等止')
        require(a, pair+' 缺等起')
        if rounds and a.get('free') is True:
            role = 'reviewer' if a['wait_for']=='写' else 'writer'
            require(any(x['交件'][role]==a['who'] for x in rounds.values()), '等候方向和人员不符')
        if b:
            require(a['_at']<b['_at'], '等止必须晚于等起，不能靠 seq 算时长')


def report(items, events, links):
    heads = [x for x in items if x['event']=='首报']
    require(len(heads)<=1, '重复首报')
    if not heads:
        require(all(x['event']=='发前核' for x in items), '缺首报')
        return
    a = heads[0]
    eligible = t.CHECKERS if a['kind']=='普通重要' else t.SPECIAL_CHECKERS
    def valid(x):
        return (x and x['event']=='发前核' and x['id']==a['id'] and x.get('original') is True
                and x.get('v')==a['v'] and t.known(a['v']) and t.before(x,a)
                and x.get('reviewer') in eligible and x['reviewer'] not in a['participants'])
    c = a['check']
    if t.known(c):
        x = events.get(links.get(c,c))
        require(valid(x) and t.check_ref(x['ref']), 'check 缺件、非同版同 ID、非发前、未核原件或资格不合')
    elif c is None:
        require(not any(map(valid,items)), '写了未核却有同版有效发前核')
    for e in items:
        if e['event'] in ('说重','回告'):
            earlier(a,e)
            if e.get('corrected') is True:
                require(any(x['event']=='说重' for x in items), '更正缺说重认定')


def warn_seq(event, items):
    # seq 只用于时刻无法分先后的场合。跨分钟可以重新编号，补录按事件时间比较。
    if type(event.get('seq')) is not int:
        return
    for other in items:
        if type(other.get('seq')) is not int:
            continue
        a,b = sorted((event,other), key=lambda x:x['_at'])
        if a['seq'] > b['seq'] and a['_at'] < b['_at'] and t.before(a,b):
            # 混精度同分钟以 seq 为准，不以整分推断 00 秒。
            print(f"warning=SEQ_BACKWARDS id={event['id']} {a['event']} seq={a['seq']} "
                  f"早于 {b['event']} seq={b['seq']}，序号倒退，请核对是否重新编号",file=sys.stderr)
            return


def generate(data, text, now=None, *, log=t.DEFAULT_LOG):
    events, links, _ = t.parse(text)
    data = dict(data)
    new_id = data.pop('new_id', False)
    item = data['id']
    ids = {x['id'] for x in events.values()}
    similar = sorted(k for k in ids if k != item and folded(k) == folded(item))
    require(not similar, 'id 与已有编号写法冲突，请核对原编号：'+'、'.join(similar))
    require(not new_id or item not in ids, '已有编号不能用 --new-id：'+item)
    e = fields(data, now or datetime.now(t.TZ), log)
    if 'replaces' in e:
        old = events.get(e['replaces'])
        require(old and old['id']==e['id'] and old['event']==e['event'],
                'replaces 须指向同 ID、同事件、尚未替换的 eid')
        for k in ('round','pair'):
            require(old.get(k) in (None,e.get(k)), '勘误不能挪轮或换 pair')
    e['eid'] = 'E'+token_hex(10)
    require(e['eid'] not in events and e['eid'] not in links, 'eid 已使用')
    line = t.PREFIX+json.dumps(e, ensure_ascii=False, separators=(',',':'))
    after = text+('' if not text or text.endswith('\n') else '\n')+line+'\n'
    live, refs, _ = t.parse(after)
    items = [x for x in live.values() if x['id']==e['id']]
    if e['event'] in t.TYPES[:4]:
        require(all(x['event'] in t.TYPES[:4] for x in items), 'ID 已用于写验')
        report(items,live,refs)
    else:
        require(not any(x['event'] in t.TYPES[:4] for x in items), 'ID 已用于汇报')
        chain(items)
    require(item in ids or new_id is True, '日志中没有这个编号，确认是首次创建请加 --new-id：'+item)
    warn_seq(live[e['eid']],items)
    return line, after


def preview(text, after, item):
    # 看该 ID 的全部相关周，包含跨周补证和纠正时刻前所在周。
    weeks = {t.monday(e['_at'].date()) for buf in (text,after)
             for e in t.parse(buf)[0].values() if e['id']==item}
    for week in sorted(weeks):
        old, new = [Counter(t.tally(buf,week)[1]) for buf in (text,after)]
        print(f'week={week} issues_before={sum(old.values())} issues_after={sum(new.values())} '
              f'new_issues={sum((new-old).values())} resolved={sum((old-new).values())}',file=sys.stderr)
        for tag, dif in [('issue',new-old),('resolved_issue',old-new)]:
            for msg in dif.elements():
                print(tag+'='+json.dumps(msg,ensure_ascii=False),file=sys.stderr)


def main(argv=None):
    args = parse_args(argv)
    dry = args.pop('dry_run',False)
    try:
        log = args.pop('log', t.DEFAULT_LOG)
        data = t.read_log(log)
        print('log='+log, file=sys.stderr)
        text = data.decode('utf8')
        line, after = generate(args,text,log=log)
        if dry:
            preview(text,after,args['id'])
        require(t.read_log(log)==data, '日志已变化，重新核对后再生成')
    except (OSError, UnicodeError, TypeError, KeyError, OverflowError, RecursionError):
        print('result=REFUSED reason=文件不可读或字段类型不合法',file=sys.stderr)
        return 2
    except ValueError as exc:
        print('result=REFUSED reason='+json.dumps(str(exc),ensure_ascii=False),file=sys.stderr)
        return 2
    print(line)
    return 0


if __name__=='__main__':
    sys.exit(main())
