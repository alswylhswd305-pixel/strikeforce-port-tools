# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
import argparse,json,collections,pathlib,subprocess,time,sys

def read(p):
    rows=[]
    for n,line in enumerate(pathlib.Path(p).read_text(encoding='utf-8').splitlines(),1):
        if not line.strip(): continue
        try: r=json.loads(line); assert isinstance(r,dict); assert isinstance(r['event'],str); rows.append(r)
        except (ValueError,KeyError,AssertionError) as e: raise ValueError(f'{p}:{n}: invalid event') from e
    return rows

def analyze(rows):
    owners={}; waits={}; cycles=set(); warnings=[]
    for r in rows:
        e=r['event']; t=str(r.get('thread','')); lock=str(r.get('lock',''))
        if e in ('acquire','release','wait','cancel') and (not t or not lock): raise ValueError('lock event requires thread and lock')
        if e=='acquire': owners[lock]=t; waits.pop(t,None)
        elif e=='release':
            if owners.get(lock)==t: owners.pop(lock)
            else: warnings.append(f'unmatched release: {lock} by {t}')
        elif e=='wait': waits[t]=lock
        elif e=='cancel': waits.pop(t,None)
        graph={a:owners[b] for a,b in waits.items() if b in owners and owners[b]!=a}
        for a in graph:
            path=[]; b=a
            while b in graph and b not in path: path.append(b); b=graph[b]
            if b in path: cycles.add(tuple(sorted(path[path.index(b):])))
    return {'suspected_cycles':[list(c) for c in sorted(cycles)],'pending_waits':waits,'warnings':warnings,'event_counts':dict(collections.Counter(r['event'] for r in rows))}

def compare(a,b):
    def states(rows):
        out={}; counts=collections.Counter()
        for r in rows:
            if r['event']=='checkpoint':
                name=r['name']; counts[name]+=1; out[(name,counts[name])]=r['state']
        return out
    x,y=states(a),states(b); diffs=[]
    for k in sorted(x.keys()|y.keys()):
        if k not in x or k not in y: diffs.append({'checkpoint':k,'missing':'reference' if k not in x else 'native'})
        elif x[k]!=y[k]: diffs.append({'checkpoint':k,'reference':x[k],'native':y[k]})
    return {'matched_checkpoints':len(x.keys()&y.keys()),'differences':diffs,'comparable':bool(x.keys()&y.keys())}

def main():
    p=argparse.ArgumentParser(); s=p.add_subparsers(dest='cmd',required=True)
    a=s.add_parser('locks'); a.add_argument('trace'); a=s.add_parser('compare'); a.add_argument('reference'); a.add_argument('native'); a=s.add_parser('run'); a.add_argument('--timeout',type=float,default=60); a.add_argument('command',nargs=argparse.REMAINDER)
    args=p.parse_args()
    if args.cmd=='locks': result=analyze(read(args.trace))
    elif args.cmd=='compare': result=compare(read(args.reference),read(args.native))
    else:
        cmd=args.command; cmd=cmd[1:] if cmd and cmd[0]=='--' else cmd
        if not cmd or args.timeout<=0: p.error('command and positive timeout required')
        start=time.monotonic()
        with open('run.stdout.log','wb') as out,open('run.stderr.log','wb') as err:
            try: r=subprocess.run(cmd,stdout=out,stderr=err,timeout=args.timeout); result={'exit_code':r.returncode,'timed_out':False}
            except subprocess.TimeoutExpired: result={'exit_code':None,'timed_out':True}
        result['seconds']=round(time.monotonic()-start,2)
    print(json.dumps(result,indent=2,ensure_ascii=True)); return 0
if __name__=='__main__':
    try: sys.exit(main())
    except (ValueError,OSError,KeyError) as e: sys.exit(str(e))
