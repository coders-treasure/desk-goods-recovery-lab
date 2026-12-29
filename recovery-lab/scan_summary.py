"""Publish aggregate package finding counts only, never raw image metadata."""
from collections import Counter
import json
from pathlib import Path
import sys


def summarize(report):
    if not report.get("Results") or report.get("ArtifactType") != "container_image":
        raise ValueError("Expected a completed Trivy image scan")
    counts = Counter()
    for result in report["Results"]:
        for item in result.get("Vulnerabilities") or []:
            if item["Severity"] in ("CRITICAL", "HIGH"):
                counts[item["Severity"]] += 1
                if item.get("FixedVersion"):
                    counts["with_fix"] += 1
    return dict(high=counts["HIGH"], critical=counts["CRITICAL"],
                with_fix=counts["with_fix"])


if __name__ == "__main__":
    report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8-sig"))
    print(json.dumps(summarize(report), indent=2))
