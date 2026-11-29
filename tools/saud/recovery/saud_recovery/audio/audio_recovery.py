#!/usr/bin/env python3
# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""Read-only audio diagnostics for locally owned game captures; Python 3.9+."""
import argparse, collections, json, math, pathlib, sys, wave, array

STAGES = ('request','open','decode','submit','mix','output')

def load_trace(path):
    clips = collections.defaultdict(dict)
    with open(path, encoding='utf-8-sig') as f:
        for n,line in enumerate(f,1):
            if not line.strip(): continue
            try:
                e=json.loads(line)
                clip, stage, status=e['clip'],e['stage'],e['status']
                if not isinstance(clip,str) or not clip or stage not in STAGES or status not in ('ok','error','silent'):
                    raise ValueError('invalid clip/stage/status')
                if 'frames' in e and (type(e['frames']) is not int or e['frames']<0): raise ValueError('invalid frames')
                clips[clip].setdefault(stage,[]).append(e)
            except (ValueError, KeyError, TypeError) as exc:
                raise ValueError(f'{path}:{n}: {exc}') from exc
    return clips

def stage_status(events):
    if not events: return 'not_observed'
    states={e['status'] for e in events}
    if states=={'ok'}:
        return 'zero_frames' if all('frames' in e for e in events) and sum(e['frames'] for e in events)==0 else 'ok'
    if len(states)>1: return 'mixed'
    return next(iter(states))

HINTS={
 'request':'Inspect voice trigger, language/voice bank selection, and replay alignment.',
 'open':'Inspect asset path, bank index, file read offsets, and read return values.',
 'decode':'Inspect ATRAC streaming NIDs, frame counts, buffer updates, format and decoder return codes.',
 'submit':'Inspect decoded PCM submission, guest endian/layout, queue and notification lifecycle.',
 'mix':'Inspect voice routing, gain, channel layout and libmixer notifications.',
 'output':'Inspect host output, channel mapping, device format and audio buffer underruns.'}

def compare_trace(reference,native):
    results=[]
    for clip, ref in sorted(reference.items()):
        nat=native.get(clip,{})
        rows=[]; first=None
        for stage in STAGES:
            a,b=stage_status(ref.get(stage)),stage_status(nat.get(stage))
            rows.append({'stage':stage,'reference':a,'native':b})
            if first is None and a=='ok' and b!='ok': first=stage
        results.append({'clip':clip,'first_observed_difference':first,'next_check':HINTS.get(first),'stages':rows})
    return {'clips':results,'native_only':sorted(set(native)-set(reference)),'warning':'Missing trace events are not proof of missing audio. Match the same clip instance and capture interval. Mixed events need manual review.'}

def wav_info(path):
    with wave.open(str(path),'rb') as w:
        c,rate,width,frames=w.getnchannels(),w.getframerate(),w.getsampwidth(),w.getnframes()
        if width!=2: raise ValueError('Use uncompressed signed 16-bit PCM WAV (no resampling for exact comparison).')
        sums=[0]*c; peaks=[0]*c; zeros=[0]*c; clips=[0]*c; n=0
        while True:
            raw=w.readframes(8192)
            if not raw: break
            a=array.array('h'); a.frombytes(raw)
            if sys.byteorder!='little': a.byteswap()
            if len(a)%c: raise ValueError('Truncated PCM frame')
            n+=len(a)//c
            for i,v in enumerate(a):
                j=i%c; sums[j]+=v*v; peaks[j]=max(peaks[j],abs(v)); zeros[j]+=v==0; clips[j]+=v in (-32768,32767)
        if n!=frames: raise ValueError('Truncated WAV data')
        return {'channels':c,'rate':rate,'frames':frames,'duration_seconds':frames/rate,'channel_stats':[{'peak':peaks[j],'rms_dbfs':round(20*math.log10(math.sqrt(sums[j]/n)/32768),2) if n and sums[j] else None,'zero_fraction':zeros[j]/n if n else None,'full_scale_samples':clips[j]} for j in range(c)]}

def compare_wav(ref,nat,ref_start=0,nat_start=0,limit=None):
    a,b=wav_info(ref),wav_info(nat)
    result={'reference':a,'native':b,'comparison':None,'warnings':[]}
    if (a['channels'],a['rate'])!=(b['channels'],b['rate']):
        result['warnings'].append('Format differs; no exact PCM comparison performed. Inspect channel layout and sample rate.'); return result
    if min(ref_start,nat_start)<0 or ref_start>=a['frames'] or nat_start>=b['frames'] or (limit is not None and limit<=0): raise ValueError('Invalid frame offset or limit; captures must contain audio frames.')
    n=min(a['frames']-ref_start,b['frames']-nat_start)
    if limit is not None:n=min(n,limit)
    c=a['channels']; different=[0]*c; se=[0]*c; power=[0]*c; first=None; done=0
    with wave.open(str(ref),'rb') as x,wave.open(str(nat),'rb') as y:
        x.setpos(ref_start); y.setpos(nat_start)
        while done<n:
            k=min(8192,n-done); p=array.array('h');q=array.array('h');p.frombytes(x.readframes(k));q.frombytes(y.readframes(k))
            if sys.byteorder!='little':p.byteswap();q.byteswap()
            if len(p)!=k*c or len(q)!=k*c: raise ValueError('Truncated PCM comparison')
            for i,(u,v) in enumerate(zip(p,q)):
                j=i%c; d=u-v; se[j]+=d*d; power[j]+=u*u
                if d:
                    different[j]+=1
                    if first is None:first=done+i//c
            done+=k
    result['comparison']={'frames_compared':n,'reference_start_frame':ref_start,'native_start_frame':nat_start,'first_different_relative_frame':first,'exact_match_in_compared_window':first is None,'channel_metrics':[{'different_samples':different[j],'rmse':round(math.sqrt(se[j]/n),4),'snr_db':round(10*math.log10(power[j]/se[j]),3) if se[j] and power[j] else None} for j in range(c)]}
    result['warnings'].append('Exact comparison requires matching clip, channel order, timing, and capture point. Final mix cannot prove individual voice fidelity. Uncompared frames are not validated.')
    return result

def raw_to_wav(source,out,rate,channels,endian,order=None):
    if rate<=0 or channels<=0 or channels>32:raise ValueError('Invalid PCM format')
    if order is None:order=list(range(channels))
    if sorted(order)!=list(range(channels)):raise ValueError('Order must be a full permutation of zero-based input channels')
    source=pathlib.Path(source);out=pathlib.Path(out)
    if source.stat().st_size%(2*channels):raise ValueError('Incomplete input PCM frame')
    # Exclusive create: never overwrite captures or existing files.
    with source.open('rb') as f,out.open('xb') as target,wave.open(target,'wb') as w:
        w.setnchannels(channels);w.setsampwidth(2);w.setframerate(rate)
        while True:
            raw=f.read(8192*channels*2)
            if not raw:break
            a=array.array('h');a.frombytes(raw)
            if sys.byteorder!=endian:a.byteswap()
            if order!=list(range(channels)):a=array.array('h',(a[i+j] for i in range(0,len(a),channels) for j in order))
            if sys.byteorder!='little':a.byteswap()
            w.writeframesraw(a.tobytes())
    return wav_info(out)

def main():
    p=argparse.ArgumentParser(description=__doc__);s=p.add_subparsers(dest='cmd',required=True)
    t=s.add_parser('trace');t.add_argument('reference');t.add_argument('native')
    w=s.add_parser('wav');w.add_argument('reference');w.add_argument('native');w.add_argument('--ref-start',type=int,default=0);w.add_argument('--native-start',type=int,default=0);w.add_argument('--frames',type=int)
    r=s.add_parser('raw-to-wav');r.add_argument('source');r.add_argument('output');r.add_argument('--rate',type=int,required=True);r.add_argument('--channels',type=int,required=True);r.add_argument('--endian',choices=('big','little'),required=True);r.add_argument('--order',type=int,nargs='+')
    a=p.parse_args()
    try:
        if a.cmd=='trace':result=compare_trace(load_trace(a.reference),load_trace(a.native))
        elif a.cmd=='wav':result=compare_wav(a.reference,a.native,a.ref_start,a.native_start,a.frames)
        else:result=raw_to_wav(a.source,a.output,a.rate,a.channels,a.endian,a.order)
        print(json.dumps(result,indent=2,allow_nan=False));return 0
    except (OSError,ValueError,wave.Error,EOFError) as e:print(f'ERROR: {e}',file=sys.stderr);return 2
if __name__=='__main__':sys.exit(main())
