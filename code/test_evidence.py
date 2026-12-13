import unittest

from benchmark import baseline
from evidence import Evidence


class Regression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.store = Evidence()
        cls.requests = {x["case_id"]: x for x in cls.store.read("marketing_requests")}

    def test_booking(self):
        case = self.store.case(self.requests["case_520"])
        # 123*91/811.30 gives 13 whole orders, versus 60*119/811.30 giving 8.
        self.assertEqual(baseline(case), {("scope_596", "ad_13"): 123})
        case["deliveries"].reverse()
        self.assertEqual(baseline(case), {("scope_596", "ad_13"): 123})

    def test_roster(self):
        case = self.store.case(self.requests["case_459"])
        records = [x["limit_id"] for d in case["deliveries"] for x in d["limits"]]
        self.assertEqual(records, ["ad-limit_701", "ad-limit_700"])

    def test_unsettled(self):
        case = self.store.case(self.requests["case_520"])
        for d in case["deliveries"]:
            for row in d["secondary_reports"]:
                row["settles_on"] = "2099-01-01"
        self.assertEqual(baseline(case), {})

    def test_missing_denominator(self):
        case = self.store.case(self.requests["case_520"])
        for d in case["deliveries"]:
            for row in d["secondary_reports"]:
                row["denominator"] = 0
        self.assertEqual(baseline(case), {})
