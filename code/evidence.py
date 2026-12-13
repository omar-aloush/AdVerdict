"""Read-only evidence API. Keep revisions separate to avoid multiplying delivery counts."""

import csv
import re
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent / "dataset"


class Evidence:
    def __init__(self, root=ROOT):
        self.root = Path(root).resolve()
        self.db = sqlite3.connect(":memory:", uri=True)
        self.db.row_factory = sqlite3.Row
        for path in sorted(self.root.glob("*.sqlite")):
            self.db.execute(
                "ATTACH ? AS ?", (path.as_uri() + "?mode=ro", path.stem + "_db")
            )
        self.db.execute("PRAGMA query_only=ON")
        self.briefs = {}
        for path in sorted((self.root / "campaign_briefs").glob("*.md")):
            body = path.read_text(encoding="utf8")
            key = re.search(r"campaign_\d+", body)[0]
            if key in self.briefs:
                raise ValueError(key)
            self.briefs[key] = body

    def rows(self, sql, *args):
        return [dict(row) for row in self.db.execute(sql, args)]

    def read(self, name):
        with (self.root / (name + ".csv")).open(encoding="utf8", newline="") as stream:
            return list(csv.DictReader(stream))

    def case(self, request):
        cutoff = request["as_of"]
        ref = re.search(r"delivery_\d+", request["question"])
        deliveries = self.rows(
            """
            SELECT s.*, d.*, a.* FROM case_scopes s
            JOIN delivery_report d USING(scope_id) JOIN ads a USING(ad_id)
            WHERE (case_id=? OR (case_id IS NULL AND delivery_id=? AND ad_source='peer'
                   AND campaign_id=?)) AND delivery_date<=? ORDER BY delivery_id
        """,
            request["case_id"],
            ref[0] if ref else "",
            request["campaign_id"],
            cutoff,
        )
        for item in deliveries:
            for table, key in (
                ("outcome_reports", "report_id"),
                ("secondary_reports", "report_id"),
                ("ab_tests", "arm_id"),
                ("video_segment_metrics", "segment_report_id"),
            ):
                item[table] = self.rows(
                    f"SELECT * FROM {table} WHERE delivery_id=? AND reported_on<=? "
                    f"ORDER BY reported_on DESC, {key}",
                    item["delivery_id"],
                    cutoff,
                )
            item["limits"] = self.rows(
                """
                SELECT * FROM ad_limits WHERE scope_id=? AND ad_id=?
                AND reported_on<=? AND effective_on<=?
                ORDER BY effective_on DESC, reported_on DESC, limit_id
            """,
                item["scope_id"],
                item["ad_id"],
                cutoff,
                cutoff,
            )
        scopes = self.rows(
            "SELECT * FROM case_scopes WHERE case_id=? ORDER BY scope_id",
            request["case_id"],
        )
        return dict(
            scopes=scopes,
            request=request,
            brief=self.briefs[request["campaign_id"]],
            deliveries=deliveries,
        )
