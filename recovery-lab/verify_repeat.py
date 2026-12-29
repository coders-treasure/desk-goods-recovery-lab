"""Two serial fault injections against the isolated local catalog."""
import json
import subprocess
import sys
import time

import controller
import lab


def run():
    lab.guard()
    lab.DEPLOY = "deployment/shop-catalog"
    if not lab.ready(lab.get_deploy()) or not controller.products_available():
        raise SystemExit("Catalog must be ready and serve products before this test.")
    log = lab.ROOT / "incidents.jsonl"
    log.touch(exist_ok=True)
    with log.open(encoding="utf8") as stream:
        stream.seek(0, 2)
        worker = subprocess.Popen([sys.executable, str(lab.ROOT / "controller.py"),
                                   "--stop-after", "2"])
        def event(name):
            for line in stream:
                row = json.loads(line)
                if row["workload"] == controller.TARGET and row["event"] == name:
                    return row
            if worker.poll() is not None:
                raise RuntimeError("Controller stopped before " + name)

        try:
            lab.wait_for(lambda: event("controller_started"), 45)
            for cycle in (1, 2):
                start, broken = lab.inject()
                detected = lab.wait_for(lambda: event("crash_detected"), 210)
                result = lab.wait_for(lambda: event("catalog_verified"), 180)
                current = lab.get_deploy()
                if (result["repair"] != cycle or result["pod"] != detected["pod"]
                        or current["metadata"]["uid"] != broken["metadata"]["uid"]
                        or current["metadata"]["generation"] != broken["metadata"]["generation"] + 1
                        or not lab.ready(current) or not controller.products_available()):
                    raise RuntimeError("Recovery verification failed")
                recovery = result["recovery_seconds"]
                detection = result["detected_clock"] - start
                lab.record("repeat_verified", cycle=cycle, recovery_seconds=recovery,
                           total_seconds=round(detection + recovery, 2),
                           detection_seconds=round(detection, 2))
            if worker.wait(timeout=20):
                raise RuntimeError("Controller exited with an error")
        finally:
            if worker.poll() is None:
                worker.terminate()
                worker.wait(timeout=15)


if __name__ == "__main__":
    run()
