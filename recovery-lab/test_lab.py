import json
import unittest
from unittest.mock import patch
from pathlib import Path
from tempfile import TemporaryDirectory

import lab


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        self.web = dict(name="web", restartCount=2,
                        state={"waiting": {"reason": "CrashLoopBackOff"}},
                        lastState={"terminated": {"exitCode": 42}})
        self.pod = dict(metadata={"name": "demo-web-1"},
                        status={"containerStatuses": [self.web]})
        self.deploy = dict(metadata=dict(generation=2, uid="demo"),
                           status=dict(observedGeneration=2, updatedReplicas=1, readyReplicas=1))

    def test_repeated_failure(self):
        self.assertTrue(lab.failure(self.pod))

    def test_first_restart(self):
        self.web["restartCount"] = 1
        self.assertFalse(lab.failure(self.pod))

    def test_unrelated_crash(self):
        self.web["lastState"]["terminated"]["exitCode"] = 137
        self.assertFalse(lab.failure(self.pod))

    def test_image_pull_failure(self):
        self.web["state"]["waiting"]["reason"] = "ImagePullBackOff"
        self.assertFalse(lab.failure(self.pod))

    def test_terminating(self):
        self.pod["metadata"]["deletionTimestamp"] = "now"
        self.assertFalse(lab.failure(self.pod))

    def test_stale_status(self):
        self.deploy["metadata"]["generation"] += 1
        self.assertFalse(lab.ready(self.deploy))

    def test_refuse_remote(self):
        with patch.object(lab, "kube", return_value="https://remote.example:443"):
            with self.assertRaises(RuntimeError):
                lab.guard()

    def test_patch_guard(self):
        def inspect(*args):
            operations = json.loads(Path(args[-1]).read_text())
            self.assertEqual([o["op"] for o in operations], ["test"]*3 + ["replace"])
            self.assertEqual([o["value"] for o in operations], ["demo", 2, "broken", "healthy"])
        with patch.object(lab, "kube", side_effect=inspect) as kube:
            lab.patch(self.deploy, "broken", "healthy")
            kube.assert_called_once()

    def test_drill(self):
        broken = {"metadata": {"generation": 3, "uid": "demo"}}
        with (TemporaryDirectory() as tmp, patch.object(lab, "ROOT", Path(tmp)),
              patch.object(lab, "get_deploy", side_effect=[self.deploy, broken, {
                  "metadata": {"generation": 4, "uid": "demo"},
                  "status": dict(self.deploy["status"], observedGeneration=4)}]),
              patch.object(lab, "kube", return_value=json.dumps({"items": [self.pod]})),
              patch.object(lab, "patch") as action):
            lab.drill()
            self.assertEqual(action.call_count, 2)
            action.assert_called_with(broken, "broken", "healthy")
            self.assertIn("lab_recovery_seconds", (Path(tmp) / "recovery.prom").read_text())

    def test_timeout(self):
        with self.assertRaises(TimeoutError):
            lab.wait_for(lambda: False, timeout=0)

    def test_watch_only_repairs_known_mode_once(self):
        def state(mode):
            return {"spec":{"template":{"spec":{"containers":[{"env":[{"value":mode}]}]}}}}
        broken = state("broken")
        with (patch.object(lab, "get_deploy", side_effect=[state("healthy"), broken]),
              patch.object(lab, "crash", return_value="pod-1") as crash,
              patch.object(lab, "heal") as heal, patch.object(lab, "record"),
              patch.object(lab.time, "sleep")):
            lab.watch()
            crash.assert_called_once()
            heal.assert_called_once_with(broken, "pod-1")

    def test_concurrent_change_after_patch(self):
        with (patch.object(lab, "patch"), patch.object(lab, "record"),
              patch.object(lab, "get_deploy", return_value=self.deploy)):
            with self.assertRaisesRegex(RuntimeError, "Rollout changed"):
                lab.heal(self.deploy, "pod-1")
