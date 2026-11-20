"""Second run of the prompt-cache rebuild count (2026-10-20 to 2026-11-18).

Same rules as analyze_cache.py, with two changes: prices as of November 2026,
and the main conversation and each subagent are counted as separate threads,
so a subagent starting is not read as a model switch.
Dates are fixed in START and END below. Prints totals only.

    python3 analyze_cache_threads.py
"""
import json,glob,os,collections,sys
from datetime import datetime,timezone,date
root=os.path.expanduser('~/.claude/projects')
START,END=date(2026,10,20),date(2026,11,18)
# base $/MTok, read mult  (skill table cached 2026-11-03 + prompt-caching economics)
P=[("fable-5-2",8,0.025),("mythos-5-2",8,0.025),("fable-5-1",10,0.025),("fable",10,0.1),
   ("opus-5-5",4,0.05),("opus-5",5,0.1),("opus-4",5,0.1),("sonnet-5-5",2,0.05),("sonnet-5",2,0.1),
   ("haiku-5-5",0.1,0.1),("haiku-4-5",1,0.1)]
def price(m):
    for k,b,r in P:
        if k in (m or ''): return b,r
    return 0,0.1
def ts(s): return datetime.fromisoformat(s.replace('Z','+00:00')).astimezone(timezone.utc)
req={}; compacts=collections.defaultdict(list)
for f in glob.glob(root+'/**/*.jsonl',recursive=True):
    try: fh=open(f)
    except OSError: continue
    for line in fh:
        if '"usage"' not in line and 'compact_boundary' not in line: continue
        try: r=json.loads(line)
        except Exception: continue
        t=r.get('type')
        if t=='system' and r.get('subtype')=='compact_boundary' and r.get('timestamp'):
            th=(r.get('sessionId'), 'sub:'+os.path.basename(f) if '/subagents/' in f else 'main')
            compacts[th].append(ts(r['timestamp'])); continue
        if t!='assistant' or not r.get('timestamp'): continue
        m=r.get('message') or {}; u=m.get('usage')
        if not u or m.get('model')=='<synthetic>': continue
        rid=r.get('requestId') or f"{f}:{r.get('uuid')}"
        aid=r.get('agentId')
        th=(r.get('sessionId'), ('sub:'+str(aid)) if (aid or r.get('isSidechain')) else 'main')
        req[rid]=dict(ts=ts(r['timestamp']),model=m.get('model',''),u=u,th=th,sub=th[1]!='main',
                      effort=r.get('effort'),speed=u.get('speed'))
rows=sorted(req.values(),key=lambda r:r['ts'])
def cost(r):
    u=r['u']; b,rm=price(r['model'])
    if r['speed']=='fast': b*=2
    cc=u.get('cache_creation') or {}
    w5=cc.get('ephemeral_5m_input_tokens',0); w1=cc.get('ephemeral_1h_input_tokens',0)
    if not cc: w1=u.get('cache_creation_input_tokens',0)
    write=(w5*1.25+w1*2)*b/1e6
    tot=write+u.get('input_tokens',0)*b/1e6+u.get('cache_read_input_tokens',0)*b*rm/1e6+u.get('output_tokens',0)*b*5/1e6
    return tot,write,w5,w1
prev={}; ci=collections.defaultdict(int)
S=collections.Counter(); cause=collections.defaultdict(lambda:[0,0.0,0]); size=collections.defaultdict(lambda:[0,0.0])
bym=collections.defaultdict(lambda:[0,0.0,0,0.0]); days=collections.defaultdict(lambda:[0,0.0,0.0]); sess=set()
unpriced=collections.Counter()
for r in rows:
    u=r['u']; th=r['th']; p=prev.get(th); prev[th]=r
    d=r['ts'].date()
    if not(START<=d<=END): continue
    tot,write,w5,w1=cost(r)
    if price(r['model'])[0]==0: unpriced[r['model']]+=1
    cre=u.get('cache_creation_input_tokens',0); rd=u.get('cache_read_input_tokens',0); inp=u.get('input_tokens',0)
    S['req']+=1; S['cost']+=tot; S['write$']+=write; S['w5']+=w5; S['w1']+=w1; S['read']+=rd; S['inp']+=inp; S['cre']+=cre
    S['sub_req']+=r['sub']; S['fast']+=(r['speed']=='fast'); S['long']+=(inp+cre+rd>200_000)
    sess.add(th[0]); bm=bym[r['model']]; bm[0]+=1; bm[1]+=tot
    dd=days[d]; dd[1]+=tot
    if cre<50_000: continue
    S['cold']+=1; S['cold$']+=write; S['cold_sub']+=r['sub']; S['cold_sub$']+=write*r['sub']; S['cold_w5']+=w5; S['cold_w1']+=w1
    bm[2]+=1; bm[3]+=write; dd[0]+=1; dd[2]+=write
    if p is None: why='subagent start' if r['sub'] else 'session start or resume'
    else:
        gap=(r['ts']-p['ts']).total_seconds()
        comp=any(p['ts']<c<=r['ts'] for c in compacts.get((th[0],'main'),[])) if not r['sub'] else False
        if comp: why='compaction'
        elif gap>3600: why='idle over 1h'
        elif p['model']!=r['model']: why='model switch'
        elif p['speed']!=r['speed']: why='fast mode toggle'
        elif p['effort']!=r['effort']: why='effort change'
        elif gap>300: why='idle 5m-1h'
        else: why='other, under 5 min, same model'
    c=cause[why]; c[0]+=1; c[1]+=write; c[2]+=cre
    k='<100k' if cre<100_000 else '<300k' if cre<300_000 else '<600k' if cre<600_000 else '>=600k'
    size[k][0]+=1; size[k][1]+=write
n=len(days)
print(f"window {START}..{END}: {n} days with data, {S['req']} requests, {len(sess)} sessions, subagent reqs {S['sub_req']}, fast reqs {S['fast']}, >200k reqs {S['long']}")
print(f"total ${S['cost']:.0f}; cache-write ${S['write$']:.0f}; hit ratio {S['read']/(S['read']+S['inp']+S['cre'])*100:.1f}%")
print(f"rebuilds {S['cold']} = {S['cold']/S['req']*100:.2f}% of requests; rebuild ${S['cold$']:.0f} = {S['cold$']/S['cost']*100:.1f}% of spend; per day {S['cold']/n:.1f} rebuilds ${S['cold$']/n:.0f}")
print(f"rebuilds in subagents {S['cold_sub']} (${S['cold_sub$']:.0f})")
print(f"written tokens 5m {S['w5']/1e6:.1f}M vs 1h {S['w1']/1e6:.1f}M; in rebuilds 5m {S['cold_w5']/1e6:.1f}M 1h {S['cold_w1']/1e6:.1f}M")
print('unpriced',dict(unpriced))
print(f"\n{'cause':<34}{'n':>6}{'n%':>6}{'$':>9}{'$%':>6}{'avg k':>8}")
for w,(c,dl,tok) in sorted(cause.items(),key=lambda kv:-kv[1][1]):
    print(f"{w:<34}{c:>6}{c/S['cold']*100:>5.0f}%{dl:>9.0f}{dl/S['cold$']*100:>5.0f}%{tok/c/1000:>8.0f}")
print()
for k in ('<100k','<300k','<600k','>=600k'): print(f"{k:<8}{size[k][0]:>6} ${size[k][1]:>8.0f}")
print()
for m,(c,dl,cc,cd) in sorted(bym.items(),key=lambda kv:-kv[1][1]): print(f"{m:<28}{c:>7} ${dl:>8.0f}  rebuilds {cc:>5} ${cd:>7.0f}")
dc=sorted(v[2] for v in days.values()); print('\ndaily rebuild $ min/median/max', round(dc[0]),round(dc[len(dc)//2]),round(dc[-1]))
