# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
import unittest,tempfile,json
from pathlib import Path
from PIL import Image
from rsx_recovery import inspect,compare,image_metrics,triage,load_trace,STATE

def ev(event,**kw): return dict(frame='village-1',event=event,**kw)
def draw(**kw):
    d=dict(pass_='shadow'); d={'pass':'shadow','draw':'one',**{k:True for k in STATE},'role':'depth_required','shader_semantic':'shadow','color_mask':'none','depth_func':'less'};d.update(kw);return ev('draw',**d)
def complete(*es):return [*es,ev('present'),ev('end')]
class Tests(unittest.TestCase):
    def codes(self,es):return {e['code'] for e in inspect(es)['findings']}
    def test_clean(self): self.assertEqual(self.codes(complete(draw())),set())
    def test_depth_clear(self): self.assertIn('PRESENT_AFTER_DEPTH_CLEAR_SUSPECT',self.codes(complete(ev('clear',depth_only=True))))
    def test_flush(self): self.assertIn('PRESENT_AFTER_MIDFRAME_FLUSH_SUSPECT',self.codes(complete(ev('flush',mid_frame=True))))
    def test_depth_zero(self): self.assertIn('ZERO_DEPTH_SENTINEL_SUSPECT',self.codes(complete(draw(depth_offset=0,has_depth=False))))
    def test_depth_zero_valid(self): self.assertEqual(self.codes(complete(draw(depth_offset=0,has_depth=True))),set())
    def test_drop(self): self.assertIn('DRAW_DROP',self.codes(complete(ev('drop',reason='upload_empty'))))
    def test_match(self): self.assertEqual(compare(complete(draw()),complete(draw()))['frames'][0]['status'],'match_observed_fields')
    def test_diff(self): self.assertEqual(compare(complete(draw()),complete(draw(depth_write=False)))['frames'][0]['state_differences'][0]['field'],'depth_write')
    def test_missing(self): self.assertEqual(compare(complete(draw()),complete())['frames'][0]['missing_draws'],[('shadow','one')])
    def test_duplicate(self): self.assertEqual(compare(complete(draw(),draw()),complete(draw()))['frames'][0]['status'],'unknown')
    def test_incomplete(self): self.assertEqual(compare([draw()],complete(draw()))['frames'][0]['status'],'unknown')
    def test_bad_input(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'t';p.write_text('{"frame":"1","event":"draw","has_depth":"false"}')
            with self.assertRaises(ValueError):load_trace(p)
    def test_images(self):
        with tempfile.TemporaryDirectory() as d:
            a,b,c=[Path(d)/f'{x}.png' for x in 'abc'];Image.new('RGB',(8,8),(120,90,60)).save(a);Image.new('RGB',(8,8),(120,90,60)).save(b);Image.new('RGB',(8,8)).save(c)
            self.assertTrue(image_metrics(a,b)['identical_rgb']);self.assertEqual(image_metrics(a,c)['changed_pixel_fraction'],1);self.assertTrue(triage(a,b,c)['hint'].startswith('investigate_present'))
    def test_roi(self):
        with tempfile.TemporaryDirectory() as d:
            a,b=[Path(d)/f'{x}.png' for x in 'ab'];im=Image.new('RGB',(4,4),'white');im.save(a);im.putpixel((0,0),(0,0,0));im.save(b);self.assertTrue(image_metrics(a,b,[1,1,3,3])['identical_rgb']);self.assertRaises(ValueError,image_metrics,a,b,[0,0,5,5])
if __name__=='__main__': unittest.main()
