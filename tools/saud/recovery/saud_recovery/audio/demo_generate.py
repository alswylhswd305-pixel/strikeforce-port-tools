# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
import json, pathlib, math, struct, wave
from audio_recovery import STAGES
p=pathlib.Path(__file__).parent/'demo';p.mkdir(exist_ok=True)
for name in ('reference','native'):
    events=[{'clip':'synthetic_voice_01#1','stage':s,'status':('silent' if name=='native' and s=='mix' else 'ok')} for s in STAGES if not(name=='native' and s=='output')]
    (p/(name+'.jsonl')).write_text('\n'.join(map(json.dumps,events))+'\n',encoding='utf-8')
    with wave.open(str(p/(name+'.wav')),'wb') as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(48000)
        w.writeframes(b''.join(struct.pack('<h',int(6000*math.sin(i*2*math.pi*440/48000)) if name=='reference' else 0) for i in range(4800)))
