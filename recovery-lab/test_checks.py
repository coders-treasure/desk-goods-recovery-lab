import unittest
from unittest.mock import patch

import load_test
import scan_summary


class Checks(unittest.TestCase):
    def test_percentile_nearest_rank(self):
        self.assertEqual(load_test.percentile(range(100, 0, -1), .95), 95)
        self.assertIsNone(load_test.percentile([], .5))

    def test_load_rejects_redirects(self):
        with patch.object(load_test, "HTTPConnection") as conn:
            conn.return_value.getresponse.return_value.status = 302
            with self.assertRaises(ValueError):
                load_test.read_products()
            conn.return_value.close.assert_called_once()

    def test_scan_requires_image(self):
        with self.assertRaises(ValueError):
            scan_summary.summarize({})

    def test_scan_aggregates_only(self):
        items = [dict(Severity="HIGH", FixedVersion="2"), dict(Severity="CRITICAL"),
                 dict(Severity="LOW", FixedVersion="1")]
        result = scan_summary.summarize(dict(ArtifactType="container_image",
                                         Results=[dict(Vulnerabilities=items)]))
        self.assertEqual(result, dict(high=1, critical=1, with_fix=1))
