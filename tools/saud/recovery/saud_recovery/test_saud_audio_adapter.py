# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
import os, sys, tempfile, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "audio"))
import saud_audio_adapter as ad
import audio_recovery as ar

SEEK = "[sf-fstrace] #1 t=50.6 tid=31 src=hle fn=cellFsLseek lr=0x1 caller=- gpath='/dev_bdvd/PS3_GAME/USRDIR/Data/Sound/Voice.bin' hpath='C:/x' host_exists=-1 ret=0x0(OK) fd=4 off=%d whence=0 pos=%d"
READ = "[sf-fstrace] #2 t=50.7 tid=31 src=hle fn=cellFsRead lr=0x1 caller=- gpath='/dev_bdvd/PS3_GAME/USRDIR/Data/Sound/Voice.bin' hpath='C:/x' host_exists=-1 ret=0x0(OK) fd=4 req=%d nread=%d"
SET = "[sf-atrac] fn=SetData tid=1 h=%s ch=%d ba=688 doff=100 first=2416 end=%d ls=-1 le=-1 buf=0x12016470 bufsz=323460 read=323460 total=%d rc=0x0"
GS = "[sf-atrac] fn=GetStreamDataInfo tid=1 h=%s wea_given=0x0 writable=0 readpos=1 rc=%s"
VZ = "[sf-vzero] summary h=0x11E55028 ch=1 decode_calls=%d all_zero_calls=%d failed_calls=%d samples=%d peak=0.99 rms=0.3"
H = "0x11E55028"


def log(lines):
    f = tempfile.NamedTemporaryFile("w", suffix=".log", delete=False, encoding="utf-8"); f.write("\n".join(lines) + "\n"); f.close(); return f.name


class T(unittest.TestCase):
    def ev(self, lines):
        p = log(lines); self.addCleanup(os.unlink, p)
        clips, notes = ad.parse(p); return ad.to_events(clips), notes

    def by(self, ev, stage):
        return [e for e in ev if e["stage"] == stage]

    def test_pre_fix_clip_is_a_decode_error(self):
        ev, _ = self.ev([SEEK % (1000, 1000), READ % (500, 500), SET % (H, 1, 7777, 500), GS % (H, "0x80610341")])
        d = self.by(ev, "decode")[0]
        self.assertEqual((d["status"], d["rc"]), ("error", "0X80610341"))
        self.assertEqual(self.by(ev, "open")[0]["offset"], 1000)

    def test_post_fix_clip_is_ok_only_with_a_vzero_summary(self):
        ev, _ = self.ev([SET % (H, 1, 7777, 500), GS % (H, "0x0"), VZ % (50, 0, 0, 100000)])
        d = self.by(ev, "decode")[0]
        self.assertEqual((d["status"], d["frames"]), ("ok", 100000))

    def test_rc_zero_alone_is_not_decode_ok(self):
        ev, _ = self.ev([SET % (H, 1, 7777, 500), GS % (H, "0x0")])
        self.assertEqual(self.by(ev, "decode"), [])          # unknown, not success

    def test_all_zero_calls_is_silent(self):
        ev, _ = self.ev([SET % (H, 1, 7777, 500), VZ % (10, 10, 0, 20000)])
        self.assertEqual(self.by(ev, "decode")[0]["status"], "silent")

    def test_zero_decode_calls_is_error(self):
        ev, _ = self.ev([SET % (H, 1, 7777, 500), VZ % (0, 0, 0, 0)])
        self.assertEqual(self.by(ev, "decode")[0]["status"], "error")

    def test_summary_count_mismatch_is_not_attributed(self):
        ev, notes = self.ev([SET % (H, 1, 7777, 500), SET % (H, 1, 8888, 600), VZ % (10, 0, 0, 20000)])
        self.assertEqual(self.by(ev, "decode"), [])
        self.assertTrue(notes)

    def test_bgm_6ch_ignored(self):
        ev, _ = self.ev([SET % ("0x119FA1F0", 6, 4083712, 131072)])
        self.assertEqual(ev, [])

    def test_instances_are_numbered(self):
        ev, _ = self.ev([SET % (H, 1, 7777, 500), SET % (H, 1, 7777, 500)])
        self.assertEqual([e["clip"] for e in self.by(ev, "request")], ["voice/end7777#1", "voice/end7777#2"])

    def test_no_submit_mix_output_ever(self):
        ev, _ = self.ev([SET % (H, 1, 7777, 500), VZ % (5, 0, 0, 10)])
        self.assertTrue({e["stage"] for e in ev} <= {"request", "open", "decode"})

    def test_short_read_is_open_error(self):
        ev, _ = self.ev([SEEK % (1000, 1000), READ % (500, 300), SET % (H, 1, 7777, 500)])
        self.assertEqual(self.by(ev, "open")[0]["status"], "error")

    def test_events_load_in_the_tool(self):
        ev, _ = self.ev([SET % (H, 1, 7777, 500), VZ % (5, 0, 0, 10)])
        p = log([__import__("json").dumps(e) for e in ev]); self.addCleanup(os.unlink, p)
        self.assertIn("voice/end7777#1", ar.load_trace(p))


if __name__ == "__main__":
    unittest.main()
