# Copyright (c) 2026 Saud Hamad Alsuwailih
# SPDX-License-Identifier: AGPL-3.0-or-later OR LicenseRef-Saud-Commercial
import os, sys, unittest
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, "rsx"))
import saud_rsx_adapter as ad
import rsx_recovery as rr


def draw(chunk, pso="p1", rt=(), ds="d1"):
    return dict(chunk=chunk, pso=pso, rt=list(rt), ds=ds, verts=3, inst=1, slots=[None] * 8, vp=None, sc=None)


PSO = {"p1": dict(zen="1", zw="ALL", blend="false", cull="NONE", wmask="D3D12_COLOR_WRITE_ENABLE_ALL", zf="LESS_EQUAL"),
       "p2": dict(zen="0", zw="ZERO", blend="true", cull="BACK", wmask="D3D12_COLOR_WRITE_ENABLE_ALL", zf="ALWAYS")}


class T(unittest.TestCase):
    def events(self, draws, others, passes=None):
        an = dict(res={}, pso=PSO, draws=draws)
        return ad.build("f1", an, passes or {d["chunk"]: "shadow" for d in draws}, others)

    def test_state_is_read_from_the_bound_pipeline(self):
        ev = self.events([draw(5), draw(6, pso="p2", rt=["r1"])], [(10, "present", {}), (11, "end", {})])
        d0, d1 = ev[0], ev[1]
        self.assertEqual((d0["has_depth"], d0["has_color"], d0["depth_write"], d0["depth_func"], d0["cull"], d0["color_mask"]), (True, False, True, "lequal", False, "none"))
        self.assertEqual((d1["has_color"], d1["depth_test"], d1["blend"], d1["cull"], d1["color_mask"]), (True, False, True, True, "all"))

    def test_unknown_fields_are_absent_not_guessed(self):
        e = self.events([draw(5)], [])[0]
        for k in ("draw", "role", "shader_semantic", "depth_offset"):
            self.assertNotIn(k, e)

    def test_midframe_flush(self):
        ev = self.events([draw(5), draw(9)], [(7, "flush", {}), (12, "flush", {}), (13, "present", {}), (14, "end", {})])
        flushes = [e for e in ev if e["event"] == "flush"]
        self.assertEqual([f["mid_frame"] for f in flushes], [True, False])

    def test_events_are_chunk_ordered(self):
        ev = self.events([draw(5)], [(1, "clear", dict(depth_only=True)), (9, "present", {}), (10, "end", {})])
        self.assertEqual([e["event"] for e in ev], ["clear", "draw", "present", "end"])

    def test_clean_frame_has_no_findings_in_the_tool(self):
        ev = self.events([draw(5)], [(1, "clear", dict(depth_only=True)), (2, "clear", dict(depth_only=False)), (9, "present", {}), (10, "end", {})])
        self.assertEqual(rr.inspect(ev)["findings"], [])

    def test_a_present_straight_after_a_depth_clear_is_flagged(self):
        ev = self.events([], [(1, "clear", dict(depth_only=True)), (2, "present", {}), (3, "end", {})])
        self.assertIn("PRESENT_AFTER_DEPTH_CLEAR_SUSPECT", {f["code"] for f in rr.inspect(ev)["findings"]})

    def test_draw_after_present_is_flagged(self):
        ev = self.events([draw(5)], [(1, "present", {}), (2, "end", {})])
        self.assertIn("DRAW_AFTER_PRESENT", {f["code"] for f in rr.inspect(ev)["findings"]})

    def test_compare_without_draw_ids_is_unknown(self):
        ev = self.events([draw(5)], [(9, "present", {}), (10, "end", {})])
        r = rr.compare(ev, ev)
        self.assertEqual(r["frames"][0]["status"], "unknown")


if __name__ == "__main__":
    unittest.main()
