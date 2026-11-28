"""Rigid gauge-plate support seating and repeat-loading verification.

Engineering model
-----------------
* Every support foot has a fixed planar position and one instrument reading.
  A reading of ``n`` lit marks with ``m`` missed marks and reading error
  ``e`` admits every true foot height in the closed band
  ``[n - e, n + m + e]``.
* The gauge plate is a single rigid plane ``z = a*x + b*y + c``.  It may not
  penetrate a foot, so every foot only constrains the plane from above:
  ``plane(p_i) <= U_i``.  A foot *contacts* the plate when the plane can
  equal one of its admissible true heights, i.e. ``L_i <= plane(p_i) <= U_i``.
* A pose carries a resultant point when that point lies in the convex hull
  of the contacting feet, boundary included.  One pose must carry the whole
  convex work-area polygon, so every polygon vertex must be in that hull.
* One fixed-thickness shim may be placed on a single allowed foot, or not
  used.  When placed it raises that foot's whole accepted band.

Feasible planes form polytopes.  Every vertex of such a polytope is pinned
by three band edges of three non-collinear feet, so all candidate poses are
found by solving the 3x3 plane systems for every foot triple and each
combination of lower/upper band edge, then checking the penetration limits
and the work-area hull.

Repeat loading
--------------
Two new photographs give fresh readings.  Each loading independently admits
a family of rigid planes (the ordered seating pose is never used as a
measured constraint).  For every check point and every kept window the
extreme plate heights over *all* explaining planes are taken, so a limit is
only declared satisfied when every admissible plane satisfies it, only
declared failed when every admissible plane violates it, and otherwise the
verdict is left pending for supplementary readings.
"""

from itertools import combinations

import numpy as np

from .values import InputError, integer, point, sequence, text_value, value_range


GEOMETRY_TOL = 1e-9
MAX_FEET = 16
MAX_WORK_POINTS = 48
MAX_WINDOWS = 24
MAX_PLANS = 64
MAX_REPEATS = 96


# ---------------------------------------------------------------------------
# Input validation and accepted height bands
# ---------------------------------------------------------------------------

def reading_band(reading, error):
    """Closed accepted height band for one instrument reading."""
    n = integer(reading.get("lit"), "Lit mark count", 0, 1_000_000)
    m = integer(reading.get("missed", 0), "Missed mark count", 0, 1_000_000)
    e = value_range(error, "Instrument reading error", 0.0, 1000.0)
    return float(n) - e, float(n) + float(m) + e


def _foot(raw, index, error):
    position = point(raw.get("position"), f"Foot {index + 1} position")
    low, high = reading_band(raw, error)
    if high < low - GEOMETRY_TOL:
        raise InputError(f"Foot {index + 1} has an empty accepted height band.")
    return {"id": text_value(raw.get("id", f"foot-{index + 1}"),
                             f"Foot {index + 1} identifier", 40),
            "position": list(position), "band": [low, high]}


def _convex_polygon(raw_points):
    points = [point(item, "Work area point") for item in raw_points]
    if len(points) < 3:
        raise InputError("The work area needs at least three points.")
    hull = convex_hull(points)
    if len(hull) < 3:
        raise InputError("The work area points must form a non-degenerate convex polygon.")
    if len(hull) != len(set(map(tuple, points))):
        raise InputError("The work area points must form a convex polygon without interior repetitions.")
    return [list(item) for item in points]


def validate_plan_input(payload):
    """Validate a seating request into normalised plain data."""
    if not isinstance(payload, dict):
        raise InputError("The seating request must be an object.")
    error = value_range(payload.get("reading_error", 0.0), "Instrument reading error", 0.0, 1000.0)
    feet = [_foot(raw, index, error)
            for index, raw in enumerate(sequence(payload.get("feet"), "Support feet", 3, MAX_FEET))]
    ids = [foot["id"] for foot in feet]
    if len(set(ids)) != len(ids):
        raise InputError("Every support foot needs a unique identifier.")
    if any(a == b for a, b in combinations((foot["position"] for foot in feet), 2)):
        raise InputError("Two support feet share the same planar position.")

    work_area = _convex_polygon(sequence(payload.get("work_area"), "Work area points", 3, MAX_WORK_POINTS))

    windows = []
    for index, raw in enumerate(sequence(payload.get("windows", []), "Probe windows", 0, MAX_WINDOWS)):
        windows.append({
            "id": text_value(raw.get("id", f"window-{index + 1}"), f"Window {index + 1} identifier", 40),
            "position": list(point(raw.get("position"), f"Window {index + 1} position")),
            "height_limit": value_range(raw.get("height_limit"), f"Window {index + 1} plate-bottom limit",
                                        -100000.0, 100000.0),
        })
    if len({window["id"] for window in windows}) != len(windows):
        raise InputError("Every probe window needs a unique identifier.")
    if not windows:
        raise InputError("Give at least one low-side probe window.")

    shim = None
    raw_shim = payload.get("shim")
    if raw_shim is not None:
        if not isinstance(raw_shim, dict):
            raise InputError("The shim description must be an object.")
        thickness = value_range(raw_shim.get("thickness"), "Shim thickness", 0.0, 100000.0)
        allowed = sequence(raw_shim.get("allowed_feet", []), "Shim-allowed feet", 1, len(feet))
        allowed_ids = []
        for value in allowed:
            if not isinstance(value, str) or value not in ids:
                raise InputError("The shim can only be placed on a listed support foot.")
            allowed_ids.append(value)
        if len(set(allowed_ids)) != len(allowed_ids):
            raise InputError("List each shim-allowed foot only once.")
        shim = {"thickness": thickness, "allowed_feet": list(dict.fromkeys(allowed_ids))}

    return {"feet": feet, "work_area": work_area, "windows": windows, "shim": shim,
            "reading_error": error}


# ---------------------------------------------------------------------------
# Convex geometry (monotone chain; collinear hull-edge points retained)
# ---------------------------------------------------------------------------

def _cross(origin, a, b):
    return (a[0] - origin[0]) * (b[1] - origin[1]) - (a[1] - origin[1]) * (b[0] - origin[0])


def convex_hull(points):
    """Counter-clockwise convex hull; collinear edge points are kept."""
    ordered = sorted((float(x), float(y)) for x, y in points)
    unique = []
    for item in ordered:
        if not unique or item != unique[-1]:
            unique.append(item)
    if len(unique) <= 2:
        return unique

    def build(series):
        hull = []
        for item in series:
            while len(hull) >= 2 and _cross(hull[-2], hull[-1], item) <= GEOMETRY_TOL:
                hull.pop()
            hull.append(item)
        return hull

    return build(unique)[:-1] + build(reversed(unique))[:-1]


def point_in_convex(target, hull):
    """Inside or on the boundary of a convex polygon; segments handled too."""
    if len(hull) == 1:
        return abs(target[0] - hull[0][0]) <= GEOMETRY_TOL and abs(target[1] - hull[0][1]) <= GEOMETRY_TOL
    if len(hull) == 2:
        a, b = hull
        if abs(_cross(a, b, target)) > GEOMETRY_TOL:
            return False
        return (min(a[0], b[0]) - GEOMETRY_TOL <= target[0] <= max(a[0], b[0]) + GEOMETRY_TOL
                and min(a[1], b[1]) - GEOMETRY_TOL <= target[1] <= max(a[1], b[1]) + GEOMETRY_TOL)
    for i in range(len(hull)):
        if _cross(hull[i], hull[(i + 1) % len(hull)], target) < -GEOMETRY_TOL:
            return False
    return True


def hull_covers_polygon(hull, polygon):
    return all(point_in_convex(vertex, hull) for vertex in polygon)


def non_collinear(points):
    return any(abs(_cross(a, b, c)) > GEOMETRY_TOL for a, b, c in combinations(points, 3))


# ---------------------------------------------------------------------------
# Plane enumeration
# ---------------------------------------------------------------------------

def plane_height(plane, position):
    return float(plane[0] * position[0] + plane[1] * position[1] + plane[2])


def _upper_bounds_only(bands, positions):
    """Penetration LP: every foot only bounds the plane from above."""
    from scipy.optimize import linprog

    a_ub, b_ub = [], []
    for (low, high), (x, y) in zip(bands, positions, strict=True):
        a_ub.append([x, y, 1.0])
        b_ub.append(high)
    return a_ub, b_ub


def _contact_program(bands, positions, contacts, extra_windows=(), objective=None, maximize=False):
    """LP with upper bounds everywhere and lower bounds on contacting feet."""
    from scipy.optimize import linprog

    a_ub, b_ub = _upper_bounds_only(bands, positions)
    for index in contacts:
        x, y = positions[index]
        a_ub.append([-x, -y, -1.0])
        b_ub.append(-bands[index][0])
    for window in extra_windows:
        x, y = window["position"]
        a_ub.append([x, y, 1.0])
        b_ub.append(float(window["height_limit"]))
    if objective is None:
        cost = [0.0, 0.0, 0.0]
    else:
        x, y = objective
        sign = -1.0 if maximize else 1.0
        cost = [sign * x, sign * y, sign]
    return linprog(c=cost, A_ub=a_ub, b_ub=b_ub, bounds=[(None, None)] * 3, method="highs")


def _minimal_covering_sets(positions, work_area):
    """Inclusion-minimal foot subsets whose convex hull covers the work area.

    Feasibility of contact sets only decreases as feet are added, so every
    physically possible pose has at least one minimal covering set as its
    geometric core.  The first covering set size encountered is the minimum.
    """
    count = len(positions)
    for size in range(3, count + 1):
        covering = []
        for contacts in combinations(range(count), size):
            points = [positions[i] for i in contacts]
            if not non_collinear(points):
                continue
            if hull_covers_polygon(convex_hull(points), work_area):
                covering.append(contacts)
        if covering:
            return covering
    return []


def _is_feasible(bands, positions, contacts):
    return _contact_program(bands, positions, contacts).status == 0


def _expand_to_maximal(bands, positions, seed):
    """Greedily add every foot that can still contact while remaining feasible."""
    contacts = set(seed)
    for index in range(len(positions)):
        if index in contacts:
            continue
        trial = tuple(sorted(contacts | {index}))
        if _is_feasible(bands, positions, trial):
            contacts.add(index)
    return tuple(sorted(contacts))


def seating_families(bands, positions, work_area):
    """Return ``(minimal_feasible, maximal_poses)`` for one band arrangement.

    * ``minimal_feasible`` lists every feasible inclusion-minimal covering
      contact set with a witness plane; the union of their polytopes is the
      full set of planes that can explain the receipt.
    * ``maximal_poses`` lists deterministic maximal feasible contact sets,
      one per feasible minimal core, describing concrete standing poses.
    """
    minimal = []
    for contacts in _minimal_covering_sets(positions, work_area):
        result = _contact_program(bands, positions, contacts)
        if result.status == 0:
            minimal.append((contacts, tuple(float(v) for v in result.x)))
    maximal = {}
    for contacts, _ in minimal:
        expanded = _expand_to_maximal(bands, positions, contacts)
        if expanded not in maximal:
            result = _contact_program(bands, positions, expanded)
            maximal[expanded] = tuple(float(v) for v in result.x)
    return minimal, [(contacts, plane) for contacts, plane in maximal.items()]


def adjusted_bands(feet, shim_foot_id, shim_thickness):
    bands = [tuple(foot["band"]) for foot in feet]
    if shim_foot_id is not None:
        index = next(i for i, foot in enumerate(feet) if foot["id"] == shim_foot_id)
        low, high = bands[index]
        bands[index] = (low + shim_thickness, high + shim_thickness)
    return bands


# ---------------------------------------------------------------------------
# Part 1: seating plan search
# ---------------------------------------------------------------------------

def _window_extrema(bands, positions, contacts, target):
    """Worst-case plate heights at one point over one contact polytope."""
    low_result = _contact_program(bands, positions, contacts, objective=target)
    if low_result.status != 0:
        return None
    high_result = _contact_program(bands, positions, contacts, objective=target, maximize=True)
    if high_result.status != 0:
        return None
    return low_result.fun, -high_result.fun


def _family_extrema(bands, positions, feasible_sets, target):
    """Extreme plate height at a point across every explaining-plane polytope."""
    lowest, highest = float("inf"), float("-inf")
    for contacts in feasible_sets:
        result_low = _contact_program(bands, positions, contacts, objective=target)
        result_high = _contact_program(bands, positions, contacts, objective=target, maximize=True)
        if result_low.status != 0 or result_high.status != 0:
            continue
        lowest = min(lowest, result_low.fun)
        highest = max(highest, -result_high.fun)
    return lowest, highest


def _arrangement(feet, bands, positions, work_area, windows, shim_foot_id, thickness, contacts, plane):
    window_rows = []
    for window in windows:
        extrema = _window_extrema(bands, positions, contacts, window["position"])
        if extrema is None:
            window_rows.append({"window": window["id"], "position": window["position"],
                                "limit": window["height_limit"], "guaranteed_usable": False,
                                "max_plate_bottom": None, "min_plate_bottom": None})
            continue
        lowest, highest = extrema
        window_rows.append({
            "window": window["id"], "position": window["position"], "limit": window["height_limit"],
            "min_plate_bottom": round(lowest, 6), "max_plate_bottom": round(highest, 6),
            "guaranteed_usable": bool(highest <= window["height_limit"] + GEOMETRY_TOL),
        })
    return {
        "shim_foot": shim_foot_id, "shim_thickness": round(thickness, 6),
        "contact_feet": [feet[i]["id"] for i in contacts],
        "witness_plane": {"a": round(plane[0], 9), "b": round(plane[1], 9), "c": round(plane[2], 9)},
        "contact_detail": [
            {"foot": feet[i]["id"], "position": feet[i]["position"],
             "plane_height": round(plane_height(plane, positions[i]), 6),
             "accepted_band": [round(bands[i][0], 6), round(bands[i][1], 6)]}
            for i in contacts
        ],
        "windows": window_rows,
    }


def plan_seating(payload):
    """All genuinely standing seating arrangements, with and without the shim."""
    validated = validate_plan_input(payload)
    feet = validated["feet"]
    positions = [foot["position"] for foot in feet]
    work_area = validated["work_area"]
    windows = validated["windows"]
    shim = validated["shim"]

    variants = [(None, 0.0)]
    if shim is not None:
        variants.extend((foot_id, shim["thickness"]) for foot_id in shim["allowed_feet"])

    arrangements = []
    # Plan-level window verdict: union of every minimal feasible polytope,
    # so a window is guaranteed only when all explaining planes respect it.
    global_window = {window["id"]: {"window": window["id"], "position": window["position"],
                                    "limit": window["height_limit"], "highest": float("-inf"),
                                    "lowest": float("inf")}
                     for window in windows}
    for shim_foot_id, thickness in variants:
        bands = adjusted_bands(feet, shim_foot_id, thickness)
        minimal, maximal_poses = seating_families(bands, positions, work_area)
        feasible_sets = [contacts for contacts, _ in minimal]
        for window in windows:
            lowest, highest = _family_extrema(bands, positions, feasible_sets, window["position"])
            if feasible_sets:
                entry = global_window[window["id"]]
                entry["highest"] = max(entry["highest"], highest)
                entry["lowest"] = min(entry["lowest"], lowest)
        for contacts, plane in maximal_poses:
            arrangements.append(_arrangement(feet, bands, positions, work_area, windows,
                                             shim_foot_id, thickness, contacts, plane))

    window_summary = []
    for window in windows:
        entry = global_window[window["id"]]
        window_summary.append({
            "window": entry["window"], "position": entry["position"], "limit": entry["limit"],
            "min_plate_bottom": round(entry["lowest"], 6) if arrangements else None,
            "max_plate_bottom": round(entry["highest"], 6) if arrangements else None,
            "guaranteed_usable": bool(arrangements and entry["highest"] <= entry["limit"] + GEOMETRY_TOL),
        })

    arrangements.sort(key=lambda item: (item["shim_foot"] is not None,
                                        item["shim_foot"] or "", len(item["contact_feet"])))
    return {
        "title": "Rigid plate seating plan",
        "status": "standing" if arrangements else "no_standing_arrangement",
        "arrangement_count": len(arrangements),
        "arrangements": arrangements,
        "window_summary": window_summary,
        "feet": [{"id": foot["id"], "position": foot["position"],
                  "accepted_band": [round(foot["band"][0], 6), round(foot["band"][1], 6)]}
                 for foot in feet],
        "work_area": work_area,
        "windows": windows,
        "shim": shim,
        "reading_error": validated["reading_error"],
        "legend": "Each arrangement keeps the rigid plane below every foot's accepted top, rests on feet "
                  "whose convex hull contains the whole work area, and reports the worst-case window height. "
                  "window_summary takes the worst case over every plane that can explain the receipt.",
    }


def validate_selection(plan_report, selection):
    """Confirm a saved selection is one of the standing arrangements."""
    if not isinstance(selection, dict):
        raise InputError("The seating selection must be an object.")
    shim_foot = selection.get("shim_foot")
    contact_feet = sequence(selection.get("contact_feet"), "Selected contact feet", 3, MAX_FEET)
    kept = sequence(selection.get("kept_windows", []), "Kept windows", 1, MAX_WINDOWS)
    window_ids = {window["id"] for window in plan_report["windows"]}
    if any(not isinstance(item, str) or item not in window_ids for item in kept):
        raise InputError("A kept window is missing from the seating plan.")
    if shim_foot is not None and not isinstance(shim_foot, str):
        raise InputError("The shim foot must identify a support foot, or be null when no shim is used.")
    wanted = (shim_foot, tuple(sorted(contact_feet)))
    for arrangement in plan_report["arrangements"]:
        actual = (arrangement["shim_foot"], tuple(sorted(arrangement["contact_feet"])))
        if actual == wanted:
            return {"shim_foot": shim_foot, "contact_feet": list(contact_feet),
                    "kept_windows": list(kept), "arrangement": arrangement}
    raise InputError("The selected pose is not among the standing seating arrangements.")


# ---------------------------------------------------------------------------
# Part 2: repeat-loading verification
# ---------------------------------------------------------------------------

def _loading_bands(rows, feet, error, shim_foot_id, thickness):
    by_id = {}
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            raise InputError("Every repeat row needs its support foot identifier.")
        by_id[row["id"]] = reading_band(row, error)
    foot_ids = {foot["id"] for foot in feet}
    if set(by_id) != foot_ids:
        raise InputError("Each repeat photograph must carry exactly one row for every seating foot.")
    bands = []
    for foot in feet:
        low, high = by_id[foot["id"]]
        if foot["id"] == shim_foot_id:
            low += thickness
            high += thickness
        bands.append((low, high))
    return bands


def verify_repeat(plan_input, selection, payload):
    """Judge two repositioned loadings against every plane that explains them."""
    error = value_range(payload.get("reading_error", 0.0), "Instrument reading error", 0.0, 1000.0)
    swing = value_range(payload.get("swing_limit"), "Allowed reloading swing", 0.0, 100000.0)
    targets = [point(item, "Swing check point")
               for item in sequence(payload.get("check_points"), "Swing check points", 1, MAX_WORK_POINTS)]

    feet = plan_input["feet"]
    positions = [foot["position"] for foot in feet]
    work_area = plan_input["work_area"]
    windows = {window["id"]: window for window in plan_input["windows"]}
    shim = plan_input.get("shim")
    shim_foot_id = selection["shim_foot"]
    thickness = shim["thickness"] if shim is not None and shim_foot_id is not None else 0.0

    # Each loading contributes its feasible minimal contact sets; the union of
    # their polytopes is the whole family of planes that explain that receipt.
    families = []
    loading_band_rows = []
    for rows in sequence(payload.get("loadings"), "Repeat loading photographs", 2, 2):
        bands = _loading_bands(rows, feet, error, shim_foot_id, thickness)
        loading_band_rows.append(bands)
        minimal, _ = seating_families(bands, positions, work_area)
        families.append([contacts for contacts, _ in minimal])

    if any(not feasible for feasible in families):
        return {
            "title": "Receipt panel repeat verification", "status": "inconsistent",
            "reason": "At least one receipt cannot be explained by any rigid plane resting on the support feet.",
            "swing_checks": [], "window_checks": [],
            "legend": "The original readings contradict a rigid gauge plate; no pose can fit this receipt.",
        }

    swing_checks = []
    definite_fail = ambiguous = False
    loading_extrema = []
    for bands, feasible in zip(loading_band_rows, families, strict=True):
        loading_extrema.append([_family_extrema(bands, positions, feasible, target) for target in targets])

    for column, target in enumerate(targets):
        low_1, high_1 = loading_extrema[0][column]
        low_2, high_2 = loading_extrema[1][column]
        diff_low, diff_high = low_2 - high_1, high_2 - low_1
        if diff_low > swing + GEOMETRY_TOL or diff_high < -swing - GEOMETRY_TOL:
            verdict = "exceeded"
            definite_fail = True
        elif diff_low >= -swing - GEOMETRY_TOL and diff_high <= swing + GEOMETRY_TOL:
            verdict = "within"
        else:
            verdict = "indeterminate"
            ambiguous = True
        swing_checks.append({
            "position": list(target), "verdict": verdict, "swing_limit": swing,
            "loading_height_bands": [[round(low_1, 6), round(high_1, 6)],
                                     [round(low_2, 6), round(high_2, 6)]],
            "reloading_difference_band": [round(diff_low, 6), round(diff_high, 6)],
        })

    window_checks = []
    for window_id in selection["kept_windows"]:
        window = windows[window_id]
        per_loading = []
        for bands, feasible in zip(loading_band_rows, families, strict=True):
            lowest, highest = _family_extrema(bands, positions, feasible, window["position"])
            if lowest > window["height_limit"] + GEOMETRY_TOL:
                verdict = "violated"
            elif highest <= window["height_limit"] + GEOMETRY_TOL:
                verdict = "held"
            else:
                verdict = "indeterminate"
            per_loading.append({"verdict": verdict,
                                "height_band": [round(lowest, 6), round(highest, 6)]})
        if any(item["verdict"] == "violated" for item in per_loading):
            combined = "violated"
            definite_fail = True
        elif all(item["verdict"] == "held" for item in per_loading):
            combined = "held"
        else:
            combined = "indeterminate"
            ambiguous = True
        window_checks.append({"window": window_id, "position": window["position"],
                              "limit": window["height_limit"], "verdict": combined,
                              "per_loading": per_loading})

    if definite_fail:
        status, reason = "exceeded", "Every rigid plane explaining the receipts exceeds a swing or window limit."
    elif ambiguous:
        status, reason = "inconclusive", "Some admissible rigid planes satisfy the limits and others violate them; supplement the readings."
    else:
        status, reason = "verified", "Every rigid plane explaining both receipts keeps every check point within the swing and every kept window under its limit in both loadings."

    return {
        "title": "Receipt panel repeat verification", "status": status, "reason": reason,
        "swing_checks": swing_checks, "window_checks": window_checks,
        "shim_foot": shim_foot_id, "contact_feet": selection["contact_feet"],
        "legend": "The check quantifies over every plane consistent with the two original receipts; "
                  "the ordered seating pose is not used as a measured value.",
    }
