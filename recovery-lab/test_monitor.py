import unittest
from datetime import datetime, timedelta, timezone

import monitor
import report


class MonitorTests(unittest.TestCase):
    def test_lab_only(self):
        resources = list(monitor.resources())
        self.assertEqual(len(resources), 9)
        for item in resources:
            self.assertEqual(item["metadata"]["namespace"], "recovery-lab")
            if item["kind"] == "Service":
                self.assertEqual(item["spec"].get("type", "ClusterIP"), "ClusterIP")
            if item["kind"] == "Deployment":
                pod = item["spec"]["template"]["spec"]
                self.assertFalse(pod["automountServiceAccountToken"])

    def test_dashboard(self):
        panels = monitor.dashboard()["panels"]
        self.assertEqual(len(panels), 5)
        self.assertTrue(all(p["datasource"]["uid"] == "localprom" for p in panels))

    def test_report_requires_clear(self):
        start = datetime.now(timezone.utc)
        entries = [dict(event=event, time=(start+timedelta(seconds=i)).isoformat())
                   for i, event in enumerate(["failure_injected", "alert_received", "crash_detected",
                                              "watch_recovered", "alert_cleared"])]
        entries[3]["recovery_seconds"] = 1
        self.assertFalse(list(report.completed(entries[:-1])))
        rows = list(report.completed(entries))
        self.assertEqual(rows[0]["total_seconds"], 3)
        self.assertIn("alert fired and cleared", report.render(rows))
