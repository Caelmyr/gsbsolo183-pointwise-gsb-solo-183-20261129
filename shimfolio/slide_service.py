"""Application workflow for the sliding-tile stage ledger.

The service enforces the order of evidence required by the repair house:

1. every photographed original reading must admit at least one physical seat
   arrangement on this cabinet;
2. each compatible arrangement must be reachable from the work order's
   photographed starting facing by legal single-seat pushes along open runs,
   with the empty seat returning to its original park;
3. the resulting facing must actually complete every scene promised by the
   work order.

Only a run that passes every stage may be verified.  An inventory that merely
confirms the same tile set and one empty seat is recorded separately and can
never stand in for a legal slide sequence.
"""

from collections import Counter

from . import slide
from .values import InputError, mapping, sequence, text_value


# Verdicts shared with the page.
PASS = "verified"          # a legal, promise-keeping performance exists
FAIL = "rejected"          # no physical arrangement can explain the photos
PENDING = "pending"        # some arrangements good, some unproven
CONFLICT = "photo-conflict"  # the readings do not even form one original tile set


def _facing_from_rows(rows, cabinet):
    data = sequence(rows, "Facing rows", len(cabinet["seats"]), len(cabinet["seats"]))
    seat_set = {seat["seat"] for seat in cabinet["seats"]}
    facing = {}
    for raw in data:
        item = mapping(raw, "Facing row")
        seat = text_value(item.get("seat"), "Facing seat", 24)
        if seat not in seat_set:
            raise InputError(f"Facing references unknown seat {seat}.")
        tile = item.get("tile")
        if tile is not None:
            tile = text_value(tile, "Facing tile", 40)
        facing[seat] = tile
    empties = [seat for seat, tile in facing.items() if tile is None]
    if len(empties) != 1:
        raise InputError("A facing must contain exactly one empty seat.")
    occupied = [tile for tile in facing.values() if tile is not None]
    if Counter(occupied) != Counter(cabinet["tiles"]):
        raise InputError("A facing must use exactly the cabinet's original tile set.")
    return facing, empties[0]


def cabinet_model(stored_cabinet):
    """Strip persistence fields and return the engine-ready cabinet card."""
    spec = stored_cabinet["spec"]
    return slide.read_cabinet(spec)


def order_model(stored_order, cabinet):
    spec = stored_order["spec"]
    order = slide.read_order(spec, cabinet)
    return order


def plan(cabinet, order):
    return slide.plan_performances(cabinet, order)


def build_finding_report(cabinet, order, solution):
    """Assemble the persisted report for one chosen performance."""
    facing = {row["seat"]: row["tile"] for row in solution["final_facing"]}
    check = slide.verify_performance(cabinet, order, facing, order["start_empty"], solution["moves"])
    report = {
        "title": "Sliding stage performance",
        "move_count": check["steps"] and len(check["steps"]),
        "states_visited": solution.get("states_visited"),
        "verdict": PASS if check["legal"] and check["promises_kept"] else PENDING,
        "legal": check["legal"],
        "empty_returned": check["empty_returned"],
        "promises_kept": check["promises_kept"],
        "completed_scenes": solution.get("completed_scenes", []),
        "completed_count": solution.get("completed_count", 0),
        "promised_scenes": [scene["name"] for scene in order["scenes"]],
        "scene_results": check["scenes"],
        "exhausted": solution.get("exhausted", False),
        "legend": ("Each push moves one tile along one open run into the single empty seat; "
                   "the cover is never lifted during the performance."),
    }
    promises = {
        "scenes": solution.get("completed_scenes", []),
        "all_promised": check["promises_kept"],
        "empty_returns_to": order["start_empty"],
    }
    return report, promises, check


def verify_saved_finding(cabinet, order, finding):
    """Re-run the full physical check against the stored push sequence."""
    facing = {row["seat"]: row["tile"] for row in finding["final_facing"]}
    try:
        result = slide.verify_performance(cabinet, order, facing, finding["final_empty"], finding["moves"])
    except InputError as exc:
        result = {
            "legal": False, "reachable": False, "empty_returned": False,
            "final_empty": None, "steps": [],
            "scenes": [slide.scene_status(scene, order["start"]) for scene in order["scenes"]],
            "promises_kept": False, "rejection": str(exc),
        }
    verdict = PASS if result["legal"] and result["promises_kept"] else FAIL
    report = dict(finding["report"])
    report.update({
        "verdict": verdict, "legal": result["legal"], "reachable": result["reachable"],
        "empty_returned": result["empty_returned"], "promises_kept": result["promises_kept"],
        "scene_results": result["scenes"], "rechecked_steps": result["steps"],
    })
    if "rejection" in result:
        report["rejection"] = result["rejection"]
    return verdict, report, result


def evaluate_repair(cabinet, order, cards, claimed_moves=None):
    """Run the staged evidence check for a returned, independently photographed cabinet.

    Stage 1: the re-photographs must admit at least one physical arrangement
    using the original tile set (otherwise photo-conflict or rejected).
    Stage 2, when pushes are claimed: replay them from the original starting
    facing; every step must be a legal single-seat slide and the empty seat
    must return home.
    Stage 3: the replayed outcome must itself explain every photographed
    reading and complete every scene promised by the work order.

    An inventory-only return (no claimed pushes) can never pass stage 2; it is
    recorded as pending with an explicit note that inventory is not legal
    slide evidence.
    """
    explanation = slide.explain_cards(cabinet, order["tiles"], cards)

    if explanation["verdict"] == "photo-conflict":
        return CONFLICT, explanation, None, None
    if explanation["verdict"] == "rejected":
        return FAIL, explanation, None, None

    inventory = slide.validate_inventory(order["tiles"], order["start"], order["start_empty"])
    if not claimed_moves:
        verification = {
            "arrangement_count": len(explanation["arrangements"]),
            "claim_evaluated": False,
            "legal": False, "reachable": False, "promises_kept": False,
            "inventory_only_note": "Inventory confirms the original tile set and one empty seat; it is not evidence of legal pushes.",
            "verdict": PENDING,
        }
        return PENDING, explanation, inventory, verification

    try:
        final_facing, final_empty, steps = slide.replay(
            cabinet, order["start"], order["start_empty"], claimed_moves
        )
    except InputError as exc:
        verification = {
            "arrangement_count": len(explanation["arrangements"]),
            "claim_evaluated": True, "replay_error": str(exc),
            "legal": False, "reachable": False, "promises_kept": False,
            "inventory_only_note": "A cover-open replacement is not a legal push sequence.",
            "verdict": FAIL,
        }
        return FAIL, explanation, inventory, verification

    explains, reason = slide.outcome_explains_cards(
        cabinet, order["tiles"], final_facing, final_empty, cards
    )
    scene_results = [slide.scene_status(scene, final_facing) for scene in order["scenes"]]
    promises_kept = all(scene["complete"] for scene in scene_results)
    empty_returned = final_empty == order["start_empty"]
    legal = explains and empty_returned
    verdict = PASS if legal and promises_kept else FAIL
    verification = {
        "arrangement_count": len(explanation["arrangements"]),
        "claim_evaluated": True,
        "replay_error": None,
        "explains_photographs": explains,
        "explanation_reason": reason,
        "reachable": explains,
        "empty_returned": empty_returned,
        "legal": legal,
        "promises_kept": promises_kept,
        "final_empty": final_empty,
        "steps": steps,
        "scene_results": scene_results,
        "inventory_only_note": "Inventory confirms the original tile set and one empty seat; it is not evidence of legal pushes.",
        "verdict": verdict,
    }
    return verdict, explanation, inventory, verification


def summarize_order(cabinet, order):
    """Lightweight summary used by the work order dropdown."""
    return {
        "seat_count": len(cabinet["seats"]),
        "tile_count": len(order["tiles"]),
        "start_empty": order["start_empty"],
        "scene_count": len(order["scenes"]),
        "scenes": [scene["name"] for scene in order["scenes"]],
    }
