import json
import unittest
from unittest.mock import patch

import controller as ctrl
import lab
import report


class ControllerTests(unittest.TestCase):
    def setUp(self):
        self.addCleanup(setattr, lab, "DEPLOY", lab.DEPLOY)
        config = dict(containers=[dict(name="web", env=[dict(name="MODE", value="broken")])])
        annotations = {"deployment.kubernetes.io/revision": "8"}
        self.d = dict(metadata=dict(name="shop-catalog", generation=8, uid="d",
                                    annotations=annotations),
                      status=dict(observedGeneration=8), spec=dict(template=dict(spec=config)))
        self.rs = dict(metadata=dict(uid="r", annotations=annotations.copy(), ownerReferences=[
            dict(controller=True, kind="Deployment", uid="d")]))
        status = dict(name="web", restartCount=2, state=dict(waiting=dict(reason="CrashLoopBackOff")),
                      lastState=dict(terminated=dict(exitCode=42)))
        self.pod = dict(metadata=dict(name="pod", ownerReferences=[
            dict(controller=True, kind="ReplicaSet", uid="r", name="rs")]),
            spec=config, status=dict(containerStatuses=[status]))

    def candidate(self):
        with patch.object(lab, "kube", side_effect=[json.dumps(dict(items=[self.pod])),
                                                    json.dumps(self.rs)]):
            return ctrl.candidate(self.d)

    def test_owned(self):
        self.assertEqual(self.candidate(), "pod")

    def test_wrong_owner(self):
        self.rs["metadata"]["ownerReferences"][0]["uid"] = "other"
        self.assertIsNone(self.candidate())

    def test_old_revision(self):
        self.rs["metadata"]["annotations"]["deployment.kubernetes.io/revision"] = "7"
        self.assertIsNone(self.candidate())

    def test_paused(self):
        self.d["spec"]["paused"] = True
        self.assertIsNone(self.candidate())

    def test_unobserved(self):
        self.d["metadata"]["generation"] += 1
        self.assertIsNone(self.candidate())

    def test_empty_products(self):
        with patch.object(lab, "kube", return_value="[]"):
            self.assertFalse(ctrl.products_available())

    def test_throttle_and_resume(self):
        with (patch.object(lab, "guard"), patch.object(lab, "record") as recorded,
              patch.object(lab, "get_deploy"), patch.object(ctrl, "candidate", return_value="pod"),
              patch.object(lab, "heal") as heal, patch.object(lab, "wait_for") as verify,
              patch.object(ctrl.time, "sleep"),
              patch.object(ctrl.time, "monotonic", side_effect=[0,1,20,21,40,41,60,80,600,601])):
            ctrl.watch(4)
            self.assertEqual(heal.call_count, 4)
            self.assertEqual(verify.call_count, 4)
            self.assertEqual(sum(c.args[0] == "repair_deferred" for c in recorded.call_args_list), 1)

    def test_verification_timeout(self):
        with (patch.object(lab, "guard"), patch.object(lab, "record") as recorded,
              patch.object(lab, "get_deploy"), patch.object(ctrl, "candidate", return_value="pod"),
              patch.object(lab, "heal"), patch.object(lab, "wait_for", side_effect=TimeoutError)):
            with self.assertRaises(TimeoutError):
                ctrl.watch(1)
            self.assertFalse(any(c.args[0] == "catalog_verified" for c in recorded.call_args_list))

    def test_report_requires_completed_run(self):
        self.assertEqual(list(report.completed([dict(event="catalog_verified")])), [])
        row = dict(event="repeat_verified", cycle=2, time="2026-12-29", detection_seconds=5,
                   recovery_seconds=2, total_seconds=7)
        self.assertIn("cycle 2", report.render(list(report.completed([row]))))
