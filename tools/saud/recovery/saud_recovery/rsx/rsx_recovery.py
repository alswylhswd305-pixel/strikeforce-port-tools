# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""Read-only graphics diagnostics for normalized PS3/native traces and screenshots."""
import argparse, json, math, sys
from pathlib import Path
from collections import Counter, defaultdict


def load_trace(path):
    out = []
    with open(path, encoding='utf-8-sig') as f:
        for n, line in enumerate(f, 1):
            if not line.strip(): continue
            try:
                e = json.loads(line)
                if not isinstance(e, dict) or not isinstance(e.get('frame'), str) or not e['frame'] or not isinstance(e.get('event'), str):
                    raise ValueError('frame and event must be nonempty strings')
                if e['event'] not in {'clear','draw','flush','present','drop','end'}: raise ValueError('unknown event')
                for k in ('pass','draw','reason','role'):
                    if k in e and not isinstance(e[k], str): raise ValueError(f'{k} must be string')
                for k in ('has_depth','has_color','depth_test','depth_write','blend','cull','depth_only','mid_frame'):
                    if k in e and not isinstance(e[k], bool): raise ValueError(f'{k} must be boolean')
                if 'depth_offset' in e and (type(e['depth_offset']) is not int or e['depth_offset'] < 0): raise ValueError('invalid depth_offset')
                out.append(e)
            except (ValueError, TypeError) as exc: raise ValueError(f'{path}:{n}: {exc}') from exc
    if not out: raise ValueError(f'{path}: empty trace')
    return out

STATE = ('has_depth','has_color','depth_test','depth_write','blend','cull','color_mask','depth_func','role','shader_semantic')

def inspect(events):
    frames = defaultdict(list)
    for e in events: frames[e['frame']].append(e)
    findings=[]
    for frame, es in frames.items():
        def note(code, i, **detail): findings.append(dict(frame=frame, index=i, code=code, **detail))
        presented=False; last=None; ended=False
        for i,e in enumerate(es):
            kind=e['event']
            if ended: note('EVENT_AFTER_END',i)
            if kind=='draw' and presented: note('DRAW_AFTER_PRESENT',i,pass_id=e.get('pass'))
            if e.get('depth_offset')==0 and e.get('has_depth') is False and e.get('role')=='depth_required': note('ZERO_DEPTH_SENTINEL_SUSPECT',i)
            if kind=='drop': note('DRAW_DROP',i,reason=e.get('reason','unknown'))
            if kind=='present':
                if presented: note('MULTIPLE_PRESENTS',i)
                if last and last.get('event')=='clear' and last.get('depth_only') is True: note('PRESENT_AFTER_DEPTH_CLEAR_SUSPECT',i)
                if last and last.get('event')=='flush' and last.get('mid_frame') is True: note('PRESENT_AFTER_MIDFRAME_FLUSH_SUSPECT',i)
                presented=True
            if kind=='end': ended=True
            last=e
        if not ended: note('INCOMPLETE_CAPTURE',len(es))
        elif not presented: note('NO_PRESENT_IN_COMPLETE_FRAME',len(es))
    return {'frames':len(frames),'findings':findings,'event_counts':dict(Counter(e['event'] for e in events))}


def compare(ref, native):
    def group(events):
        out=defaultdict(list)
        for e in events: out[e['frame']].append(e)
        return out
    r,n=group(ref),group(native)
    report={'reference_only_frames':sorted(r.keys()-n.keys()),'native_only_frames':sorted(n.keys()-r.keys()),'frames':[]}
    for f in r:
        if f not in n: continue
        def draws(es):
            seq=[]; d={}; dup=[]; missing=0
            for e in es:
                if e['event']!='draw': continue
                if not e.get('pass') or not e.get('draw'): missing+=1; continue
                k=(e['pass'],e['draw']); seq.append(k)
                if k in d: dup.append(k)
                d[k]=e
            return seq,d,dup,missing
        rs,rd,rdup,rm=draws(r[f]); ns,nd,ndup,nm=draws(n[f])
        x={'frame':f,'reference_complete':any(e['event']=='end' for e in r[f]),'native_complete':any(e['event']=='end' for e in n[f]),'reference_draws':len(rs)+rm,'native_draws':len(ns)+nm}
        if rdup or ndup or rm or nm or not x['reference_complete'] or not x['native_complete']:
            x.update(status='unknown',reason='incomplete frame or nonunique/missing semantic draw IDs',reference_duplicate_ids=rdup,native_duplicate_ids=ndup,reference_unkeyed=rm,native_unkeyed=nm)
        else:
            diffs=[]; unknown=0; compared=0
            for k in rs:
                if k not in nd: continue
                for field in STATE:
                    if field not in rd[k] or field not in nd[k]: unknown+=1; continue
                    compared+=1
                    if rd[k][field]!=nd[k][field]: diffs.append({'pass':k[0],'draw':k[1],'field':field,'reference':rd[k][field],'native':nd[k][field]})
            missing=[k for k in rs if k not in nd]; extra=[k for k in ns if k not in rd]
            order=[k for k in rs if k in nd] != [k for k in ns if k in rd]
            x.update(status='different' if missing or extra or order or diffs else 'unknown' if not compared or unknown else 'match_observed_fields',missing_draws=missing,extra_draws=extra,order_changed=order,state_differences=diffs,compared_fields=compared,unknown_fields=unknown)
        report['frames'].append(x)
    return report


def image_metrics(reference,native,roi=None,threshold=12,black_threshold=10):
    from PIL import Image, ImageChops, ImageStat
    if not 0<=threshold<=255 or not 0<=black_threshold<=255: raise ValueError('thresholds must be 0..255')
    with Image.open(reference) as a0, Image.open(native) as b0:
        a,b=a0.convert('RGB'),b0.convert('RGB')
    if a.size!=b.size: raise ValueError('image size differs; capture same resolution, do not silently resize')
    if roi:
        x,y,w,h=roi
        if x<0 or y<0 or w<=0 or h<=0 or x+w>a.width or y+h>a.height: raise ValueError('ROI outside image')
        a,b=a.crop((x,y,x+w,y+h)),b.crop((x,y,x+w,y+h))
    diff=ImageChops.difference(a,b); n=a.width*a.height
    h=ImageChops.lighter(ImageChops.lighter(*diff.split()[:2]),diff.split()[2]).histogram()
    def black(im):
        r,g,b=im.split(); hist=ImageChops.lighter(ImageChops.lighter(r,g),b).histogram(); return sum(hist[:black_threshold+1])/n
    rms=math.sqrt(sum(v*v for v in ImageStat.Stat(diff).rms)/3)
    return {'size':list(a.size),'roi':roi,'mae_rgb':sum(ImageStat.Stat(diff).mean)/3,'rmse_rgb':rms,'psnr_db':None if rms==0 else 20*math.log10(255/rms),'identical_rgb':rms==0,'changed_pixel_fraction':sum(h[threshold+1:])/n,'reference_black_fraction':black(a),'native_black_fraction':black(b),'threshold':threshold,'black_threshold':black_threshold}


def triage(reference,gpu,display,roi=None):
    rg=image_metrics(reference,gpu,roi); gd=image_metrics(gpu,display,roi); rd=image_metrics(reference,display,roi)
    if rg['reference_black_fraction']>0.8: hint='reference_scene_too_dark_for_black_screen_heuristic'
    elif gd['reference_black_fraction']<0.2 and gd['native_black_fraction']>0.95: hint='investigate_present_composite_swapchain_or_display_capture'
    elif rg['native_black_fraction']>0.95: hint='investigate_render_target_draw_depth_shader_or_capture_selection'
    else: hint='no_decisive_black_screen_signature'
    return {'hint':hint,'reference_vs_gpu':rg,'gpu_vs_display':gd,'reference_vs_display':rd,'caution':'Heuristic only: captures must represent the same frame, camera, crop and color pipeline.'}


def main():
    p=argparse.ArgumentParser(description=__doc__); p.add_argument('--out',help='JSON report path; never overwrites an existing file'); sub=p.add_subparsers(dest='cmd',required=True)
    a=sub.add_parser('inspect'); a.add_argument('trace')
    a=sub.add_parser('compare'); a.add_argument('reference'); a.add_argument('native')
    for name in ('image','triage'):
        a=sub.add_parser(name); a.add_argument('reference'); a.add_argument('native' if name=='image' else 'gpu');
        if name=='triage': a.add_argument('display')
        a.add_argument('--roi',type=int,nargs=4,metavar=('X','Y','W','H'))
    args=p.parse_args()
    try:
        if args.cmd=='inspect': result=inspect(load_trace(args.trace))
        elif args.cmd=='compare': result=compare(load_trace(args.reference),load_trace(args.native))
        elif args.cmd=='image': result=image_metrics(args.reference,args.native,args.roi)
        else: result=triage(args.reference,args.gpu,args.display,args.roi)
        s=json.dumps(result,indent=2,allow_nan=False)
        if args.out:
            with open(args.out,'x',encoding='utf-8') as f: f.write(s+'\n')
        print(s)
    except (OSError,ValueError,ImportError) as e: print(f'ERROR: {e}',file=sys.stderr); return 2
    return 0

if __name__=='__main__': sys.exit(main())
