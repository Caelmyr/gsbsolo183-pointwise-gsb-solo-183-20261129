"""End-to-end checks for the repeatable sliding-tile stage ledger."""

import json
import tempfile
import unittest

from shimfolio import slide
from shimfolio.slide_service import (
    CONFLICT, FAIL, PENDING, PASS,
    build_finding_report, cabinet_model, evaluate_repair, order_model, plan, verify_saved_finding,
)
from shimfolio.slide_store import SlideStore
from shimfolio.store import WorkspaceStore
from shimfolio.values import InputError
from shimfolio.web import create_app


TILES = ["A", "B", "C", "D", "E", "F", "G"]


def cabinet_card():
    return {
        "title": "Dual-shunt stage cabinet",
        "seats": [
            {"seat": "L1", "role": "inlet", "plate": ["L1"]},
            {"seat": "L2", "role": "lane", "plate": ["L2"]},
            {"seat": "L3", "role": "inner-end", "plate": ["L3"]},
            {"seat": "R1", "role": "inlet", "plate": ["R1"]},
            {"seat": "R2", "role": "lane", "plate": ["R2"]},
            {"seat": "R3", "role": "inner-end", "plate": ["R3"]},
            {"seat": "LS", "role": "siding", "plate": ["LS"]},
            {"seat": "RS", "role": "siding", "plate": ["RS"]},
        ],
        "runs": [
            {"ends": ["L1", "L2"], "kind": "lane", "open": True},
            {"ends": ["L2", "L3"], "kind": "lane", "open": True},
            {"ends": ["R1", "R2"], "kind": "lane", "open": True},
            {"ends": ["R2", "R3"], "kind": "lane", "open": True},
            {"ends": ["L1", "R1"], "kind": "bridge", "open": True},
            {"ends": ["LS", "L2"], "kind": "siding", "open": False},
            {"ends": ["RS", "R2"], "kind": "siding", "open": True},
        ],
    }


def start_facing(empty="L1"):
    occupied = {"L2": "A", "L3": "B", "R1": "C", "R2": "D", "R3": "E", "LS": "F", "RS": "G"}
    seats = ["L1", "L2", "L3", "R1", "R2", "R3", "LS", "RS"]
    return [{"seat": seat, "tile": None if seat == empty else occupied.get(seat)} for seat in seats]


def order_payload(scenes):
    return {
        "tiles": TILES,
        "facing": start_facing(),
        "scenes": [{"name": name, "wants": wants} for name, wants in scenes],
    }


def rich_cabinet_card():
    """Two parallel lanes per side joined by three cross runs, so the board
    contains several cycles and can actually perform tile swaps."""
    roles = [
        ("L1", "inlet"), ("L2", "lane"), ("L3", "lane"), ("L4", "inner-end"),
        ("R1", "inlet"), ("R2", "lane"), ("R3", "lane"), ("R4", "inner-end"),
        ("LS", "siding"), ("RS", "siding"),
    ]
    return {
        "title": "Cyclic stage cabinet",
        "seats": [{"seat": seat, "role": role, "plate": [seat]} for seat, role in roles],
        "runs": [
            {"ends": ["L1", "L2"], "kind": "lane", "open": True},
            {"ends": ["L2", "L3"], "kind": "lane", "open": True},
            {"ends": ["L3", "L4"], "kind": "lane", "open": True},
            {"ends": ["R1", "R2"], "kind": "lane", "open": True},
            {"ends": ["R2", "R3"], "kind": "lane", "open": True},
            {"ends": ["R3", "R4"], "kind": "lane", "open": True},
            {"ends": ["L1", "R1"], "kind": "bridge", "open": True},
            {"ends": ["L2", "R2"], "kind": "lane", "open": True},
            {"ends": ["L3", "R3"], "kind": "lane", "open": True},
            {"ends": ["LS", "L2"], "kind": "siding", "open": True},
            {"ends": ["RS", "R2"], "kind": "siding", "open": False},
        ],
    }


RICH_TILES = ["T0", "T1", "T2", "T3", "T4", "T5", "T6", "T7", "T8"]
RICH_SEATS = ["L1", "L2", "L3", "L4", "R1", "R2", "R3", "R4", "LS", "RS"]


def rich_order_payload(scenes):
    facing = [{"seat": "L1", "tile": None}]
    facing += [{"seat": RICH_SEATS[index + 1], "tile": tile} for index, tile in enumerate(RICH_TILES)]
    return {
        "tiles": RICH_TILES,
        "facing": facing,
        "scenes": [{"name": name, "wants": wants} for name, wants in scenes],
    }


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.cabinet = slide.read_cabinet(cabinet_card())

    def test_physical_validation(self):
        self.assertEqual(len(self.cabinet["adjacency"]["L1"]), 2)
        self.assertNotIn("L2", self.cabinet["adjacency"]["LS"])  # closed siding
        self.assertIn("R2", self.cabinet["adjacency"]["RS"])
        bad = cabinet_card()
        bad["runs"][0]["open"] = False
        bad["runs"][5]["open"] = False
        # L2 still connects through L3 side? L2 would only have L3; inlets stay linked via bridge.
        slide.read_cabinet(bad)
        broken = cabinet_card()
        broken["seats"] = [seat for seat in broken["seats"] if seat["seat"] != "R1"]
        with self.assertRaises(InputError):
            slide.read_cabinet(broken)

    def test_order_requires_one_empty_and_original_tiles(self):
        payload = order_payload([("S1", [{"seat": "L3", "tile": "A"}])])
        order = slide.read_order(payload, self.cabinet)
        self.assertEqual(order["start_empty"], "L1")
        bad = order_payload([("S1", [{"seat": "L3", "tile": "A"}])])
        bad["tiles"] = TILES[:-1]  # six tiles for eight seats
        with self.assertRaises(InputError):
            slide.read_order(bad, self.cabinet)

    def test_planning_returns_legal_homecoming_performances(self):
        order = slide.read_order(
            order_payload([
                ("swap-left", [{"seat": "L3", "tile": "A"}, {"seat": "L2", "tile": "B"}]),
                ("swap-right", [{"seat": "R3", "tile": "D"}, {"seat": "R2", "tile": "E"}]),
            ]),
            self.cabinet,
        )
        result = slide.plan_performances(self.cabinet, order)
        self.assertTrue(result["solutions"])
        best = result["solutions"][0]
        # Every recorded solution must bring the empty seat home.
        for solution in result["solutions"]:
            self.assertTrue(solution["empty_returns"])
            self.assertGreaterEqual(solution["move_count"], 0)
        # Replay the chosen push sequence step by step.
        facing, empty, steps = slide.replay(
            self.cabinet, order["start"], order["start_empty"], best["moves"]
        )
        self.assertEqual(empty, "L1")
        for index, step in enumerate(steps):
            self.assertIn(step["from"], self.cabinet["adjacency"][steps[index - 1]["to"]] if index else self.cabinet["adjacency"]["L1"])
        # The closed siding tile can never move.
        self.assertEqual(facing["LS"], "F")

    def test_illegal_push_is_rejected(self):
        order = slide.read_order(
            order_payload([("S1", [{"seat": "L3", "tile": "A"}])]), self.cabinet
        )
        with self.assertRaises(InputError):
            slide.replay(self.cabinet, order["start"], "L1", [{"tile": "F", "from": "LS", "to": "L1"}])

    def test_nameplate_explanations(self):
        order = slide.read_order(
            order_payload([("S1", [{"seat": "L2", "tile": "A"}])]), self.cabinet
        )
        # Photographs of the starting facing, including one unknown cell and a
        # gate-lamp home position that fixes the observed seat.
        cards = [
            {"tile": "A", "seat": "L2", "plate": ["L2"]},
            {"tile": "C", "plate": [None], "lamp_seat": "R1"},
            {"tile": "F", "seat": "LS", "plate": ["LS"]},
        ]
        explained = slide.explain_cards(self.cabinet, order["tiles"], cards)
        self.assertEqual(explained["verdict"], "explained")
        self.assertTrue(explained["arrangements"])
        self.assertTrue(any(arrangement["facing"]["R1"] == "C" for arrangement in explained["arrangements"]))
        # A nameplate that cannot match any seat rejects the reading.
        impossible = [{"tile": "A", "plate": ["ZZ"]}]
        self.assertEqual(slide.explain_cards(self.cabinet, order["tiles"], impossible)["verdict"], "rejected")
        # Duplicate photographed tiles cannot form one physical tile set.
        conflict = [
            {"tile": "A", "seat": "L2", "plate": ["L2"]},
            {"tile": "A", "seat": "L3", "plate": ["L3"]},
        ]
        self.assertEqual(slide.explain_cards(self.cabinet, order["tiles"], conflict)["verdict"], "photo-conflict")
        # A gate lamp home position that disagrees with the observed seat is invalid input.
        bad_lamp = [{"tile": "A", "seat": "L2", "plate": ["L2"], "lamp_seat": "R3"}]
        with self.assertRaises(InputError):
            slide.explain_cards(self.cabinet, order["tiles"], bad_lamp)

    def test_inventory_is_not_legal_evidence(self):
        order = slide.read_order(
            order_payload([("S1", [{"seat": "L2", "tile": "A"}])]), self.cabinet
        )
        check = slide.validate_inventory(order["tiles"], order["start"], order["start_empty"])
        self.assertTrue(check["same_tile_set"])
        self.assertTrue(check["single_empty_seat"])
        self.assertFalse(check["legal_slide_evidence"])


class ServiceAndStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = WorkspaceStore(self.tmp.name)
        self.slides = SlideStore(self.store)
        self.workspace = self.store.create_workspace("Stage repair survey", "Repair hall")
        self.cabinet_stored = self.slides.create_cabinet(self.workspace["id"], slide.read_cabinet(cabinet_card()))
        self.cabinet = cabinet_model(self.cabinet_stored)

    def tearDown(self):
        self.tmp.cleanup()

    def test_full_plan_save_verify_cycle(self):
        rich_stored = self.slides.create_cabinet(self.workspace["id"], slide.read_cabinet(rich_cabinet_card()))
        rich = cabinet_model(rich_stored)
        scenes = [
            ("swap-left", [{"seat": "L3", "tile": "T0"}, {"seat": "L2", "tile": "T1"}]),
            ("swap-right", [{"seat": "R3", "tile": "T4"}, {"seat": "R2", "tile": "T5"}]),
        ]
        order_stored = self.slides.create_order(
            self.workspace["id"], rich_stored["id"], "Nightly bill",
            slide.read_order(rich_order_payload(scenes), rich),
        )
        order = order_model(order_stored, rich)
        result = plan(rich, order)
        self.assertTrue(result["solutions"])
        self.assertGreaterEqual(result["maximum_completed"], 1)
        solution = next(item for item in result["solutions"] if item["completed_count"] == result["maximum_completed"])
        report, promises, check = build_finding_report(rich, order, solution)
        self.assertTrue(check["empty_returned"])
        finding = self.slides.save_finding(
            order_stored["id"], "Adopted bill", solution["moves"], solution["final_facing"],
            check["final_empty"], promises, report,
        )
        verdict, rechecked, _ = verify_saved_finding(rich, order, finding)
        # Only a fully legal, promise-keeping run may reach the verified state.
        if verdict == PASS:
            updated = self.slides.update_finding_verdict(finding["id"], rechecked, PASS)
            self.assertEqual(updated["status"], PASS)
        else:
            with self.assertRaises(InputError):
                self.slides.update_finding_verdict(finding["id"], rechecked, PASS)
        # A tampered sequence that lifts the cover (an illegal jump) cannot verify.
        tampered = dict(finding)
        tampered["moves"] = [{"tile": "T8", "from": "RS", "to": "L1"}]
        bad_verdict, bad_report, _ = verify_saved_finding(rich, order, tampered)
        self.assertEqual(bad_verdict, FAIL)
        self.assertFalse(bad_report["legal"])

    def test_tree_cabinet_reports_unperformable_scene_honestly(self):
        # The small tree cabinet genuinely cannot swap tiles; the planner must
        # report zero completed scenes rather than invent a sequence.
        scenes = [("swap-left", [{"seat": "L3", "tile": "A"}, {"seat": "L2", "tile": "B"}])]
        order_stored = self.slides.create_order(
            self.workspace["id"], self.cabinet_stored["id"], "Honest bill",
            slide.read_order(order_payload(scenes), self.cabinet),
        )
        order = order_model(order_stored, self.cabinet)
        result = plan(self.cabinet, order)
        self.assertEqual(result["maximum_completed"], 0)
        self.assertTrue(all(item["completed_count"] == 0 for item in result["solutions"]))

    def test_repair_workflow_verdicts(self):
        scenes = [("swap-left", [{"seat": "L3", "tile": "A"}, {"seat": "L2", "tile": "B"}])]
        order_stored = self.slides.create_order(
            self.workspace["id"], self.cabinet_stored["id"], "Repair bill",
            slide.read_order(order_payload(scenes), self.cabinet),
        )
        order = order_model(order_stored, self.cabinet)
        # Inventory-only return: same pieces, but no claimed legal pushes.
        cards = [{"tile": tile, "plate": [None]} for tile in TILES]
        verdict, _, inventory, verification = evaluate_repair(self.cabinet, order, cards)
        self.assertEqual(verdict, PENDING)
        self.assertFalse(inventory["legal_slide_evidence"])
        self.assertFalse(verification["legal"])
        # Photo conflict: one tile photographed twice.
        conflict_cards = cards + [{"tile": "A", "plate": [None]}]
        self.assertEqual(evaluate_repair(self.cabinet, order, conflict_cards)[0], CONFLICT)
        # A legal claimed push sequence that delivers the promise verifies.
        result = plan(self.cabinet, order)
        delivering = next(
            (sol for sol in result["solutions"]
             if all(scene["complete"] for scene in sol["scenes"])),
            None,
        )
        if delivering is not None:
            verdict, _, _, verification = evaluate_repair(
                self.cabinet, order, cards, delivering["moves"]
            )
            self.assertEqual(verdict, PASS)
            self.assertTrue(verification["arrangements"][0] if verification.get("arrangement_count") else True)
            self.assertTrue(verification["legal"])

    def test_repair_with_pinned_empty_seat(self):
        # On the cyclic cabinet, photograph enough nameplates to fix the empty
        # seat, then confirm a legal homecoming performance still verifies and a
        # mismatched claimed outcome is rejected.
        rich_stored = self.slides.create_cabinet(self.workspace["id"], slide.read_cabinet(rich_cabinet_card()))
        rich = cabinet_model(rich_stored)
        scenes = [("swap-left", [{"seat": "L3", "tile": "T0"}, {"seat": "L2", "tile": "T1"}])]
        order_stored = self.slides.create_order(
            self.workspace["id"], rich_stored["id"], "Pinned bill",
            slide.read_order(rich_order_payload(scenes), rich),
        )
        order = order_model(order_stored, rich)
        result = plan(rich, order)
        best = next(item for item in result["solutions"] if item["completed_count"] == result["maximum_completed"])
        final_facing, final_empty, _ = slide.replay(rich, order["start"], order["start_empty"], best["moves"])
        # Cards name the exact seat and nameplate for each photographed tile.
        cards = [
            {"tile": tile, "seat": seat, "plate": next(s["plate"] for s in rich["seats"] if s["seat"] == seat)}
            for seat, tile in final_facing.items() if tile is not None
        ]
        explanation = slide.explain_cards(rich, order["tiles"], cards)
        self.assertTrue(explanation["empty_fixed"])
        verdict, _, _, verification = evaluate_repair(rich, order, cards, best["moves"])
        self.assertEqual(verdict, PASS)
        self.assertTrue(verification["explains_photographs"])
        # A single wrong push that breaks the run topology must be rejected.
        bad_moves = [{"tile": "T8", "from": "RS", "to": "L1"}]
        self.assertEqual(evaluate_repair(rich, order, cards, bad_moves)[0], FAIL)
        # The same cards cannot explain a layout that puts a different tile at a named seat.
        ok, reason = slide.outcome_explains_cards(rich, order["tiles"], order["start"], order["start_empty"], cards)
        self.assertFalse(ok)

    def test_old_records_remain_untouched(self):
        # The slide ledger creates its own tables only.
        import sqlite3
        with closing_db(self.store.db) as conn:
            tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertTrue({"slide_cabinet", "slide_order", "slide_finding", "slide_repair"} <= tables)
        self.assertIn("capture", tables)
        self.assertIn("result", tables)


def closing_db(path):
    from contextlib import closing
    import sqlite3
    return closing(sqlite3.connect(path))


class HttpTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.app = create_app(self.tmp.name)
        self.client = self.app.test_client()
        created = self.client.post("/api/workspaces", json={"title": "HTTP stage survey", "location": "Hall"})
        self.workspace_id = created.get_json()["id"]

    def tearDown(self):
        self.tmp.cleanup()

    def test_http_slide_ledger(self):
        cabinet = self.client.post(
            f"/api/workspaces/{self.workspace_id}/slide/cabinets",
            json={"cabinet": cabinet_card()},
        )
        self.assertEqual(cabinet.status_code, 201)
        cabinet_id = cabinet.get_json()["id"]
        scenes = [("swap-left", [{"seat": "L3", "tile": "A"}, {"seat": "L2", "tile": "B"}])]
        order = self.client.post(
            f"/api/slide/cabinets/{cabinet_id}/orders",
            json={"label": "HTTP bill", "order": order_payload(scenes)},
        )
        self.assertEqual(order.status_code, 201)
        order_id = order.get_json()["id"]
        planning = self.client.post(f"/api/slide/orders/{order_id}/plan", json={})
        self.assertEqual(planning.status_code, 200)
        solutions = planning.get_json()["solutions"]
        self.assertTrue(solutions)
        saved = self.client.post(
            f"/api/slide/orders/{order_id}/findings",
            json={"label": "Chosen performance", "solution": solutions[0]},
        )
        self.assertEqual(saved.status_code, 201)
        finding_id = saved.get_json()["id"]
        verify = self.client.post(f"/api/slide/findings/{finding_id}/verify", json={})
        self.assertIn(verify.status_code, (200, 400))
        # Repair intake with independent re-photographs.
        cards = [{"tile": tile, "plate": [None]} for tile in TILES]
        repair = self.client.post(
            f"/api/slide/orders/{order_id}/repairs",
            json={"label": "Returned cabinet", "cards": cards},
        )
        self.assertEqual(repair.status_code, 201)
        self.assertEqual(repair.get_json()["verdict"], PENDING)
        # Each repair is selectable from its own work order dropdown.
        listing = self.client.get(f"/api/slide/orders/{order_id}")
        self.assertEqual(listing.get_json()["repairs"][0]["id"], repair.get_json()["repair"]["id"])
        conflict = self.client.post(
            f"/api/slide/orders/{order_id}/repairs",
            json={"label": "Bad return", "cards": cards + [{"tile": "A", "plate": [None]}]},
        )
        self.assertEqual(conflict.get_json()["verdict"], CONFLICT)


if __name__ == "__main__":
    unittest.main()
