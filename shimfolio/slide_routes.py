"""HTTP routes for the repeatable sliding-tile stage ledger."""

from flask import jsonify, request

from . import slide
from .slide_service import (
    CONFLICT,
    FAIL,
    PENDING,
    PASS,
    build_finding_report,
    cabinet_model,
    evaluate_repair,
    order_model,
    plan,
    summarize_order,
    verify_saved_finding,
)
from .values import InputError, mapping, sequence, text_value


def _payload():
    data = request.get_json(silent=True)
    return mapping(data, "Request input")


def register_slide_routes(app, slide_store):
    def cabinet_or_404(cabinet_id):
        stored = slide_store.read_cabinet(cabinet_id)
        return stored, cabinet_model(stored)

    def order_or_404(order_id):
        stored = slide_store.read_order(order_id)
        _, cabinet = cabinet_or_404(stored["cabinet_id"])
        return stored, cabinet, order_model(stored, cabinet)

    @app.get("/api/workspaces/<workspace_id>/slide/cabinets")
    def list_cabinets(workspace_id):
        return jsonify(cabinets=slide_store.list_cabinets(workspace_id))

    @app.post("/api/workspaces/<workspace_id>/slide/cabinets")
    def create_cabinet(workspace_id):
        data = _payload()
        cabinet = slide.read_cabinet(data.get("cabinet"))
        stored = slide_store.create_cabinet(workspace_id, cabinet)
        return jsonify(stored), 201

    @app.get("/api/slide/cabinets/<cabinet_id>")
    def read_cabinet(cabinet_id):
        stored, cabinet = cabinet_or_404(cabinet_id)
        return jsonify(cabinet=stored, model=cabinet)

    @app.get("/api/slide/cabinets/<cabinet_id>/orders")
    def list_orders(cabinet_id):
        stored, cabinet = cabinet_or_404(cabinet_id)
        orders = slide_store.list_orders(stored["workspace_id"], cabinet_id)
        return jsonify(orders=[dict(order, summary=summarize_order(cabinet, order_model(order, cabinet))) for order in orders])

    @app.post("/api/slide/cabinets/<cabinet_id>/orders")
    def create_order(cabinet_id):
        stored, cabinet = cabinet_or_404(cabinet_id)
        data = _payload()
        order = slide.read_order(data.get("order"), cabinet)
        saved = slide_store.create_order(stored["workspace_id"], cabinet_id, data.get("label", "Slide work order"), order)
        return jsonify(saved), 201

    @app.get("/api/slide/orders/<order_id>")
    def read_order(order_id):
        stored, cabinet, order = order_or_404(order_id)
        return jsonify(order=stored, cabinet=cabinet, model=order,
                       summary=summarize_order(cabinet, order),
                       findings=slide_store.list_findings(order_id),
                       repairs=slide_store.list_repairs(order_id))

    @app.post("/api/slide/orders/<order_id>/plan")
    def plan_order(order_id):
        stored, cabinet, order = order_or_404(order_id)
        result = plan(cabinet, order)
        # Persist nothing yet: the operator chooses one bill of scenes first.
        return jsonify(result)

    @app.post("/api/slide/orders/<order_id>/findings")
    def save_finding(order_id):
        stored, cabinet, order = order_or_404(order_id)
        data = _payload()
        solution = mapping(data.get("solution"), "Chosen performance")
        moves = sequence(solution.get("moves"), "Push sequence", 0, 4000)
        facing_rows = sequence(solution.get("final_facing"), "Final facing", len(cabinet["seats"]), len(cabinet["seats"]))
        report, promises, check = build_finding_report(cabinet, order, solution)
        final_empty = check["final_empty"]
        saved = slide_store.save_finding(
            order_id, data.get("label", "Adopted performance"), moves, facing_rows, final_empty, promises, report
        )
        return jsonify(saved), 201

    @app.get("/api/slide/findings/<finding_id>")
    def read_finding(finding_id):
        finding = slide_store.read_finding(finding_id)
        stored, cabinet, order = order_or_404(finding["order_id"])
        return jsonify(finding=finding, order=stored, cabinet=cabinet)

    @app.post("/api/slide/findings/<finding_id>/verify")
    def verify_finding(finding_id):
        finding = slide_store.read_finding(finding_id)
        stored, cabinet, order = order_or_404(finding["order_id"])
        verdict, report, result = verify_saved_finding(cabinet, order, finding)
        if verdict != PASS:
            raise InputError("Verify finding is only allowed when every physical and promised-scene check passes.")
        updated = slide_store.update_finding_verdict(finding_id, report, PASS)
        return jsonify(finding=updated, verification=result)

    @app.get("/api/slide/orders/<order_id>/repairs")
    def list_repairs(order_id):
        order_or_404(order_id)
        return jsonify(repairs=slide_store.list_repairs(order_id))

    @app.post("/api/slide/orders/<order_id>/repairs")
    def create_repair(order_id):
        stored, cabinet, order = order_or_404(order_id)
        data = _payload()
        label = text_value(data.get("label", "Repair intake"), "Repair label", 120)
        cards = sequence(data.get("cards"), "Repair photo readings", 1, 40)
        claimed_moves = data.get("moves")
        if claimed_moves is not None:
            claimed_moves = sequence(claimed_moves, "Claimed push sequence", 0, 4000)
        verdict, explanation, inventory, verification = evaluate_repair(cabinet, order, cards, claimed_moves)
        saved = slide_store.save_repair(order_id, label, cards, explanation, inventory, verification, verdict)
        code = 201
        return jsonify(repair=saved, verdict=verdict,
                       verdict_text={PASS: "verified", FAIL: "rejected",
                                     PENDING: "pending", CONFLICT: "photo-conflict"}[verdict]), code

    @app.get("/api/slide/repairs/<repair_id>")
    def read_repair(repair_id):
        repair = slide_store.read_repair(repair_id)
        stored, cabinet, order = order_or_404(repair["order_id"])
        return jsonify(repair=repair, order=stored, cabinet=cabinet)
