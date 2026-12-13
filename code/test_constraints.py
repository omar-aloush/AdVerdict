"""Paraphrase, obligation and abstention regressions. Ground truth comes from the variant text."""

import copy
import re
import shutil
import tempfile
import unittest
from pathlib import Path

import constraints as K
from agent import plan
from comparisons import wants_test
from evaluator import verify
from evidence import Evidence

CAP = re.compile(r"The shared cap published and effective on (\d{4}-\d{2}-\d{2}) (was|is) \$(\d+)\.")


class ConstraintExtraction(unittest.TestCase):
    def test_dates_months_and_currency(self):
        self.assertEqual(K.dates("effective October 5, 2026", "2026-10-06"), ["2026-10-05"])
        self.assertEqual(K.dates("by January 31", "2026-12-20"), ["2027-01-31"])
        self.assertEqual(K.amounts("capped at 105 dollars, or USD 110, or $1,250.50"), [105, 110, K.F("1250.50")])

    def test_shared_ceiling_status(self):
        q = "The joint cap for ad_1 and ad_2, signed 2026-08-18, was $128. From 2026-08-24 the combined limit is $105. From 2026-09-01 the combined limit is $90."
        found = {o["amount_usd"]: o["status"] for o in K.shared_ceilings(q, "2026-08-25", {"ad_1", "ad_2"})}
        self.assertEqual(found, {128: "superseded", 105: "current", 90: "future"})

    def test_rate_caps_are_not_spend_ceilings(self):
        q = "Which creative earns the next $155 when the client caps the dealer no-show rate at 18%?"
        self.assertEqual(K.shared_ceilings(q, "2026-01-01", {"ad_1"}), [])

    def test_unreadable_ceiling_is_unresolved(self):
        q = "The shared cap covers ad_1 and ad_2 together. Total spend on both variants is capped at one hundred and five."
        kinds = [o["kind"] for o in K.shared_ceilings(q, "2026-01-01", {"ad_1", "ad_2"})]
        self.assertEqual(kinds, ["unresolved"])

    def test_floor_and_single_purchase_paraphrases(self):
        for text, n in (("Require at least 9 confirmed outcomes.", 9), ("Fund only with a minimum of nine confirmed outcomes.", 9),
                        ("An option needs 12 or more confirmed outcomes.", 12)):
            self.assertEqual(K.outcome_floor(text)["minimum"], n, text)
        self.assertTrue(K.single_purchase("Target can book a single additional $125 block."))
        self.assertIsNone(K.single_purchase("Count one eligible paid parlour purchase per campaign code."))

    def test_worst_case_from_text(self):
        q = ("It covers a fixed 100-checkout cohort: 97 have been adjudicated and three are unresolved. Each unresolved checkout can add at most one misroute. "
             "The audit handoff records 0 misroutes among the 97 adjudicated checkouts.")
        o = K.worst_case(q, "2")
        self.assertEqual((o["best_pct"], o["worst_pct"], o["tolerance"]), (0, 3, 2))

    def test_test_pricing_paraphrase(self):
        self.assertEqual(K.test_pricing("Each arm needs $30 of media, and setup costs $12 once.")["estimated_cost_usd"], 72)
        self.assertEqual(K.test_pricing("Media is $23 per arm with no setup charge.")["estimated_cost_usd"], 46)

    def test_experiment_intent(self):
        self.assertTrue(wants_test("Then write a testable sentence that tells developers when to run the starter tests."))
        self.assertTrue(wants_test("Recommend a single opening edit for a future test, give its timestamp."))
        self.assertTrue(wants_test("Draft a controlled test of the sentence about verification."))
        self.assertIsNone(wants_test("The account team credits a single creative edit for the improvement in claims. What can we claim?"))
        self.assertIsNone(wants_test("Credit the merchant’s first completed checkout on the assigned Payment Link in test mode."))
        self.assertIsNone(wants_test("Explain what the completed test established for this cohort."))


class PlanRegressions(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = Evidence()
        cls.rows = {x["case_id"]: x for x in cls.db.read("marketing_requests")}

    def spend(self, row, ads=None):
        return sum(a["allocation_usd"] for a in row["allocations_json"] if ads is None or a["ad_variant_id"] in ads)

    def test_combined_money_and_risk_and_strict_limits(self):
        original = next(r for r in self.rows.values() if CAP.search(r["question"]))
        for clause, bound in [("Stay under $61 across both ads.", 60.99),
                              ("The combined limit is $60, with failure rate capped at 12%.", 60)]:
            r = dict(original, question=CAP.sub("", original["question"]) + " " + clause)
            row, trace = plan(self.db, r)
            self.assertAlmostEqual(self.spend(row), bound)
            self.assertFalse(verify(self.db, r, row, trace)[0])
            row["allocations_json"][-1]["allocation_usd"] += 1
            row["unallocated_budget_usd"] -= 1
            self.assertIn("shared ceiling", verify(self.db, r, row, trace)[0])

    def test_visual_hypotheses_and_injected_unrelated_edit(self):
        pool = self.db.read("sample_marketing_requests") + list(self.rows.values())
        for cue, expected in [("single-cup framing", "two identical cups"), ("larger product crop", "crop")]:
            r = next(x for x in pool if cue in x["question"])
            row, trace = plan(self.db, r)
            test = next(x for x in row["comparisons_json"] if x["status"] == "proposed")
            self.assertIn(expected, test["varied"][0])
            self.assertFalse(verify(self.db, r, row, trace)[0])
            test["varied"] = ["Change the opening eligibility check"]
            self.assertTrue(any("hypothesis" in msg for msg in verify(self.db, r, row, trace)[0]))

    def test_paraphrased_shared_caps_hold(self):
        cases = [c for c, r in self.rows.items() if CAP.search(r["question"])]
        self.assertEqual(len(cases), 18)
        for cid in cases:
            r = self.rows[cid]
            base, _ = plan(self.db, r)
            clauses = CAP.findall(r["question"])
            cap = max((d, int(a)) for d, _, a in clauses if d <= r["as_of"])[1]
            q = CAP.sub(lambda m: f"Signed {m[1]}: spend across the two variants may not exceed USD {m[3]}.", r["question"])
            row, trace = plan(self.db, dict(r, question=q))
            with self.subTest(case=cid):
                self.assertLessEqual(self.spend(row), cap)
                self.assertEqual(row["allocations_json"], base["allocations_json"])
                self.assertFalse(verify(self.db, dict(r, question=q), row, trace)[0])

    def test_newer_higher_cap_governs(self):
        r = self.rows["case_207"]
        (d1, t1, a1), (d2, t2, a2) = CAP.findall(r["question"])
        q = r["question"].replace(f"{d1} {t1} ${a1}", f"{d1} {t1} ${a2}").replace(f"{d2} {t2} ${a2}", f"{d2} {t2} ${a1}")
        row, trace = plan(self.db, dict(r, question=q))
        self.assertGreater(self.spend(row), int(a2))
        self.assertLessEqual(self.spend(row), int(a1))

    def test_fixed_purchase_options_paraphrase(self):
        r = self.rows["case_442"]
        q = r["question"].replace("three fixed booking options", "three fixed purchase options")
        row, trace = plan(self.db, dict(r, question=q))
        self.assertEqual(sorted(a["allocation_usd"] for a in row["allocations_json"]), [42, 58])
        q2 = q.replace("12% uninstall cap in every funded market", "16% uninstall cap in every funded market")
        row2, _ = plan(self.db, dict(r, question=q2))
        self.assertEqual(sorted(a["allocation_usd"] for a in row2["allocations_json"]), [60, 60])

    def test_unreadable_menu_withholds_its_ads(self):
        r = self.rows["case_442"]
        q = r["question"].replace("for 8 qualifying orders from 20 installs with 1 expected uninstall", "for roughly eight orders")
        row, trace = plan(self.db, dict(r, question=q))
        self.assertEqual(row["allocations_json"], [])
        self.assertIn("Review required", row["rationale"])

    def test_evaluator_rejects_silent_cap_breach(self):
        r = self.rows["case_207"]
        row, trace = plan(self.db, r)
        broken = copy.deepcopy(row)
        broken["allocations_json"][-1]["allocation_usd"] += 15
        broken["unallocated_budget_usd"] -= 15
        q = CAP.sub(lambda m: f"The joint ceiling, signed with effect from {m[1]}, {m[2]} ${m[3]}.", r["question"])
        self.assertIn("shared ceiling", verify(self.db, dict(r, question=q), broken, trace)[0])

    def test_evaluator_catches_narrative_corruption(self):
        r = self.rows["case_50"]
        row, trace = plan(self.db, r)
        self.assertFalse(verify(self.db, r, row, trace)[0])
        for mutate, reason in [
            (lambda o: o.update(rationale=o["rationale"] + " The edited opening caused a 40% lift."), "unsupported causal claim"),
            (lambda o: o["comparisons_json"][-1].update(held_fixed=["creative"]), "missing controls"),
            (lambda o: o["comparisons_json"][-1].update(estimated_cost_usd=10, fits_budget=True), "test summary disagrees with slot terms"),
            (lambda o: o["creative_recommendations_json"].append(dict(ad_variant_id="ad_01", element="opening", proposed_change="Add a celebrity.", reference="intuition")), "ungrounded creative recommendation"),
            (lambda o: o["allocations_json"][0].update(allocation_usd=o["allocations_json"][0]["allocation_usd"] - 5) or o.update(unallocated_budget_usd=o["unallocated_budget_usd"] + 5), "unjustified underallocation"),
        ]:
            broken = copy.deepcopy(row)
            mutate(broken)
            self.assertIn(reason, verify(self.db, r, broken, trace)[0])


class VisualAbstention(unittest.TestCase):
    def test_tie_and_wrong_product_hold_without_evaluator_error(self):
        src = Evidence().root
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "dataset"
            shutil.copytree(src, root)
            dark = root / "media/apple/android-trade-in-1059952120380116.jpg"
            silver = root / "media/apple/iphone-trade-in-1446205074020714.jpg"
            shutil.copy(root / "media/nike/air-monarch-work-3422506447952881.jpg", dark)
            shutil.copy(root / "media/nike/air-monarch-on-and-off-field-1362780035846833.jpg", silver)
            import vision

            for fn in (vision.frame, vision.pixels, vision.ocr, vision.digest):
                fn.cache_clear()
            db = Evidence(root)
            r = next(x for x in db.read("marketing_requests") if x["case_id"] == "case_93")
            row, trace = plan(db, r)
            self.assertEqual(row["allocations_json"], [])
            self.assertFalse(verify(db, r, row, trace)[0])
            for fn in (vision.frame, vision.pixels, vision.ocr, vision.digest):
                fn.cache_clear()


if __name__ == "__main__":
    unittest.main()
