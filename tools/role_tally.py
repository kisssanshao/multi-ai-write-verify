"""按周统计 TEAM 事件。默认读取同目录的虚构示例，只打印，不改文件。"""
import os
import stat
import argparse
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
import unicodedata
from statistics import median
import sys

if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='backslashreplace')

ROOT = Path(__file__).absolute().parent
TZ = timezone(timedelta(hours=8))
PREFIX = '- TEAM '
U = 'UNKNOWN'
REPORT = '重要汇报 发前独核 没核先说 已标未复核 未标 说重 其中已更正 事后回告'.split()
CHAIN = '链条 首轮过 第二轮过 未结 换办法 停件'.split()
WAITS = {'写': '验等写', '验': '写等验'}
TYPES = '首报 发前核 说重 回告 交件 派验 验回 换办法 停件 等起 等止'.split()
KEY = re.compile(r'[\w.:-]{1,128}')
TIME = re.compile(r'\d{4}-\d\d-\d\dT(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?\+08:00', re.ASCII)


# Shared ledger vocabulary for role_event.
IMPORTANT = ('普通重要','专项')
DAILY = '日常'
MARKS = ('已标未复核','未标')
SMALL = '小事'
FULL = '完整'
RESULTS = ('通过','退回','附条件','待核')


def known(x):
    return isinstance(x, str) and x.strip() not in ('', U) and x == x.strip()


def monday(d):
    return d - timedelta(days=d.weekday())


def before(a, b):
    """Mixed precision in the same minute requires explicit ordering evidence."""
    ta, tb = a['_at'], b['_at']
    if ta.replace(second=0) != tb.replace(second=0):
        return ta < tb
    if len(a['at']) == len(b['at']) and ta != tb:
        return ta < tb
    return all(type(e.get('seq')) is int for e in (a,b)) and a['seq'] < b['seq']


DEFAULT_LOG = 'example.ledger'
LOCAL_NAME = re.compile(r'[\w-][\w.-]{0,119}')


def read_local(name, suffixes):
    """仅读取工具目录下的单层、单链接普通文件，不跟随符号链接。"""
    if (not isinstance(name, str) or not LOCAL_NAME.fullmatch(name)
            or Path(name).suffix not in suffixes):
        raise ValueError('请提供工具目录内的单个文件名，检查扩展名')
    if not hasattr(os, 'O_NOFOLLOW') or os.open not in os.supports_dir_fd:
        raise ValueError('需要支持安全目录读取的系统')
    folder = os.open(ROOT, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError('只接受单链接的普通文件')
            with os.fdopen(fd, 'rb', closefd=False) as f:
                data = f.read()
            after = os.fstat(fd)
            if (after.st_nlink != 1 or info.st_size != len(data)
                    or after.st_mtime_ns != info.st_mtime_ns):
                raise ValueError('文件读取过程中已变化')
            return data
        finally:
            os.close(fd)
    finally:
        os.close(folder)


def read_log(name):
    return read_local(name, ('.ledger',))


def read_evidence(name):
    return read_local(name, ('.md', '.txt'))


def check_ref(ref):
    if not known(ref):
        return False
    name, _, link = ref.rpartition('#')
    try:
        data = read_evidence(name)
    except (ValueError, OSError):
        return False
    if not data.strip():
        return False
    if re.fullmatch('[a-fA-F0-9]{64}', link):
        return sha256(data).hexdigest() == link.lower()
    m = re.fullmatch(r'L?([1-9]\d{0,7})(?:-L?([1-9]\d{0,7}))?', link)
    return bool(m and 1 <= int(m[1]) <= int(m[2] or m[1]) <= len(data.splitlines()))


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError
    return dict(pairs)


def load_roles(raw):
    cfg = json.loads(raw.decode('utf-8'), object_pairs_hook=unique)
    names = ('people', 'reviewers', 'checkers', 'special_checkers')
    if type(cfg) is not dict or set(cfg) != set(names):
        raise ValueError('角色配置字段不符')
    for key in ('people', 'checkers', 'special_checkers'):
        values = cfg[key]
        if (not isinstance(values, list) or not values or
                not all(known(x) and KEY.fullmatch(x) for x in values)
                or len(set(values)) != len(values)):
            raise ValueError('角色名须合法且不可重复')
    people = set(cfg['people'])
    mapping = cfg['reviewers']
    if (type(mapping) is not dict or not mapping or
            any(w not in people or r not in people or w == r
                for w, r in mapping.items())):
        raise ValueError('写验配对未登记或是同一人')
    if not set(cfg['special_checkers']) <= set(cfg['checkers']) <= people:
        raise ValueError('发前核资格超出名单')
    return tuple(cfg[k] for k in names)


try:
    _roles = read_local('roles.json', ('.json',))
    PEOPLE, REVIEWERS, CHECKERS, SPECIAL_CHECKERS = load_roles(_roles)
    ROLE_SHA = sha256(_roles).hexdigest()
except (OSError, ValueError, TypeError, RecursionError):
    print('result=REFUSED reason=角色配置缺失或不合法', file=sys.stderr)
    raise SystemExit(2) from None


# 规范化只用于提示疑似错行，不修改原始事件、编号或证据。
BAD_LEAD = re.compile(r'^[\s>*+.-]*TEAM\s*:?\s*\{|(?<![a-z0-9_])TEAM[\s:]*\{\s*"', re.I)


def parse(text):
    if text.startswith('\ufeff'):
        raise ValueError('L1:日志含 BOM，请另存为不带 BOM 的 UTF-8 后再核对')
    events, signatures, links, fatal = {}, {}, {}, []
    repeats = 0
    for n, line in enumerate(text.split('\n'), 1):
        if not line.startswith(PREFIX):
            if BAD_LEAD.search(unicodedata.normalize('NFKC', line)):
                fatal.append(f'L{n}:像事件行但行首不是「- TEAM 」')
            continue
        try:
            e = json.loads(line[len(PREFIX):], object_pairs_hook=unique)
            sig = json.dumps(e, sort_keys=True, allow_nan=False)
            if not isinstance(e, dict) or any(not known(e.get(k)) or not KEY.fullmatch(e[k])
                                              for k in ('id','eid')):
                raise ValueError
            k = e['eid']
            if k in events:
                if signatures[k] != sig:
                    fatal.append(f'L{n}:eid冲突:{k}')
                else:
                    repeats += 1
                continue
            if not TIME.fullmatch(e['at']) or e['event'] not in TYPES:
                raise ValueError
            if 'replaces' in e:
                old = e['replaces']
                if (old not in events or old in links or events[old]['id'] != e['id']
                        or events[old]['event'] != e['event']
                        or any(events[old].get(f) not in (None, e.get(f)) for f in ('round', 'pair'))):
                    fatal.append(f'L{n}:勘误须指向同一ID同类同轮或同一等待对中未被替换的旧事件')
                    continue
                links[old] = k
            signatures[k] = sig
            e.update(_at=datetime.fromisoformat(e['at']), _line=n)
            events[k] = e
        except (KeyError, TypeError, ValueError, RecursionError, OverflowError):
            fatal.append(f'L{n}:JSON/重复键/事件名/编号/时刻异常')
    if fatal:
        raise ValueError(' '.join(fatal))
    live = {k: e for k, e in events.items() if k not in links}
    for k in reversed(links):
        links[k] = links.get(links[k], links[k])
    return live, links, repeats


def tally(text, week, confirmed=False, ref_ok=check_ref):
    """week is the Monday of the requested week, using UTC+08:00.
    Group by the first report or review, so later evidence updates that same week.
    """
    events, links, repeats = parse(text)
    ids = defaultdict(list)
    for e in events.values():
        e['_ok'] = ref_ok(e.get('ref'))
        ids[e['id']].append(e)
    rows, issues, warnings = {}, [], []

    def within(e):
        return monday(e['_at'].date()) == week

    def row(key):
        if key not in rows:
            cols = CHAIN if key == '写验' else REPORT
            rows[key] = {c:set() for c in cols}
        return rows[key]

    invalid = defaultdict(set)

    def fault(group, cols, item, reason):
        row(group)
        invalid[group].update(cols)
        issues.append(f'{item}:{reason}')

    def unverified(group, cols, item, reason):
        fault(group, cols, item, reason)
        if group != '写验':
            invalid['汇报'].update(cols)

    def add(group, col, item):
        row(group)[col].add(item)
        if group != '写验':
            row('汇报')[col].add(item)

    row('写验')
    row('汇报')
    periods = []
    for item, items in ids.items():
        def pick(kind):
            return [e for e in items if e['event'] == kind]
        if (any(x['event'] in TYPES[:4] for x in items) and
                any(x['event'] not in TYPES[:4] for x in items)):
            raise ValueError(item+':链和汇报共用同一ID')
        reports = pick('首报')
        if reports or pick('说重') or pick('回告') or pick('发前核'):
            if len(reports) != 1:
                if any(within(e) for e in items):
                    fault('汇报', REPORT, item, '缺唯一首报，无法归周')
                continue
            a = reports[0]
            if not within(a) or a.get('kind') == DAILY:
                continue
            g = '汇报_' + (a['kind'] if a.get('kind') in IMPORTANT else U)
            if a.get('kind') not in IMPORTANT or not a['_ok']:
                unverified(g, REPORT, item, '首报类别或定位未证')
                continue
            add(g,'重要汇报',item)
            checker = a.get('check',U)
            v = events.get(links.get(checker,checker)) if known(checker) else None
            people = a.get('participants')
            eligible = SPECIAL_CHECKERS if a['kind'] != '普通重要' else CHECKERS
            if checker is None and any(x.get('v')==a.get('v') and x.get('original') is True and before(x,a)
                                       and x.get('reviewer') in eligible and isinstance(people,list)
                                       and x['reviewer'] not in people for x in pick('发前核')):
                unverified(g,REPORT[1:5],item,'写了没核过，却有同版更早的发前核')
            elif checker is None:
                add(g,'没核先说',item)
                mark = a.get('mark')
                if mark in MARKS:
                    add(g,mark,item)
                else:
                    unverified(g,REPORT[3:5],item,'缺未核首报标注')
            elif (v and v['_ok'] and v['event']=='发前核' and v['id']==item and
                  before(v,a) and known(a.get('v')) and v.get('v')==a['v'] and
                  v.get('original') is True and v.get('reviewer') in eligible and
                  isinstance(people,list) and people and all(
                      x in PEOPLE for x in people)
                  and v['reviewer'] not in people):
                add(g,'发前独核',item)
            else:
                unverified(g, REPORT[1:5],item,'发前核缺件、时序/版本/资格/参与者或原件未证')
            for e in pick('说重')+pick('回告'):
                if e['event']=='说重':
                    if e['_ok'] and known(e.get('why')) and before(a,e):
                        add(g,'说重',item)
                    else:
                        unverified(g,REPORT[5:7],item,'说重缺依据或先后未证')
                elif not e['_ok'] or not before(a,e):
                    unverified(g,REPORT[6:],item,'回告缺定位或先后未证')
                else:
                    add(g,'事后回告',item)
                    if type(e.get('corrected')) is not bool:
                        unverified(g,['其中已更正'],item,'回告缺更正标志')
                    elif e['corrected']:
                        if item in row(g)['说重']:
                            add(g,'其中已更正',item)
                        else:
                            unverified(g,REPORT[5:7],item,'更正缺说重认定')
            continue
        deliveries = pick('交件')
        flows = {str(e.get('flow')) for e in deliveries}
        if flows == {SMALL}:
            continue
        if flows != {FULL}:
            if any(within(e) for e in items):
                fault('写验', CHAIN+list(WAITS.values()), item, '缺交件或流程不唯一')
            continue
        rounds = defaultdict(list)
        actions = pick('换办法')+pick('停件')
        relevant = any(within(e) for e in items)
        bad = False
        for e in deliveries + pick('验回') + pick('派验') + actions:
            if type(e.get('round')) != int or e['round'] < 1 or not known(e.get('v')):
                bad = True
            else:
                rounds[e['round']].append(e)
        if bad or sorted(rounds)!=list(range(1,len(rounds)+1)):
            if relevant:
                fault('写验', CHAIN+(list(WAITS.values()) if pick('等起')+pick('等止') else []),
                      item, '轮次或版本缺失')
            continue
        results = []
        handed = []
        for n, group in sorted(rounds.items()):
            sent = [x for x in group if x['event']=='交件']
            done = [x for x in group if x['event']=='验回']
            if len(sent) != 1 or len(done) > 1:
                bad=True
                break
            d = sent[0]
            if (any(x['v'] != d['v'] or not x['_ok'] for x in sent + done)
                    or not known(d.get('writer')) or d['writer'] not in REVIEWERS
                    or REVIEWERS[d['writer']] != d.get('reviewer')):
                bad=True
                break
            if not done:
                if n != len(rounds):
                    bad=True
                elif within(d):
                    warnings.append(item+':交件待验回')
                continue
            if any(not all(before(x,r) for x in sent) or not known(d.get('writer'))
                   or not known(r.get('reviewer')) or d['writer']==r['reviewer']
                   or r['reviewer']!=REVIEWERS.get(d['writer'])
                   or r['reviewer']!=d.get('reviewer') or
                   r.get('result') not in RESULTS
                   or (r['result']=='通过' and r.get('blocks',[])) for r in done):
                bad=True
                break
            if len({x['result'] for x in done})!=1 or '通过' in results:
                bad=True
                break
            r=min(done,key=lambda x:x['_at'])
            if handed and not all(before(handed[-1],x) for x in sent):
                bad=True
                break
            results.append(r['result'])
            handed.append(r)
            assignments = [x for x in group if x['event']=='派验']
            if within(r) and (len(assignments) != 1 or not all(
                    x['_ok'] and x['v']==d['v'] and before(d,x) and before(x,r)
                    and x.get('reviewer',d['reviewer']) == d['reviewer'] for x in assignments)):
                warnings.append(item+':派验缺失或异常，交接间隔未证')
        if bad and (relevant or any(within(x) for x in pick('验回'))):
            fault('写验',CHAIN,item,'交验版本/凭据/轮序/写验人或结论冲突')
        elif handed and within(handed[0]):
            add('写验','链条',item)
            if '通过' not in results:
                add('写验','未结',item)
            elif results.index('通过')<2:
                add('写验',['首轮过','第二轮过'][results.index('通过')],item)
        for e in actions:
            if within(e):
                if (not bad and e['_ok'] and known(e.get('why')) and
                        any(x['event']=='验回' and before(x,e) and x['v']==e['v']
                            for x in rounds[e['round']])):
                    add('写验', e['event'], item)
                else:
                    fault('写验',[e['event']],item,'裁定缺依据或版本')
        for action,n in [('换办法',2),('停件',3)]:
            if len(results) < n:
                continue
            needs_action = (results[1] == '退回' or handed[1].get('blocks')
                            if n == 2 else results.count('退回') >= 3)
            if needs_action:
                ix=1 if n==2 else [i for i,r in enumerate(results) if r=='退回'][2]
                if within(handed[ix]) and not any(e['event']==action and e['round']>=ix+1
                        and before(handed[ix],e) and e['_ok'] and known(e.get('why')) for e in actions):
                    fault('写验',[action],item,'已到条件，缺'+action+'裁定')
        waits=pick('等起')+pick('等止')
        for pair in {str(x.get('pair')) for x in waits}:
            starts=[e for e in pick('等起') if e.get('pair')==pair]
            ends=[e for e in pick('等止') if e.get('pair')==pair]
            if len(starts)!=1:
                if any(within(x) for x in waits):
                    fault('写验',WAITS.values(),item,'缺唯一等起')
                continue
            a=starts[0]
            col=WAITS.get(str(a.get('wait_for')))
            if a.get('free') is False:
                continue
            expected={'写':{e.get('reviewer') for e in deliveries if known(e.get('reviewer'))},
                      '验':{e.get('writer') for e in deliveries if known(e.get('writer'))}}
            if not col or not known(a.get('who')) or a['who'] not in expected[a['wait_for']] or not known(a.get('pair')) or not a['_ok'] or (
                    a.get('free') is not True or len(ends)!=1 or not ends[0]['_ok']
                    or not known(ends[0].get('why')) or ends[0]['_at']<=a['_at']):
                if within(a):
                    fault('写验',[col] if col else WAITS.values(),item,'缺等止、空闲证据或时长未证')
                continue
            periods.append((a,ends[0],col))
    samples=defaultdict(list)
    for a,b,col in periods:
        if not within(a):
            continue
        if any(x is not a and x['who']==a['who'] and x['_at']<b['_at'] and
               a['_at']<y['_at'] for x,y,_ in periods):
            fault('写验',[col],a['id'],'同人空等重叠')
        else:
            samples[col].append((b['_at']-a['_at']).total_seconds()/60)
    totals={}
    for group, counts in rows.items():
        totals[group]={}
        for col, group_ids in counts.items():
            val=len(group_ids)
            if col in invalid[group] or (not val and not confirmed):
                val=U
            totals[group][col]=val
    for col in WAITS.values():
        v=samples[col]
        totals['写验'][col]=round(median(v),3) if v and col not in invalid['写验'] else U
        totals['写验'][col+'样本数']=len(v)
        if not v:
            warnings.append(col+':无可用的等起/等止配对')
    if not confirmed:
        for name, cols in rows.items():
            missing=[key for key,val in cols.items() if not val]
            if missing:
                warnings.append(name+':无对应事件且未人工核齐='+','.join(missing))
    return totals, issues, warnings, (len(events),repeats,len(links))


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--log', default=DEFAULT_LOG, help='同目录的 .ledger 文件名')
    parser.add_argument('--week',type=date.fromisoformat,help='东八区自然周内任意一天 YYYY-MM-DD，默认今天')
    parser.add_argument('--confirmed-week',action='store_true',help='协调人已人工核齐本周漏记后才可传')
    args=parser.parse_args(argv)
    week=monday(args.week or datetime.now(TZ).date())
    try:
        data=read_log(args.log)
        print('log='+args.log, file=sys.stderr)
        text=data.decode('utf-8')
        if args.confirmed_week and week > monday(datetime.now(TZ).date()):
            raise ValueError('不能核齐未来周')
        if args.confirmed_week and not any(l.startswith(PREFIX) for l in text.splitlines()):
            raise ValueError('全日志无TEAM，不能按齐件记零')
        totals,issues,warnings,(active,repeats,replaced)=tally(text,week,args.confirmed_week)
        through = week + timedelta(days=6)
        if read_log(args.log) != data:
            raise ValueError('日志已变化，请重算')
    except (TypeError, KeyError, OverflowError, OSError, UnicodeError, RecursionError):
        print('result=UNKNOWN reason=文件不可读或字段类型不合法')
        return 2
    except ValueError as exc:
        print('result=UNKNOWN reason='+json.dumps(str(exc),ensure_ascii=False))
        return 2
    print(f'week={week} through={through} roles_sha256={ROLE_SHA} log_sha256={sha256(data).hexdigest()} '
          f'active_all={active} dedup_all={repeats} replaces_all={replaced} confirmed={int(args.confirmed_week)}')
    for group in sorted(totals):
        print('table='+group,*(f'{k}={v}' for k,v in totals[group].items()))
    for key, msgs in [('issue',issues),('missing',warnings)]:
        for msg in sorted(set(msgs)):
            print(key+'='+json.dumps(msg,ensure_ascii=False))
    result='CHECK' if issues else ('NO_EVENTS' if not active else 'COUNTED')
    print(f'result={result} issues={len(issues)} notes={len(warnings)}')
    return int(bool(issues))


if __name__=='__main__':
    sys.exit(main())

