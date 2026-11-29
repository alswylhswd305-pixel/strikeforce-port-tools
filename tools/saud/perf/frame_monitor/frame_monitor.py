#!/usr/bin/env python3
# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
"""Strikeforce live frame monitor (stdlib only, read-only on logs, never touches the game).
Tails play_logs\\*_frames.csv (+ matching *_stderr.log) written by the 1810frametimec build.
Real FPS = number of real per-frame rows (one row per complete Present) in the last 1000 ms. No flips, no rounding.
Usage: frame_monitor.py [--frames FILE] [--stderr FILE] [--replay] [--speed 20] [--nogui] [--csv OUT]
No args = auto: newest play_logs\\*_frames.csv, live."""
import os, re, sys, csv, time, glob, math, argparse, collections, datetime

HERE = os.path.dirname(os.path.abspath(__file__))
LOGDIR = os.path.join(HERE, 'logs')
PLAY = os.path.normpath(os.path.join(HERE, '..', '..', '..', 'play_logs'))
SPIKE_MS = 50.0                      # same as FRAMELOG_SLOW_MS in the build
LABEL = {  # code -> (Arabic label, colour)
    'stage_entry': ('stage entry: first-time shader compile', '#b44cff'),
    'compile':     ('new shader compile (sync)', '#ff4d4d'),
    'buffer_full': ('draw buffer full + crowd', '#ffd23f'),
    'crowd':       ('crowd draws', '#ff9f1c'),
    'cache_open':  ('cache file open', '#ff7a3d'),
    'game_wait':   ('game wait (not render)', '#4dd0e1'),
    'fence':       ('GPU fence wait', '#7e8cff'),
    'movie':       ('movie', '#8bc34a'),
    'unknown':     ('unknown', '#ffffff'),
    'ok':          ('ok', '#3d6b4f')}
def ad(x): return str(x)
RE_ANCHOR = re.compile(r'^\[sf-ft\] (\d\d):(\d\d):(\d\d)\.(\d\d\d)')

def ev_kind(l):
    if l.startswith('[sf-atrac] fn=DecodeFrame'): return 'audio'
    if l.startswith('[fs] open') and '/cache/' in l: return 'cache'
    if l.startswith('[SF-FLUSH]'): return 'flushfull'
    if l.startswith('[sf-movie]'): return 'movie'
    return None

def batch_events(lines):
    """History lines carry no clock: interpolate between '[sf-ft] HH:MM:SS.mmm' anchors. -> [(ms_of_day, kind)]"""
    anc = []
    for i, l in enumerate(lines):
        m = RE_ANCHOR.match(l)
        if m: anc.append((i, ((int(m[1]) * 60 + int(m[2])) * 60 + int(m[3])) * 1000 + int(m[4])))
    out = []; j = 0
    for i, l in enumerate(lines):
        k = ev_kind(l)
        if not k or not anc: continue
        while j + 1 < len(anc) and anc[j + 1][0] <= i: j += 1
        a = anc[j]
        if j + 1 < len(anc) and i > a[0]:
            b = anc[j + 1]; t = a[1] + (b[1] - a[1]) * (i - a[0]) / max(1, b[0] - a[0])
        else: t = a[1]
        out.append((t, k))
    return out

class Spike:
    def __init__(s, f): s.f = f; s.code = 'unknown'; s.conf = ''; s.note = ''; s.ev = {}
class Engine:
    def __init__(s, csv_path=None):
        s.cols = None; s.frames = collections.deque(maxlen=20000)   # (t_ms, wall, dt, draws, flush, code)
        s.events = collections.deque(maxlen=60000); s.pending = []; s.spikes = []; s.lost = collections.Counter()
        s.n = 0; s.t0 = None; s.last = None; s.csvf = None; s.w = None
        if csv_path:
            os.makedirs(os.path.dirname(csv_path), exist_ok=True)
            s.csvf = open(csv_path, 'w', newline='', encoding='utf-8-sig'); s.w = csv.writer(s.csvf)
            s.w.writerow('wall,t_s,frame_n,dt_ms,inst_fps,draws,vp_verts,flush_batches,compile_ms,vs_miss,fp_miss,fence_ms,other_ms,rf_ms,audio_decodes,cache_opens,reason_code,reason_ar,confidence,note'.split(','))
    def add_events(s, evs):
        for t, k in evs: s.events.append((t, k))
    def feed_row(s, line):
        p = line.rstrip('\r\n').split(',')
        if line.startswith('#') or not p[0].isdigit():
            if p[0] == 'n': s.cols = {c: i for i, c in enumerate(p)}
            return
        if not s.cols or len(p) < len(s.cols): return
        g = lambda c: float(p[s.cols[c]])
        f = dict(n=int(p[0]), wall=g('wall_ms'), t=g('t_ms'), dt=g('dt_ms'), draws=int(g('draws')), verts=int(g('vp_verts')),
                 flush=int(g('flush')), vs=g('vs_ms'), fp=g('fp_ms'), vsm=int(g('vs_miss')), fpm=int(g('fp_miss')),
                 fence=g('fence_ms'), other=g('other_ms'), rf=g('rf_ms'))
        s.n += 1; s.last = f
        code = 'ok'
        if f['dt'] >= SPIKE_MS:
            sp = Spike(f); s.classify(sp, {}); code = sp.code; s.pending.append(sp)
        s.frames.append((f['t'], f['wall'], f['dt'], f['draws'], f['flush'], code))
    def classify(s, sp, ev):
        f = sp.f; dt = f['dt']; comp = f['vs'] + f['fp']; sp.ev = ev; sp.conf = 'from frame columns'
        if comp >= 0.4 * dt and comp >= 20:
            sp.code = 'stage_entry' if dt >= 2000 else 'compile'
            sp.note = 'vs %.0f ms (%d) + ps %.0f ms (%d)' % (f['vs'], f['vsm'], f['fp'], f['fpm'])
        elif f['draws'] < 400 and f['other'] >= 0.6 * dt:
            if ev.get('cache'): sp.code = 'cache_open'; sp.conf = 'same-moment correlation'; sp.note = 'cache opens %d' % ev['cache']
            else: sp.code = 'game_wait'; sp.note = 'outside render %.0f ms' % f['other']
        elif f['fence'] >= 0.5 * dt: sp.code = 'fence'; sp.note = 'fence %.0f ms' % f['fence']
        elif f['flush'] >= 1 or f['draws'] >= 1500:
            sp.code = 'buffer_full' if f['flush'] >= 1 else 'crowd'
            sp.note = 'draws %d verts %d flush %d; load fit ~%.0f ms (estimate)' % (f['draws'], f['verts'], f['flush'], 18.2 * f['draws'] / 1000 + 6.4 * f['verts'] / 1e6)
        elif ev.get('movie'): sp.code = 'movie'; sp.conf = 'same-moment correlation'
        else: sp.code = 'unknown'; sp.conf = ''; sp.note = 'rf %.0f other %.0f fence %.0f ms' % (f['rf'], f['other'], f['fence'])
    def window_events(s, f):
        lo = f['wall'] - f['dt'] - 500; hi = f['wall'] + 500; c = collections.Counter()
        for t, k in s.events:
            if lo <= t <= hi: c[k] += 1
        return c
    def tick(s, clock):
        keep = []
        for sp in s.pending:
            if clock < sp.f['wall'] + 1200: keep.append(sp); continue
            s.finalize(sp)
        s.pending = keep
    def finalize(s, sp):
        ev = s.window_events(sp.f); s.classify(sp, ev); f = sp.f; s.spikes.append(sp)
        s.lost[sp.code] += max(0.0, f['dt'] - 16.7)
        if s.w:
            wl = datetime.timedelta(milliseconds=f['wall'])
            s.w.writerow([str(wl)[:-3] if wl.microseconds else str(wl) + '.000', '%.3f' % (f['t'] / 1000), f['n'], '%.1f' % f['dt'], '%.1f' % (1000 / f['dt']),
                          f['draws'], f['verts'], f['flush'], '%.1f' % (f['vs'] + f['fp']), f['vsm'], f['fpm'], '%.1f' % f['fence'], '%.1f' % f['other'], '%.1f' % f['rf'],
                          ev.get('audio', 0), ev.get('cache', 0), sp.code, LABEL[sp.code][0], sp.conf, sp.note])
            s.csvf.flush()
    def flush_all(s): s.tick(1e18)
    def fps_now(s):
        if not s.frames: return 0
        T = s.frames[-1][0]; c = 0
        for fr in reversed(s.frames):
            if fr[0] > T - 1000: c += 1
            else: break
        return c

class Tail:
    def __init__(s, path): s.path = path; s.pos = 0; s.buf = b''
    def read(s):
        try:
            if os.path.getsize(s.path) < s.pos: s.pos = 0; s.buf = b''
            with open(s.path, 'rb') as fh:
                fh.seek(s.pos); d = fh.read(); s.pos += len(d)
        except OSError: return []
        s.buf += d; parts = s.buf.split(b'\n'); s.buf = parts.pop()
        return [x.decode('utf-8', 'replace') for x in parts]

def newest_frames():
    fs = glob.glob(os.path.join(PLAY, '*_frames.csv'))
    return max(fs, key=os.path.getmtime) if fs else None
def err_path(fp): return fp[:-len('_frames.csv')] + '_stderr.log' if fp.endswith('_frames.csv') else None
def tod_ms():
    n = datetime.datetime.now(); return ((n.hour * 60 + n.minute) * 60 + n.second) * 1000 + n.microsecond / 1000

class Source:
    """live: tail files; replay: feed history in virtual time (speed x)."""
    def __init__(s, frames, stderr, replay, speed, csv_out):
        s.frames_path = frames; s.eng = Engine(csv_out or os.path.join(LOGDIR, 'spikes_' + os.path.basename(frames or 'none') + '.csv'))
        s.ft = Tail(frames) if frames else None; s.et = Tail(stderr) if stderr and os.path.exists(stderr) else None
        s.replay = replay; s.speed = speed; s.rows = []; s.evs = []; s.ri = 0; s.ei = 0; s.v = None; s.last_wall = None; s.hist = True
        if replay:
            s.rows = s.ft.read() if s.ft else []; lines = s.et.read() if s.et else []
            s.evs = sorted(batch_events(lines))
        s.live_start = time.time()
    def poll(s, dt_s):
        e = s.eng
        if s.replay:
            if s.v is None:
                for l in s.rows:
                    if l[:1].isdigit(): s.v = float(l.split(',')[1]); break
                    e.feed_row(l)
                if s.v is None: return
            s.v += dt_s * 1000 * s.speed; s.fast(s.v)
        else:
            rows = s.ft.read() if s.ft else []
            lines = s.et.read() if s.et else []
            if s.hist:   # first read of an existing file = history
                e.add_events(sorted(batch_events(lines)))
            else: e.add_events([(tod_ms(), k) for k in map(ev_kind, lines) if k])
            for l in rows: e.feed_row(l)
            if s.hist and e.last: e.tick(e.last['wall'] + 5000)
            s.hist = False; e.tick(tod_ms() if e.last and abs(tod_ms() - e.last['wall']) < 60000 else (e.last['wall'] + 5000 if e.last else 0))
    def fast(s, v):
        e = s.eng
        while s.ei < len(s.evs) and s.evs[s.ei][0] <= v + 600: e.events.append(s.evs[s.ei]); s.ei += 1
        while s.ri < len(s.rows):
            l = s.rows[s.ri]
            if l[:1].isdigit() and float(l.split(',')[1]) > v: break
            e.feed_row(l); s.ri += 1
        e.tick(v)
    def done(s): return s.replay and s.ri >= len(s.rows)

def ys(dt, h):
    v = dt / 50 * 0.6 if dt <= 50 else min(1.0, 0.6 + 0.4 * math.log10(dt / 50) / math.log10(250))
    return h * (1 - v)

def paint(src, cv, lst, fps_l, rs_l, info, fam, WIN=30000.0):
    e = src.eng; cv.delete('all'); lst.delete('all')
    W = max(300, cv.winfo_width()); H = max(150, cv.winfo_height()); PL = 8; PW = W - 2 * PL
    ch = int(H * 0.62); sh = H - ch - 8
    if e.frames:
        Te = e.frames[-1][0]; Ts = Te - WIN
        fps = e.fps_now(); fps_l.config(text=ad(fps), fg='#7CFC9A' if fps >= 55 else '#ffd23f' if fps >= 30 else '#ff6b6b')
        cols = {}
        for t, wall, dt, dr, fl, code in reversed(e.frames):
            if t < Ts: break
            x = int((t - Ts) / WIN * PW)
            c = cols.setdefault(x, [0, 'ok', 0, 0, 0]); c[2] += dr; c[3] += 1; c[4] = max(c[4], fl)
            if dt > c[0]: c[0] = dt; c[1] = code
        for ms, nm in ((16.7, '60'), (33.3, '30'), (100, '10'), (1000, '1')):
            y = ys(ms, ch); cv.create_line(PL, y, W - PL, y, fill='#2a2f36', dash=(2, 4)); cv.create_text(W - PL - 2, y - 7, text=nm + ' fps', fill='#667', font=(fam, 8), anchor='e')
        mx = max(1, max(c[2] / c[3] for c in cols.values()))
        for x, (dt, code, dsum, cnt, fl) in cols.items():
            cv.create_line(PL + x, ch, PL + x, ys(dt, ch), fill=LABEL[code][1] if code != 'ok' else '#3d8f5a', width=2)
            dy = ch + 8 + sh * (1 - (dsum / cnt) / mx); cv.create_line(PL + x, ch + 8 + sh, PL + x, dy, fill='#ffd23f' if fl else '#4a5563', width=2)
        cv.create_text(PL + 4, ch + 10, text='draws/frame (max ' + ad(int(mx)) + ')   yellow = buffer full', fill='#99a', font=(fam, 8), anchor='w')
        # event strip: audio/cache per column
        ev = collections.Counter()
        lo = e.frames[-1][1] - WIN
        for t, k in reversed(e.events):
            if t < lo: break
            if k in ('audio', 'cache'): ev[(int((t - lo) / WIN * PW) // 6, k)] += 1
        for (xb, k), n in ev.items():
            cv.create_line(PL + xb * 6, H - 2, PL + xb * 6, H - 2 - min(sh * 0.45, 3 + n * 2), fill='#4da6ff' if k == 'audio' else '#ff7a3d', width=4)
        cv.create_text(PL + 4, H - 14, text='blue = audio decode   orange = cache open', fill='#668', font=(fam, 8), anchor='w')
        # header reason
        sp = e.spikes[-1] if e.spikes else None
        recent = [x for x in e.spikes if x.f['t'] > Te - 3000]
        if recent: sp = max(recent, key=lambda x: x.f['dt']); rs_l.config(text=LABEL[sp.code][0] + ' (' + ad(int(sp.f['dt'])) + ' ms)', fg=LABEL[sp.code][1])
        else: rs_l.config(text='no drop in the last 3 s', fg='#7CFC9A')
        l = e.frames[-1]; secs = Te / 1000
        w10 = [fr for fr in e.frames if fr[0] > Te - 10000]; worst = max(fr[2] for fr in w10)
        tag = 'replay' if src.replay else 'live'
        info.config(text='%s | %s | last frame %s ms | draws %s | worst in 10 s: %s ms (%s fps) | frames %s' % (
            tag, os.path.basename(src.frames_path or ''), ad('%.1f' % l[2]), ad(l[3]), ad(int(worst)), ad('%.1f' % (1000 / worst)), ad(e.n)))
        y = 6; lst.create_text(930, y, text='recent drops (≥ 50 ms)', fill='#9ab', font=(fam, 9, 'bold'), anchor='ne'); y += 18
        for x in e.spikes[-7:][::-1]:
            f = x.f; tm = str(datetime.timedelta(milliseconds=f['wall']))[:8]
            lst.create_text(930, y, text='%s  %s ms  %s  draws %s  [%s]' % (ad(tm), ad(int(f['dt'])), LABEL[x.code][0], ad(f['draws']), x.conf or 'unconfirmed'), fill=LABEL[x.code][1], font=(fam, 10), anchor='ne'); y += 18
        tot = sum(e.lost.values()) or 1
        lst.create_text(10, 6, anchor='nw', fill='#9ab', font=(fam, 9, 'bold'), text='lost time by cause (s, estimate = each frame over 16.7 ms):')
        y = 24
        for code, v in e.lost.most_common(6):
            lst.create_rectangle(10, y, 10 + 160 * v / tot, y + 12, fill=LABEL[code][1], width=0)
            lst.create_text(176, y - 2, anchor='nw', fill='#ccd', font=(fam, 9), text=ad('%.1f' % (v / 1000)) + ' s  ' + LABEL[code][0]); y += 20
    else:
        info.config(text='waiting for frames file... (start PLAY_Strikeforce_1810frametimec.bat)')


class _Lbl:   # stand-in for tk.Label when rendering a PNG without a display
    def __init__(s): s.o = {}
    def config(s, **k): s.o.update(k)
class _Cv:    # minimal Canvas stand-in (PIL), used only by --png
    def __init__(s, w, h): s.w = w; s.h = h; s.items = []
    def winfo_width(s): return s.w
    def winfo_height(s): return s.h
    def delete(s, _): s.items = []
    def create_line(s, x0, y0, x1, y1, fill='white', width=1, dash=None): s.items.append(('l', x0, y0, x1, y1, fill, width))
    def create_rectangle(s, x0, y0, x1, y1, fill='white', width=1): s.items.append(('r', x0, y0, x1, y1, fill))
    def create_text(s, x, y, text='', fill='white', font=None, anchor='center'): s.items.append(('t', x, y, text, fill, font, anchor))
def render_png(src, out, at_s, fam):
    from PIL import Image, ImageDraw, ImageFont
    src.poll(0); src.v = (src.v or 0) + at_s * 1000; src.fast(src.v)
    cv = _Cv(900, 300); lst = _Cv(900, 170); fl = _Lbl(); rl = _Lbl(); inf = _Lbl()
    paint(src, cv, lst, fl, rl, inf, fam)
    FP = '/usr/share/fonts/truetype/sand-box/google/Noto Sans Arabic/NotoSansArabic-VariableFont_wdth,wght.ttf'
    img = Image.new('RGB', (940, 600), '#14161a'); d = ImageDraw.Draw(img)
    def font(sz, bold=False):
        f = ImageFont.truetype(FP, sz, layout_engine=ImageFont.Layout.RAQM)
        try: f.set_variation_by_axes([100, 700 if bold else 400])
        except Exception: pass
        return f
    d.text((930, 10), fl.o.get('text', ''), font=font(48, True), fill=fl.o.get('fg', 'white'), anchor='ra')
    d.text((670, 30), 'real fps', font=font(18, True), fill='#9aa', anchor='ra')
    d.text((10, 14), rl.o.get('text', ''), font=font(18, True), fill=rl.o.get('fg', 'white'), anchor='la')
    d.text((930, 78), inf.o.get('text', ''), font=font(11), fill='#9ab', anchor='ra')
    for ox, oy, c in ((10, 100, cv), (10, 410, lst)):
        d.rectangle((ox, oy, ox + c.w, oy + c.h), fill='#0d0f12' if c is cv else '#14161a')
        for it in c.items:
            if it[0] == 'l': d.line((ox + it[1], oy + it[2], ox + it[3], oy + it[4]), fill=it[5], width=int(it[6]))
            elif it[0] == 'r': d.rectangle((ox + it[1], oy + it[2], ox + it[3], oy + it[4]), fill=it[5])
            else:
                sz = (it[5] or ('x', 10))[1]; a = {'e': 'r', 'w': 'l', 'ne': 'r', 'nw': 'l'}.get(it[6], 'm')
                v = 't' if it[6] in ('ne', 'nw') else 'm'
                d.text((ox + it[1], oy + it[2]), it[3], font=font(int(sz * 1.3)), fill=it[4], anchor=a + v)
    img.save(out)

def run_gui(src, args):
    import tkinter as tk
    from tkinter import font as tkfont
    root = tk.Tk(); root.title('Frame monitor - Strikeforce'); root.configure(bg='#14161a')
    root.geometry('940x600+20+20'); root.attributes('-topmost', True)
    fam = 'Segoe UI' if os.name == 'nt' else 'Noto Sans Arabic'
    big = (fam, 40, 'bold'); mid = (fam, 14, 'bold'); sm = (fam, 10)
    top = tk.Frame(root, bg='#14161a'); top.pack(fill='x', padx=10, pady=(8, 0))
    fps_l = tk.Label(top, text='0', font=big, fg='#7CFC9A', bg='#14161a'); fps_l.pack(side='right')
    tk.Label(top, text='real fps', font=mid, fg='#9aa', bg='#14161a').pack(side='right', padx=8)
    rs_l = tk.Label(top, text='', font=mid, fg='white', bg='#14161a'); rs_l.pack(side='left')
    info = tk.Label(root, text='', font=sm, fg='#9ab', bg='#14161a', anchor='e'); info.pack(fill='x', padx=10)
    cv = tk.Canvas(root, bg='#0d0f12', highlightthickness=0, height=300); cv.pack(fill='both', expand=True, padx=10, pady=4)
    lst = tk.Canvas(root, bg='#14161a', highlightthickness=0, height=170); lst.pack(fill='x', padx=10, pady=(0, 8))
    state = {'compact': False, 'last': time.time()}
    def toggle(_=None):
        state['compact'] = not state['compact']
        if state['compact']: lst.pack_forget(); root.geometry('620x330')
        else: lst.pack(fill='x', padx=10, pady=(0, 8)); root.geometry('940x600')
    root.bind('<m>', toggle); root.bind('<Escape>', lambda e: root.destroy())
    def draw():
        now = time.time(); src.poll(now - state['last'], ); state['last'] = now
        paint(src, cv, lst, fps_l, rs_l, info, fam)
        if src.done() and not state.get('flushed'): src.eng.flush_all(); state['flushed'] = True
        root.after(250 if not args.nogui else 10, draw)
    # auto-switch to a newer frames file in live auto mode
    def watch():
        if args.auto and not src.replay:
            nf = newest_frames()
            if nf and nf != src.frames_path:
                src.__init__(nf, err_path(nf), False, 1, None)
        root.after(2000, watch)
    root.after(100, draw); root.after(2000, watch); root.mainloop()

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('--frames'); ap.add_argument('--stderr'); ap.add_argument('--replay', action='store_true')
    ap.add_argument('--speed', type=float, default=20); ap.add_argument('--nogui', action='store_true'); ap.add_argument('--csv'); ap.add_argument('--png'); ap.add_argument('--at', type=float, default=85)
    args = ap.parse_args(); args.auto = not args.frames
    fp = args.frames or newest_frames()
    if args.png:
        src = Source(fp, args.stderr or err_path(fp), True, 1, args.csv); render_png(src, args.png, args.at, 'x'); return
    if args.nogui:   # fast headless replay: spike CSV + summary
        src = Source(fp, args.stderr or err_path(fp), True, 1, args.csv); src.poll(0)
        src.v = 1e18; src.fast(1e18); e = src.eng; e.flush_all()
        print('frames', e.n, 'spikes', len(e.spikes), 'lost_s', {k: round(v / 1000, 2) for k, v in e.lost.most_common()}); return
    src = Source(fp, err_path(fp) if fp and not args.stderr else args.stderr, args.replay, args.speed, args.csv)
    run_gui(src, args)
if __name__ == '__main__': main()
