# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
import tempfile, unittest, wave, struct, pathlib, json
from audio_recovery import *
class Tests(unittest.TestCase):
    def setUp(self):self.tmp=tempfile.TemporaryDirectory();self.d=pathlib.Path(self.tmp.name)
    def tearDown(self):self.tmp.cleanup()
    def wav(self,name,samples,channels=1,rate=48000):
        p=self.d/name
        with wave.open(str(p),'wb') as w:w.setnchannels(channels);w.setsampwidth(2);w.setframerate(rate);w.writeframes(struct.pack('<'+'h'*len(samples),*samples))
        return p
    def test_exact(self):
        a=self.wav('a.wav',[0,1000,-1000]);b=self.wav('b.wav',[0,1000,-1000]);self.assertTrue(compare_wav(a,b)['comparison']['exact_match_in_compared_window'])
    def test_silence(self):
        a=self.wav('a.wav',[0,1000,-1000]);b=self.wav('b.wav',[0,0,0]);r=compare_wav(a,b);self.assertEqual(r['comparison']['first_different_relative_frame'],1);self.assertIsNone(r['native']['channel_stats'][0]['rms_dbfs'])
    def test_offset(self):
        a=self.wav('a.wav',[1,2,3]);b=self.wav('b.wav',[8,1,2,3]);self.assertTrue(compare_wav(a,b,nat_start=1)['comparison']['exact_match_in_compared_window'])
    def test_format(self):
        a=self.wav('a.wav',[1,2]);b=self.wav('b.wav',[1,2],rate=44100);self.assertIsNone(compare_wav(a,b)['comparison'])
    def test_trace(self):
        a=self.d/'a';b=self.d/'b';events=[{'clip':'v1','stage':s,'status':'ok'} for s in STAGES];a.write_text('\n'.join(map(json.dumps,events)));b.write_text('\n'.join(map(json.dumps,events[:2])));r=compare_trace(load_trace(a),load_trace(b));self.assertEqual(r['clips'][0]['first_observed_difference'],'decode')
    def test_mixed(self):self.assertEqual(stage_status([{'status':'ok'},{'status':'error'}]),'mixed')
    def test_zero_frames(self):self.assertEqual(stage_status([{'status':'ok','frames':0}]),'zero_frames')
    def test_invalid_trace(self):
        p=self.d/'bad';p.write_text('{"clip":"a","stage":"oops","status":"ok"}');self.assertRaises(ValueError,load_trace,p)
    def test_raw(self):
        p=self.d/'raw';p.write_bytes(struct.pack('>hhhh',1,2,3,4));out=self.d/'out.wav';raw_to_wav(p,out,48000,2,'big',[1,0]);a=self.wav('a.wav',[2,1,4,3],2);self.assertTrue(compare_wav(a,out)['comparison']['exact_match_in_compared_window']);self.assertRaises(FileExistsError,raw_to_wav,p,out,48000,2,'big')
    def test_invalid_order(self):
        p=self.d/'raw';p.write_bytes(b'1234');self.assertRaises(ValueError,raw_to_wav,p,self.d/'out.wav',48000,2,'big',[0,0])
if __name__=='__main__':unittest.main()
