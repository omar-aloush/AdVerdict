"""Unseen data, identity invariance and evaluator fault injection."""

import tempfile
import unittest
from pathlib import Path
from PIL import Image, ImageDraw
from creative import review
from evidence import Evidence
from agent import plan
from comparisons import playback, caption_test
from evaluator import verify


class MultimodalChecks(unittest.TestCase):
    def test_playback_compares_windows_not_report_buckets(self):
        def served(*pairs):
            return playback(
                dict(
                    video_segment_metrics=[
                        dict(segment_start_ms=a, segment_end_ms=b) for a, b in pairs
                    ]
                )
            )

        self.assertEqual(
            served((0, 2000), (2000, 3100)), served((1000, 3100), (0, 1000))
        )
        self.assertNotEqual(served((0, 1000), (2000, 3100)), served((0, 3100)))
        self.assertNotEqual(served((0, 3100)), served((500, 3600)))

    def test_caption_edit_uses_the_original_lead(self):
        edit = caption_test("Check shoe fit before ordering. Free returns.")
        self.assertIn("Want to check shoe fit before ordering?", edit)
        self.assertNotIn("Free returns", edit)

    def test_new_assets_swapped_without_renaming(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for name, word, color in [
                ("left", "BICYCLE", "red"),
                ("right", "COFFEE", "blue"),
            ]:
                img = Image.new("RGB", (480, 190), "white")
                ImageDraw.Draw(img).text((20, 42), word, fill=color, font_size=78)
                img.save(root / (name + ".png"))
            ds = [
                dict(
                    ad_id=str(i),
                    ad_copy="Join us",
                    cta="Explore",
                    eligible=1,
                    limits=[],
                    ad_source="campaign",
                    video_segment_metrics=[],
                    media_path=name + ".png",
                )
                for i, name in enumerate(("left", "right"))
            ]
            q = {"question": "The shipped creative to use BICYCLE."}

            def choose():
                return [o["eligible"] for o in review(ds, q, root)]

            self.assertEqual(choose(), [True, False])
            ds[0]["ad_id"] = "new_random_key"
            self.assertEqual(choose(), [True, False])
            a, b = root / "left.png", root / "right.png"
            a_bytes = a.read_bytes()
            a.write_bytes(b.read_bytes())
            b.write_bytes(a_bytes)
            self.assertEqual(choose(), [False, True])
            ds.reverse()
            self.assertEqual(choose(), [True, False])

    def test_contradictory_trace(self):
        db = Evidence()
        self.addCleanup(db.db.close)
        r = next(
            r
            for r in db.read("marketing_requests")
            if "currently approved cue" in r["question"]
        )
        row, steps = plan(db, r)
        self.assertFalse(verify(db, r, row, steps)[0])
        chosen = row["allocations_json"][0]
        delivery = next(
            x
            for x in db.case(r)["deliveries"]
            if x["ad_id"] == chosen["ad_variant_id"]
            and x["scope_id"] == chosen["scope"]["scope_id"]
        )
        step = next(t for t in steps if delivery["delivery_id"] in t["deliveries"])
        step["perception"]["eligible"] = False
        step["strategy"]["brief_evidence"] = "Unsupported evidence"
        step["perception"]["timestamp_ms"] = -9000
        issues, _ = verify(db, r, row, steps)
        self.assertIn("creative clearance", issues)
        self.assertIn("unverified brief quote", issues)
        if delivery["video_segment_metrics"]:
            self.assertIn("frame outside playback", issues)
