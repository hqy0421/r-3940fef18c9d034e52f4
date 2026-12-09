import time
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from evidence.contract import Conflict
from evidence.store import LaboratoryStore
from release.channels import channel_head, preview_config, promote, rollback
from release.collection import claim_sample, settle_sample, withdraw_sample
from release.review import archive_evidence, register, review_experiment
from tests.helpers import observation


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        scratch = Path(__file__).resolve().parent.parent / ".local"
        scratch.mkdir(exist_ok=True)
        self.folder = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.folder.cleanup)
        self.store = LaboratoryStore(Path(self.folder.name) / "lab.sqlite")
        self.plan = register(self.store, {"minimum": 2, "attempt_limit": 8, "scene": "manifest"})

    def record(self, **values):
        ticket = claim_sample(self.store, self.plan["id"])["ticket"]
        payload = observation(ticket, **values)
        envelope = {"state": "complete", "payload": payload}
        result = settle_sample(self.store, ticket["id"], envelope)
        self.assertFalse(result["repeated"])
        self.assertTrue(settle_sample(self.store, ticket["id"], envelope)["repeated"])
        return ticket

    def test_promotion_rechecks_and_updates_preview(self):
        first = self.record()
        self.record()
        self.record()
        self.record()
        view = review_experiment(self.store, self.plan["id"])
        self.assertEqual(view["assessment"]["outcome"], "eligible")
        head = promote(self.store, self.plan["id"], "trial", 0)
        self.assertEqual(head["build"], "indexed")
        with self.store.session() as session:
            preview = preview_config(session, "trial")
            stable = preview_config(session, "stable")
            self.assertEqual(preview["build"], "indexed")
            self.assertEqual(preview["recipe"]["scene"], "manifest")
            self.assertEqual(stable["build"], "classic")
            receipt = session.deliveries("trial")[0]["details"]
            self.assertIn(first["id"], receipt["scenes"]["manifest"]["sample_ids"]["reference"])
        with self.assertRaises(Conflict):
            rollback(self.store, "trial", 0)
        restored = rollback(self.store, "trial", head["revision"])
        self.assertEqual(restored["build"], "classic")

    def test_withdrawal_changes_decision_and_reopens_collection(self):
        withdrawn = self.record()
        for _ in range(3):
            self.record()
        withdraw_sample(self.store, withdrawn["id"], "The lab moved")
        view = review_experiment(self.store, self.plan["id"])
        self.assertEqual(view["assessment"]["outcome"], "insufficient")
        self.assertEqual(view["next"]["arm"], withdrawn["arm"])
        with self.assertRaises(Conflict):
            promote(self.store, self.plan["id"], "trial", 0)

    def test_mismatched_conditions_not_pooled(self):
        self.record(width=1280)
        self.record(width=920)
        self.record(width=1280)
        self.record(width=920)
        report = review_experiment(self.store, self.plan["id"])["assessment"]
        self.assertEqual(report["outcome"], "insufficient")
        self.assertTrue(report["scenes"]["manifest"]["samples"]["alternatives"])

    def test_regression_blocks_actual_channel(self):
        for _ in range(4):
            claim = claim_sample(self.store, self.plan["id"])["ticket"]
            elapsed = 50 if claim["arm"] == "reference" else 350
            settle_sample(self.store, claim["id"], {
                "state": "complete",
                "payload": observation(claim, elapsed=elapsed),
            })
        report = review_experiment(self.store, self.plan["id"])["assessment"]
        self.assertEqual(report["outcome"], "regression")
        self.assertIn("elapsed", report["exceeded"])
        with self.assertRaises(Conflict):
            promote(self.store, self.plan["id"], "trial", 0)
        with self.store.session() as session:
            self.assertEqual(channel_head(session, "trial")["build"], "classic")

    def test_parallel_claim_and_expiry(self):
        now = time.time()
        with ThreadPoolExecutor(max_workers=4) as pool:
            replies = list(pool.map(lambda _: claim_sample(self.store, self.plan["id"], now), range(4)))
        tickets = [reply["ticket"] for reply in replies if reply["ticket"]]
        self.assertEqual(len(tickets), 1)
        first = tickets[0]
        with self.assertRaises(Conflict):
            settle_sample(self.store, first["id"], {
                "state": "complete", "payload": observation(first),
            }, first["expires"])
        replacement = claim_sample(self.store, self.plan["id"], first["expires"] + 1)["ticket"]
        self.assertNotEqual(first["id"], replacement["id"])
        archived = archive_evidence(self.store, self.plan["id"])
        self.assertEqual(archived["tickets"][0]["status"], "timeout")
        self.assertIn("expired", [event["action"] for event in archived["events"]])

    def test_distinct_experiments_do_not_mix(self):
        self.record()
        other = register(self.store, {"minimum": 1, "scene": "manifest"})
        report = review_experiment(self.store, other["id"])
        self.assertFalse(report["observations"])
        self.assertEqual(report["assessment"]["missing"], {"reference": 1, "candidate": 1})


class MultiSceneReleaseTests(unittest.TestCase):
    def setUp(self):
        scratch = Path(__file__).resolve().parent.parent / ".local"
        scratch.mkdir(exist_ok=True)
        self.folder = tempfile.TemporaryDirectory(dir=scratch)
        self.addCleanup(self.folder.cleanup)
        self.store = LaboratoryStore(Path(self.folder.name) / "lab.sqlite")
        self.plan = register(self.store, {"minimum": 1})

    def collect(self, **values):
        claim = claim_sample(self.store, self.plan["id"])
        ticket = claim["ticket"]
        self.assertIsNotNone(ticket)
        settle_sample(self.store, ticket["id"], {
            "state": "complete",
            "payload": observation(ticket, **values),
        })
        return ticket

    def collect_scene(self, scene, **values):
        while True:
            ticket = self.collect(**values)
            if ticket["scene"] == scene:
                return ticket

    def test_claim_returns_the_missing_scene_and_arm(self):
        self.assertEqual(self.plan["scenes"], ["dispatch", "exceptions"])
        claimed = []
        for _ in range(4):
            ticket = self.collect()
            claimed.append((ticket["scene"], ticket["arm"]))
        self.assertEqual(claimed, [
            ("dispatch", "reference"),
            ("dispatch", "candidate"),
            ("exceptions", "reference"),
            ("exceptions", "candidate"),
        ])
        schedule = claim_sample(self.store, self.plan["id"])
        self.assertEqual(schedule["schedule"]["state"], "covered")
        self.assertIsNone(schedule["ticket"])

    def test_missing_scene_blocks_cutover_and_guides_claims(self):
        self.collect_scene("dispatch")
        self.collect_scene("dispatch")
        view = review_experiment(self.store, self.plan["id"])
        self.assertEqual(view["assessment"]["scenes"]["dispatch"]["outcome"], "eligible")
        self.assertEqual(view["assessment"]["scenes"]["exceptions"]["outcome"], "insufficient")
        self.assertEqual(view["assessment"]["outcome"], "insufficient")
        self.assertEqual(view["next"]["scene"], "exceptions")
        with self.assertRaises(Conflict):
            promote(self.store, self.plan["id"], "trial", 0)
        # The covered scene no longer occupies claim slots.
        ticket = claim_sample(self.store, self.plan["id"])["ticket"]
        self.assertEqual(ticket["scene"], "exceptions")

    def test_regression_in_one_scene_blocks_cutover(self):
        self.collect(elapsed=50)
        self.collect(elapsed=50)
        self.collect(elapsed=50)
        self.collect(elapsed=900)
        report = review_experiment(self.store, self.plan["id"])["assessment"]
        self.assertEqual(report["scenes"]["dispatch"]["outcome"], "eligible")
        self.assertEqual(report["scenes"]["exceptions"]["outcome"], "regression")
        self.assertEqual(report["outcome"], "regression")
        self.assertIn("elapsed", report["exceeded"])
        with self.assertRaises(Conflict):
            promote(self.store, self.plan["id"], "trial", 0)

    def test_other_plans_cannot_fill_a_missing_scene(self):
        self.collect_scene("dispatch")
        self.collect_scene("dispatch")
        # Same build pair and same data batch, but a different release plan.
        twin = register(self.store, {"minimum": 1})
        # Same plan shape but another consignment batch.
        other_batch = register(self.store, {"minimum": 1, "seed": 392})
        for plan in (twin, other_batch):
            for _ in range(4):
                ticket = claim_sample(self.store, plan["id"])["ticket"]
                settle_sample(self.store, ticket["id"], {
                    "state": "complete",
                    "payload": observation(ticket),
                })
            report = review_experiment(self.store, plan["id"])["assessment"]
            self.assertEqual(report["outcome"], "eligible")
        view = review_experiment(self.store, self.plan["id"])
        self.assertEqual(view["assessment"]["outcome"], "insufficient")
        self.assertEqual(view["assessment"]["missing"], {"reference": 1, "candidate": 1})
        with self.assertRaises(Conflict):
            promote(self.store, self.plan["id"], "trial", 0)

    def test_cutover_after_both_scenes_pass(self):
        for _ in range(4):
            self.collect()
        view = review_experiment(self.store, self.plan["id"])
        self.assertEqual(view["assessment"]["outcome"], "eligible")
        head = promote(self.store, self.plan["id"], "trial", 0)
        self.assertEqual(head["build"], "indexed")
        with self.store.session() as session:
            receipt = session.deliveries("trial")[0]["details"]
            self.assertEqual(set(receipt["scenes"]), {"dispatch", "exceptions"})
            for scene_receipt in receipt["scenes"].values():
                self.assertEqual(len(scene_receipt["sample_ids"]["reference"]), 1)
                self.assertEqual(len(scene_receipt["sample_ids"]["candidate"]), 1)
