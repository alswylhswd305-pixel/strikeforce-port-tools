#!/usr/bin/env python3
# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""Analyse a 1810frametime session. Input: ft1810_<TS>_frames.csv (+ optional ft1810_<TS>_stderr.log, read-only).
Output (printed + <csv>.report.txt): true fps (count of real presents), per-second fps CSV, avg/min/1% low/0.1% low,
frame-time percentiles, per-section stats (flush-batches-per-frame buckets, draws buckets), worst frames with what the
thread was doing (rf/fence/vs/fp/vtx/other + draws/verts) and the stderr events between neighbouring slow-frame markers.
Facts only: every number is counted/measured from the CSV; causes are reported as 'correlation' with the coefficient."""
import csv, sys, os, re, statistics, collections
def pct(v, p):
    v = sorted(v); k = (len(v) - 1) * p / 100.0; f = int(k); c = min(f + 1, len(v) - 1)
    return v[f] + (v[c] - v[f]) * (k - f)
def corr(a, b):
    try: return statistics.correlation(a, b)
    except Exception: return float('nan')
def main(path):
    rows = []
    for l in open(path, encoding='utf-8', errors='replace'):
        if l.startswith('#') or l.startswith('n,'): continue
        p = l.strip().split(',')
        if len(p) < 26: continue
        r = [float(x) for x in p]
        if len(r) == 26: r.append(0.0)
        rows.append(r)
    cols = 'n,wall_ms,t_ms,dt_ms,batches,flush,draws,vp_verts,rf_ms,fence_ms,present_ms,vs_ms,vs_miss,fp_ms,fp_miss,tex_ms,vtx_ms,pre_ms,srv_ms,pso_ms,rec_ms,pso_calls,pso_miss,ntex,nverts,other_ms,draw_ms'.split(',')
    R = [dict(zip(cols, r)) for r in rows]
    out = []
    P = lambda *a: out.append(' '.join(str(x) for x in a))
    n = len(R); T = R[-1]['t_ms'] / 1000.0
    dts = [r['dt_ms'] for r in R]
    P('frames (real presents) = %d over %.1f s -> average %.2f fps (frames/time, no rounding)' % (n, T, n / T))
    P('frame time ms: avg %.2f  p50 %.2f  p95 %.2f  p99 %.2f  p99.9 %.2f  max %.1f' % (sum(dts)/n, pct(dts,50), pct(dts,95), pct(dts,99), pct(dts,99.9), max(dts)))
    worst1 = sorted(dts, reverse=True)[:max(1, n // 100)]; worst01 = sorted(dts, reverse=True)[:max(1, n // 1000)]
    P('1%% low fps (avg of worst 1%% frames) = %.2f ; 0.1%% low = %.2f ; min instantaneous = %.2f fps (%.1f ms)' % (1000/(sum(worst1)/len(worst1)), 1000/(sum(worst01)/len(worst01)), 1000/max(dts), max(dts)))
    P('frames >33.4 ms: %d (%.1f%%) ; >50 ms: %d ; >100 ms: %d ; >200 ms: %d' % (sum(d>33.4 for d in dts), 100.0*sum(d>33.4 for d in dts)/n, sum(d>50 for d in dts), sum(d>100 for d in dts), sum(d>200 for d in dts)))
    # per second
    sec = collections.defaultdict(list)
    for r in R: sec[int(r['t_ms'] // 1000)].append(r)
    with open(path + '.persecond.csv', 'w', newline='') as f:
        w = csv.writer(f); w.writerow(['sec','frames','fps','min_fps_instant','max_dt_ms','avg_draws','avg_vp_verts','avg_flush','avg_fence_ms','avg_other_ms','vs_miss','fp_miss','pso_miss'])
        for k in sorted(sec):
            L = sec[k]; m = len(L)
            w.writerow([k, m, m, '%.1f' % (1000/max(x['dt_ms'] for x in L)), '%.1f' % max(x['dt_ms'] for x in L), '%.0f' % (sum(x['draws'] for x in L)/m), '%.0f' % (sum(x['vp_verts'] for x in L)/m),
                        '%.2f' % (sum(x['flush'] for x in L)/m), '%.2f' % (sum(x['fence_ms'] for x in L)/m), '%.2f' % (sum(x['other_ms'] for x in L)/m), int(sum(x['vs_miss'] for x in L)), int(sum(x['fp_miss'] for x in L)), int(sum(x['pso_miss'] for x in L))])
    secfps = [len(v) for v in sec.values()]
    P('per-second fps (frames counted per whole second): min %d  p5 %.0f  median %.0f  max %d  (%s)' % (min(secfps), pct(secfps,5), pct(secfps,50), max(secfps), os.path.basename(path) + '.persecond.csv'))
    # sections by flush batches per frame
    P('\n-- sections by VB-flush batches in the frame --')
    for name, f in (('0 flush (menu/FMV/village)', lambda r: r['flush']==0), ('1 flush', lambda r: r['flush']==1), ('2 flushes', lambda r: r['flush']==2), ('3+ flushes', lambda r: r['flush']>=3)):
        L = [r for r in R if f(r)]
        if not L: continue
        d = [r['dt_ms'] for r in L]; m = len(L)
        P('%-26s frames=%6d avg dt %.1f ms (%.1f fps) p99 %.1f max %.0f | draws %.0f verts %.0f | rf %.1f fence %.1f vs %.2f fp %.2f vtx %.1f draw %.1f other %.1f ms' % (name, m, sum(d)/m, 1000*m/sum(d), pct(d,99), max(d),
            sum(r['draws'] for r in L)/m, sum(r['nverts'] for r in L)/m, sum(r['rf_ms'] for r in L)/m, sum(r['fence_ms'] for r in L)/m, sum(r['vs_ms'] for r in L)/m, sum(r['fp_ms'] for r in L)/m, sum(r['vtx_ms'] for r in L)/m, sum(r['draw_ms'] for r in L)/m, sum(r['other_ms'] for r in L)/m))
    # correlation of dt with each candidate load
    P('\n-- correlation of frame time (dt_ms) with load, over all frames --')
    for c in ('draws','vp_verts','nverts','flush','batches','rf_ms','fence_ms','vs_ms','fp_ms','pso_miss','vtx_ms','tex_ms','srv_ms','pso_ms','present_ms','other_ms','draw_ms'):
        P('  %-10s r = %+.2f' % (c, corr(dts, [r[c] for r in R])))
    # where do the ms of slow frames go vs normal frames
    slow = [r for r in R if r['dt_ms'] > 66.7]
    if slow:
        P('\n-- frames slower than 66.7 ms (<15 fps): %d --' % len(slow))
        for c in ('dt_ms','rf_ms','fence_ms','present_ms','vs_ms','fp_ms','vtx_ms','tex_ms','srv_ms','pso_ms','other_ms','draw_ms','draws','vp_verts','flush','vs_miss','fp_miss','pso_miss'):
            P('  %-10s avg slow %.1f  vs all-frames avg %.1f' % (c, sum(r[c] for r in slow)/len(slow), sum(r[c] for r in R)/n))
    # worst frames + stderr events between markers
    ev_between = {}
    sp = path.replace('_frames.csv', '_stderr.log')
    if os.path.exists(sp):
        TAG = re.compile(r'^\[([^\]]{1,40})\]'); last = None; buf = collections.Counter(); notes = []
        for l in open(sp, encoding='utf-8', errors='replace'):
            if l.startswith('[sf-ft] ') and ' SLOW frame n=' in l:
                m = re.search(r'n=(\d+)', l); ev_between[int(m.group(1))] = (dict(buf), notes[-5:]); buf = collections.Counter(); notes = []
            else:
                m = TAG.match(l)
                if m and m.group(1) in ('sf-movie','fs','SF-FLUSH','VPBB','DG-RTOFF','sf-1806','sf-lwc','sf-mix1801','sf-lfq','evt','SYS','sf-ft'):
                    buf[m.group(1)] += 1
                    if m.group(1) in ('sf-movie','fs','SF-FLUSH','VPBB','sf-ft') and len(l) < 400: notes.append(l.strip()[:120])
    P('\n-- 40 worst frames (n, t_s, wall, dt, where the time went, load, events since previous slow-marker) --')
    for r in sorted(R, key=lambda x: -x['dt_ms'])[:40]:
        h = int(r['wall_ms'] // 3600000); mi = int(r['wall_ms'] // 60000 % 60); se = (r['wall_ms'] / 1000.0) % 60
        e = ev_between.get(int(r['n']))
        P('n=%d t=%.2fs %02d:%02d:%06.3f dt=%.1f ms rf=%.1f fence=%.1f vs=%.1f(%d) fp=%.1f(%d) pso_miss=%d vtx=%.1f draw=%.1f other=%.1f | draws=%d verts=%d flush=%d | events: %s' % (r['n'], r['t_ms']/1000, h, mi, se, r['dt_ms'], r['rf_ms'], r['fence_ms'], r['vs_ms'], r['vs_miss'], r['fp_ms'], r['fp_miss'], r['pso_miss'], r['vtx_ms'], r['draw_ms'], r['other_ms'], r['draws'], r['vp_verts'], r['flush'], (e if e else '-')))
    txt = '\n'.join(out); open(path + '.report.txt', 'w', encoding='utf-8').write(txt); print(txt)
if __name__ == '__main__': main(sys.argv[1])
