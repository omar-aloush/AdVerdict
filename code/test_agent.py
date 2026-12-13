"""Acceptance, metamorphic and evaluator fault injection tests."""

import json
import unittest

from agent import plan
from evaluator import verify
from evidence import Evidence


class AgentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = Evidence()
        cls.rows = {x["case_id"]: x for x in cls.db.read("marketing_requests")}

    def result(self, index):
        return plan(self.db, self.rows[f"case_{index}"])[0]

    def test_worked_plans(self):
        expected = {x["case_id"]: x for x in self.db.read("sample_output")}

        def normalized(xs):
            return sorted(
                (x["scope"]["scope_id"], x["ad_variant_id"], x["allocation_usd"])
                for x in xs
            )

        for r in self.db.read("sample_marketing_requests"):
            with self.subTest(case=r["case_id"]):
                a = expected[r["case_id"]]
                out, _ = plan(self.db, r)
                self.assertEqual(
                    normalized(out["allocations_json"]),
                    normalized(json.loads(a["allocations_json"])),
                )
                self.assertEqual(
                    out["unallocated_budget_usd"], float(a["unallocated_budget_usd"])
                )

                for example in json.loads(a["decision_metrics_json"]):
                    metric = next(
                        m
                        for m in out["decision_metrics_json"]
                        if m["scope"] == example["scope"]
                        and m["ad_variant_id"] == example["ad_variant_id"]
                    )
                    for name in ("primary", "secondary"):
                        for key in ("status", "value", "meets_limit"):
                            if key in example[name]:
                                self.assertEqual(metric[name][key], example[name][key])

    def test_joint_constraint(self):
        self.assertEqual(
            [x["allocation_usd"] for x in self.result(293)["allocations_json"]],
            [60, 60],
        )
        self.assertEqual(
            [x["allocation_usd"] for x in self.result(442)["allocations_json"]],
            [42, 58],
        )

    def test_creative_clearance(self):
        self.assertTrue(self.result(638)["allocations_json"])
        self.assertFalse(self.result(639)["allocations_json"])
        self.assertIn("Sambhajinagar", self.result(639)["rationale"])

    def test_partial_audit(self):
        self.assertEqual(
            self.result(642)["allocations_json"][0]["ad_variant_id"], "ad_191"
        )
        self.assertEqual(
            self.result(643)["allocations_json"][0]["ad_variant_id"], "ad_107"
        )

    def test_no_loss_booking(self):
        self.assertEqual(self.result(470)["unallocated_budget_usd"], 135)

    def test_roster_and_delivery_latency(self):
        for i, expected in [
            (459, "defer"),
            (433, "Accelerated"),
            (426, "defer"),
            (138, "London"),
            (50, "New York"),
            (88, "defer"),
        ]:
            self.assertEqual(
                self.result(i)["comparisons_json"][-1]["recommendation"], expected
            )

    def test_fault_injection(self):
        r = self.rows["case_85"]
        for mutate, reason in [
            (lambda o: o.update(unallocated_budget_usd=999), "budget"),
            (
                lambda o: o["decision_metrics_json"][0]["primary"].update(value=-7),
                "cost per outcome",
            ),
            (
                lambda o: o["evidence_refs_json"].append(
                    dict(source_id="invented", detail="x")
                ),
                "reference coverage",
            ),
            (lambda o: o["comparisons_json"].clear(), "missing comparison"),
            (
                lambda o: o["comparisons_json"][0].update(
                    finding=o["comparisons_json"][0]["finding"].replace(
                        " outcomes", " unsupported"
                    )
                ),
                "comparison misstates results",
            ),
            (
                lambda o: o["allocations_json"][0].update(allocation_usd=999),
                "scope cap",
            ),
        ]:
            out, trace = plan(self.db, r)
            self.assertFalse(verify(self.db, r, out, trace)[0])
            mutate(out)
            self.assertIn(reason, verify(self.db, r, out, trace)[0])

    def test_ignored_future_approval(self):
        r = self.rows["case_62"]
        snapshot = self.db.case(r)
        self.assertTrue(
            all(
                x["effective_on"] <= r["as_of"]
                for d in snapshot["deliveries"]
                for x in d["limits"]
            )
        )
        self.assertEqual(self.result(62)["allocations_json"][0]["allocation_usd"], 62)

    def test_block_and_disjoint_cohorts(self):
        self.assertEqual(self.result(520)["unallocated_budget_usd"], 7)
        m = self.result(107)["decision_metrics_json"]
        self.assertEqual(
            next(x for x in m if x["ad_variant_id"] == "ad_156")["qualifying_outcomes"],
            168,
        )
