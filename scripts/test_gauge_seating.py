"""Unittest checks for rigid gauge-plate seating and repeat verification."""

import tempfile
import unittest

from shimfolio.gauge_seating import (
    convex_hull,
    hull_covers_polygon,
    plan_seating,
    point_in_convex,
    validate_plan_input,
    validate_selection,
    verify_repeat,
)
from shimfolio.values import InputError
from shimfolio.web import create_app


def foot(identity, x, y, lit, missed=0):
    return {"id": identity, "position": [x, y], "lit": lit, "missed": missed}


def window(identity, x, y, limit):
    return {"id": identity, "position": [x, y], "height_limit": limit}


SQUARE_FEET = [
    foot("f0", 0.0, 0.0, 10),
    foot("f1", 10.0, 0.0, 10),
    foot("f2", 10.0, 10.0, 10),
    foot("f3", 0.0, 10.0, 10),
    foot("f4", 10.0, 5.0, 10),
    foot("f5", 0.0, 5.0, 10),
]
# The midpoint feet let three-foot triangles (f1,f2,f4 and f3,f5 plus a
# corner) cover this small central polygon, so three-foot poses are possible.
SQUARE_WORK = [[4.9, 4.9], [5.1, 4.9], [5.1, 5.1], [4.9, 5.1]]


class ConvexGeometryTests(unittest.TestCase):
    def test_hull_and_containment(self):
        hull = convex_hull([(0, 0), (4, 0), (4, 4), (0, 4), (2, 2)])
        self.assertEqual(len(hull), 4)
        self.assertTrue(point_in_convex((2, 2), hull))
        self.assertTrue(point_in_convex((4, 2), hull))  # boundary included
        self.assertFalse(point_in_convex((5, 2), hull))

    def test_collinear_hull_is_segment(self):
        hull = convex_hull([(0, 0), (1, 1), (2, 2)])
        self.assertEqual(hull, [(0.0, 0.0), (2.0, 2.0)])
        self.assertTrue(point_in_convex((1, 1), hull))
        self.assertFalse(point_in_convex((1, 2), hull))

    def test_segment_cannot_cover_area(self):
        hull = convex_hull([(0.0, 0.0), (10.0, 0.0)])
        self.assertFalse(hull_covers_polygon(hull, SQUARE_WORK))

    def test_reject_degenerate_work_area(self):
        payload = {"feet": SQUARE_FEET, "work_area": [[0, 0], [1, 1], [2, 2]],
                   "windows": [window("w", 5, 5, 20)]}
        with self.assertRaises(InputError):
            validate_plan_input(payload)


class SeatingPlanTests(unittest.TestCase):
    def base_payload(self, **overrides):
        payload = {
            "reading_error": 0.2,
            "feet": SQUARE_FEET,
            "work_area": SQUARE_WORK,
            "windows": [window("low-a", 5.0, 5.0, 10.5), window("low-b", 1.0, 1.0, 20.0)],
        }
        payload.update(overrides)
        return payload

    def test_exact_readings_give_standing_plans(self):
        report = plan_seating(self.base_payload())
        self.assertEqual(report["status"], "standing")
        self.assertGreaterEqual(report["arrangement_count"], 1)
        arrangement = report["arrangements"][0]
        self.assertIsNone(arrangement["shim_foot"])
        self.assertGreaterEqual(len(arrangement["contact_feet"]), 3)
        self.assertTrue(all(row["guaranteed_usable"] for row in arrangement["windows"]
                            if row["window"] == "low-a"))

    def test_missed_marks_widen_band_and_create_contact_choices(self):
        feet = [dict(item) for item in SQUARE_FEET]
        feet[0] = foot("f0", 0.0, 0.0, 10, missed=2)  # true height 9.8 .. 12.2
        report = plan_seating(self.base_payload(feet=feet))
        self.assertEqual(report["status"], "standing")
        # The widened band admits at least as many distinct maximal standing poses.
        exact = plan_seating(self.base_payload())
        self.assertGreaterEqual(report["arrangement_count"], exact["arrangement_count"])
        self.assertTrue(all(len(item["contact_feet"]) >= 3 for item in report["arrangements"]))
        # The widened accepted band of f0 is carried through the report.
        f0 = next(item for item in report["feet"] if item["id"] == "f0")
        self.assertEqual(f0["accepted_band"], [9.8, 12.2])
        # And window guarantees can turn uncertain because tilted planes are now possible.
        tight = plan_seating(self.base_payload(feet=feet, windows=[window("corner", 0.0, 0.0, 10.4)]))
        self.assertFalse(tight["window_summary"][0]["guaranteed_usable"])

    def test_shim_raises_band_and_appears_as_variant(self):
        from shimfolio.gauge_seating import adjusted_bands, validate_plan_input

        payload = self.base_payload(shim={"thickness": 1.0, "allowed_feet": ["f0"]})
        report = plan_seating(payload)
        shimmed = [item for item in report["arrangements"] if item["shim_foot"] == "f0"]
        plain = [item for item in report["arrangements"] if item["shim_foot"] is None]
        self.assertTrue(shimmed and plain)
        validated = validate_plan_input(payload)
        bands = adjusted_bands(validated["feet"], "f0", 1.0)
        index = next(i for i, foot in enumerate(validated["feet"]) if foot["id"] == "f0")
        self.assertEqual([round(v, 6) for v in bands[index]],
                         [round(validated["feet"][index]["band"][0] + 1.0, 6),
                          round(validated["feet"][index]["band"][1] + 1.0, 6)])

    def test_window_can_be_indeterminate(self):
        # f0 band reaches 12; tilted explaining planes lift the corner above a
        # tight 10.5 limit even though the flat witness pose stays under it.
        feet = [dict(item) for item in SQUARE_FEET]
        feet[0] = foot("f0", 0.0, 0.0, 10, missed=2)
        payload = self.base_payload(feet=feet, windows=[window("corner", 0.0, 0.0, 10.4)])
        report = plan_seating(payload)
        # Tight limit: some explaining plane lifts the corner above the limit.
        self.assertFalse(report["window_summary"][0]["guaranteed_usable"])
        # A looser limit is guaranteed across every explaining plane.
        loose = plan_seating(self.base_payload(feet=feet, windows=[window("corner", 0.0, 0.0, 11.0)]))
        self.assertTrue(loose["window_summary"][0]["guaranteed_usable"])

    def test_no_standing_arrangement_when_work_area_outside_feet(self):
        payload = self.base_payload(work_area=[[20, 20], [30, 20], [30, 30], [20, 30]])
        report = plan_seating(payload)
        self.assertEqual(report["status"], "no_standing_arrangement")
        self.assertEqual(report["arrangements"], [])

    def test_selection_validation(self):
        report = plan_seating(self.base_payload())
        chosen = report["arrangements"][0]
        selection = validate_selection(report, {
            "shim_foot": chosen["shim_foot"], "contact_feet": chosen["contact_feet"],
            "kept_windows": ["low-a"],
        })
        self.assertEqual(selection["kept_windows"], ["low-a"])
        with self.assertRaises(InputError):
            validate_selection(report, {"shim_foot": None,
                                        "contact_feet": ["f0", "f1", "f2", "f3"],
                                        "kept_windows": ["missing-window"]})

    def test_duplicate_feet_rejected(self):
        feet = [dict(item) for item in SQUARE_FEET]
        feet[1]["id"] = "f0"
        with self.assertRaises(InputError):
            plan_seating(self.base_payload(feet=feet))


def repeat_payload(rows_a, rows_b, check_points, swing=1.0):
    return {
        "reading_error": 0.2,
        "swing_limit": swing,
        "check_points": check_points,
        "loadings": [rows_a, rows_b],
    }


class RepeatVerificationTests(unittest.TestCase):
    def setUp(self):
        payload = {
            "reading_error": 0.2,
            "feet": SQUARE_FEET,
            "work_area": SQUARE_WORK,
            "windows": [window("low-a", 5.0, 5.0, 10.5)],
        }
        self.plan_input = validate_plan_input(payload)
        self.report = plan_seating(payload)
        self.selection = validate_selection(self.report, {
            "shim_foot": None, "contact_feet": self.report["arrangements"][0]["contact_feet"],
            "kept_windows": ["low-a"],
        })

    def test_identical_receipts_verify(self):
        rows = [{"id": item["id"], "lit": 10} for item in SQUARE_FEET]
        result = verify_repeat(self.plan_input, self.selection,
                               repeat_payload(rows, [dict(r) for r in rows], [[5.0, 5.0]]))
        self.assertEqual(result["status"], "verified")
        self.assertTrue(all(row["verdict"] == "within" for row in result["swing_checks"]))
        self.assertTrue(all(row["verdict"] == "held" for row in result["window_checks"]))

    def test_rigid_inconsistency_is_reported(self):
        # Alternating very high and low feet on the six-foot pattern: no plane
        # can reach the high feet without penetrating low ones while carrying
        # the central work area, so the receipt contradicts a rigid plate.
        tall = {"f0", "f2", "f4"}
        rows = [{"id": item["id"], "lit": 30 if item["id"] in tall else 10}
                for item in SQUARE_FEET]
        result = verify_repeat(self.plan_input, self.selection,
                               repeat_payload(rows, [dict(r) for r in rows], [[5.0, 5.0]]))
        self.assertEqual(result["status"], "inconsistent")
        self.assertEqual(result["swing_checks"], [])

    def test_definite_swing_exceedance(self):
        base = [{"id": item["id"], "lit": 10} for item in SQUARE_FEET]
        lifted = [{"id": item["id"], "lit": 14} for item in SQUARE_FEET]  # +4 everywhere
        result = verify_repeat(self.plan_input, self.selection,
                               repeat_payload(base, lifted, [[5.0, 5.0]], swing=1.0))
        self.assertEqual(result["status"], "exceeded")
        self.assertEqual(result["swing_checks"][0]["verdict"], "exceeded")

    def test_inconclusive_when_bands_bridge_the_limit(self):
        base = [{"id": item["id"], "lit": 10} for item in SQUARE_FEET]
        # Second loading: every reading misses one mark, so bands [9.8, 11.2]
        # straddle the swing boundary 1.0; some explaining planes satisfy it,
        # others do not, and the verdict must stay pending.
        wide = [{"id": item["id"], "lit": 10, "missed": 1} for item in SQUARE_FEET]
        result = verify_repeat(self.plan_input, self.selection,
                               repeat_payload(base, wide, [[5.0, 5.0]], swing=1.0))
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["swing_checks"][0]["verdict"], "indeterminate")

    def test_window_violation_detected(self):
        base = [{"id": item["id"], "lit": 10} for item in SQUARE_FEET]
        lifted = [{"id": item["id"], "lit": 12} for item in SQUARE_FEET]  # plate at 11.8..12.2
        result = verify_repeat(self.plan_input, self.selection,
                               repeat_payload(base, lifted, [[5.0, 5.0]], swing=5.0))
        window_row = result["window_checks"][0]
        self.assertEqual(window_row["verdict"], "violated")
        self.assertEqual(result["status"], "exceeded")

    def test_missing_foot_row_rejected(self):
        rows = [{"id": item["id"], "lit": 10} for item in SQUARE_FEET[:3]]
        with self.assertRaises(InputError):
            verify_repeat(self.plan_input, self.selection,
                          repeat_payload(rows, [dict(r) for r in rows], [[5.0, 5.0]]))

    def test_negative_swing_difference_is_judged_symmetrical(self):
        base = [{"id": item["id"], "lit": 14} for item in SQUARE_FEET]
        dropped = [{"id": item["id"], "lit": 10} for item in SQUARE_FEET]  # -4 everywhere
        result = verify_repeat(self.plan_input, self.selection,
                               repeat_payload(base, dropped, [[5.0, 5.0]], swing=1.0))
        self.assertEqual(result["status"], "exceeded")

    def test_missed_marks_on_repeat_widen_bands(self):
        rows = [{"id": item["id"], "lit": 10} for item in SQUARE_FEET]
        rows_b = [{"id": item["id"], "lit": 10, "missed": 0} for item in SQUARE_FEET]
        result = verify_repeat(self.plan_input, self.selection,
                               repeat_payload(rows, rows_b, [[5.0, 5.0]]))
        self.assertEqual(result["status"], "verified")


class SeatingApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.app = create_app(self.temp.name)
        self.client = self.app.test_client()
        created = self.client.post("/api/workspaces", json={"title": "Gauge bench", "location": "H-3"})
        self.workspace_id = created.get_json()["id"]
        self.payload = {
            "reading_error": 0.2,
            "feet": SQUARE_FEET,
            "work_area": SQUARE_WORK,
            "windows": [window("low-a", 5.0, 5.0, 10.5)],
        }

    def tearDown(self):
        self.temp.cleanup()

    def test_preview_save_and_repeat_flow(self):
        preview = self.client.post(f"/api/workspaces/{self.workspace_id}/seating/preview", json=self.payload)
        self.assertEqual(preview.status_code, 200)
        report = preview.get_json()
        chosen = report["arrangements"][0]
        saved = self.client.post(f"/api/workspaces/{self.workspace_id}/seating", json={
            "title": "Plate pose A", "plan_input": self.payload,
            "selection": {"shim_foot": None, "contact_feet": chosen["contact_feet"],
                          "kept_windows": ["low-a"]},
        })
        self.assertEqual(saved.status_code, 201)
        plan_id = saved.get_json()["id"]

        listing = self.client.get(f"/api/workspaces/{self.workspace_id}/seating")
        self.assertEqual(len(listing.get_json()["plans"]), 1)
        detail = self.client.get(f"/api/seating/{plan_id}")
        self.assertEqual(detail.status_code, 200)

        rows = [{"id": item["id"], "lit": 10} for item in SQUARE_FEET]
        repeat = self.client.post(f"/api/seating/{plan_id}/repeat", json={
            "reading_error": 0.2, "swing_limit": 1.0, "check_points": [[5.0, 5.0]],
            "loadings": [rows, [dict(r) for r in rows]],
        })
        self.assertEqual(repeat.status_code, 201)
        self.assertEqual(repeat.get_json()["report"]["status"], "verified")
        history = self.client.get(f"/api/seating/{plan_id}/repeat")
        self.assertEqual(len(history.get_json()["checks"]), 1)

    def test_tampered_selection_refused(self):
        response = self.client.post(f"/api/workspaces/{self.workspace_id}/seating", json={
            "title": "Bad pose", "plan_input": self.payload,
            "selection": {"shim_foot": None, "contact_feet": ["f0", "f1", "f2"],
                          "kept_windows": ["low-a"]},
        })
        self.assertEqual(response.status_code, 400)

    def test_bad_input_returns_400(self):
        broken = dict(self.payload, work_area=[[0, 0], [1, 1]])
        response = self.client.post(f"/api/workspaces/{self.workspace_id}/seating/preview", json=broken)
        self.assertEqual(response.status_code, 400)

    def test_inconclusive_then_supplemented_reading_verifies(self):
        report = self.client.post(f"/api/workspaces/{self.workspace_id}/seating/preview",
                                  json=self.payload).get_json()
        # Choose an arrangement whose kept window is genuinely guaranteed.
        chosen = next(item for item in report["arrangements"]
                      if item["windows"][0]["guaranteed_usable"])
        saved = self.client.post(f"/api/workspaces/{self.workspace_id}/seating", json={
            "title": "Pose A", "plan_input": self.payload,
            "selection": {"shim_foot": chosen["shim_foot"], "contact_feet": chosen["contact_feet"],
                          "kept_windows": ["low-a"]},
        }).get_json()
        plan_id = saved["id"]
        base = [{"id": item["id"], "lit": 10} for item in SQUARE_FEET]
        wide = [{"id": item["id"], "lit": 10, "missed": 1} for item in SQUARE_FEET]
        first = self.client.post(f"/api/seating/{plan_id}/repeat", json={
            "reading_error": 0.2, "swing_limit": 1.0, "check_points": [[5.0, 5.0]],
            "loadings": [base, wide],
        })
        self.assertEqual(first.get_json()["report"]["status"], "inconclusive")
        # Supplementary exact readings remove the ambiguity.
        exact = [{"id": item["id"], "lit": 10} for item in SQUARE_FEET]
        second = self.client.post(f"/api/seating/{plan_id}/repeat", json={
            "reading_error": 0.2, "swing_limit": 1.0, "check_points": [[5.0, 5.0]],
            "loadings": [exact, [dict(r) for r in exact]],
        })
        self.assertEqual(second.get_json()["report"]["status"], "verified")
        history = self.client.get(f"/api/seating/{plan_id}/repeat").get_json()["checks"]
        self.assertEqual([item["report"]["status"] for item in history], ["verified", "inconclusive"])


if __name__ == "__main__":
    unittest.main()
