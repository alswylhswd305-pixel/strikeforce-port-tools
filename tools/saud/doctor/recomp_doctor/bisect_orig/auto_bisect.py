# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
import argparse, subprocess, tempfile, pathlib, sys, json

def git(repo,*args):
    return subprocess.check_output(['git','-C',str(repo),*args],text=True).strip()

def search(commits, test):
    lo,hi=0,len(commits)-1
    if test(commits[lo])!=0 or test(commits[hi])!=1: raise RuntimeError('Endpoints must be GOOD (0) and BAD (1)')
    while hi-lo>1:
        mid=(lo+hi)//2; result=test(commits[mid])
        if result not in (0,1): raise RuntimeError('Inconclusive test; stopping without guessing')
        if result==0: lo=mid
        else: hi=mid
    return commits[hi]

def main():
    p=argparse.ArgumentParser(); p.add_argument('--repo',required=True); p.add_argument('--good',required=True); p.add_argument('--bad',required=True); p.add_argument('--test',required=True,help='Absolute path to Python test script; cwd is candidate worktree'); p.add_argument('--timeout',type=int,default=900); p.add_argument('--report',default='bisect_report.json'); a=p.parse_args()
    repo=pathlib.Path(a.repo).resolve(); script=pathlib.Path(a.test).resolve(); report=pathlib.Path(a.report).resolve(); history=[]
    good=git(repo,'rev-parse',a.good+'^{commit}'); bad=git(repo,'rev-parse',a.bad+'^{commit}')
    chain=git(repo,'rev-list','--first-parent',bad).splitlines()
    if good not in chain or good==bad: p.error('GOOD must precede BAD on first-parent history')
    commits=list(reversed(chain[:chain.index(good)+1]))
    with tempfile.TemporaryDirectory(prefix='saud_bisect_') as tmp:
        work=pathlib.Path(tmp)/'candidate'; git(repo,'worktree','add','--detach',str(work),good)
        try:
            def test(commit):
                git(work,'checkout','--detach','--force',commit); git(work,'clean','-ffdx')
                try: r=subprocess.run([sys.executable,str(script)],cwd=work,timeout=a.timeout,capture_output=True,text=True,errors='replace'); code=r.returncode; output=r.stdout+'\n'+r.stderr
                except subprocess.TimeoutExpired: code=125; output='TIMEOUT'
                history.append({'commit':commit,'code':code,'output':output[-20000:]}); print(commit[:12],{0:'GOOD',1:'BAD'}.get(code,'UNKNOWN'),flush=True); return code
            result=search(commits,test); data={'candidate':result,'status':'candidate_only','tests':history}; print('First bad candidate:',result)
        except Exception as e:
            data={'status':'inconclusive','error':str(e),'tests':history}; print(e,file=sys.stderr)
        finally:
            report.write_text(json.dumps(data,indent=2),encoding='utf-8'); git(repo,'worktree','remove','--force',str(work))
    return 0 if data['status']=='candidate_only' else 2
if __name__=='__main__': sys.exit(main())
