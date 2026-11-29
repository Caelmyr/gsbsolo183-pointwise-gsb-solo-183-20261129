"""Sliding-tile stage cabinet engine.

A stage cabinet ("slide board") has one seat per tile plus exactly one empty
seat.  Seats are joined by illuminated, bidirectional runs: parallel shunt
lanes between two inlets, a bridge joining the inlets, and optional side
sidings that may be open or closed.  Tiles may only be pushed one run at a
time into the single empty seat; the cover may never be lifted during a
performance.  Repair work may replace tiles directly after opening the cover,
but an inventory that only confirms the same tile set and one empty seat is
never accepted as evidence of a legal slide sequence.

The engine is deliberately independent of Flask and numpy so the physical
rules can be re-checked in isolation.
"""

from collections import Counter, deque
from dataclasses import dataclass, field

from .values import InputError, integer, mapping, sequence, text_value


# A nameplate cell that was not photographed stays unknown.
UNKNOWN = None
DARK = ""
MAX_SEATS = 40
MAX_SCENES = 24
MAX_SOLUTIONS = 6
# BFS state-space guard for one planning pass.
STATE_BUDGET = 250_000
PATH_BUDGET = 4_000


# ---------------------------------------------------------------------------
# Input normalisation and physical validation
# ---------------------------------------------------------------------------


def _seat_id(value, label):
    return text_value(value, label, 24)


def _code_cell(value, label):
    if value is UNKNOWN:
        return UNKNOWN
    if not isinstance(value, str):
        raise InputError(f"{label} must be a lit nameplate code, an empty dark mark or null for unknown.")
    value = value.strip()
    if len(value) > 24:
        raise InputError(f"{label} can contain at most 24 characters.")
    return value  # "" means a dark cell


def _read_seat(raw, index):
    data = mapping(raw, f"Seat {index + 1}")
    seat = _seat_id(data.get("seat"), f"Seat {index + 1} identifier")
    role = text_value(data.get("role", "lane"), f"Seat {seat} role", 24)
    if role not in ("inlet", "inner-end", "lane", "siding"):
        raise InputError(f"Seat {seat} role must be inlet, inner-end, lane or siding.")
    cells = data.get("plate")
    if cells is UNKNOWN:
        plate = []
    else:
        plate = [_code_cell(item, f"Seat {seat} nameplate cell") for item in sequence(cells, f"Seat {seat} nameplate", 0, 12)]
    return {"seat": seat, "role": role, "plate": plate}


def _read_run(raw, index, seats):
    data = mapping(raw, f"Run {index + 1}")
    ends = sequence(data.get("ends"), f"Run {index + 1} endpoints", 2, 2)
    a, b = _seat_id(ends[0], f"Run {index + 1} endpoint"), _seat_id(ends[1], f"Run {index + 1} endpoint")
    if a not in seats or b not in seats:
        raise InputError(f"Run {index + 1} joins seats that are not on the cabinet.")
    if a == b:
        raise InputError(f"Run {index + 1} cannot loop back to the same seat.")
    kind = text_value(data.get("kind", "lane"), f"Run {index + 1} kind", 16)
    if kind not in ("lane", "bridge", "siding"):
        raise InputError(f"Run {index + 1} kind must be lane, bridge or siding.")
    open_state = data.get("open", True)
    if not isinstance(open_state, bool):
        raise InputError(f"Run {index + 1} open state must be true or false.")
    return {"ends": [a, b], "kind": kind, "open": open_state}


def read_cabinet(payload):
    """Normalise and validate a physical cabinet card."""
    data = mapping(payload, "Cabinet card")
    title = text_value(data.get("title", ""), "Cabinet title", 100)
    seat_rows = sequence(data.get("seats"), "Cabinet seats", 2, MAX_SEATS)
    seats = [_read_seat(raw, index) for index, raw in enumerate(seat_rows)]
    ids = [seat["seat"] for seat in seats]
    if len(set(ids)) != len(ids):
        raise InputError("Every cabinet seat needs a unique identifier.")
    seat_set = set(ids)
    roles = Counter(seat["role"] for seat in seats)
    if roles["inlet"] != 2:
        raise InputError("The cabinet has exactly one inlet on each side (two inlets in total).")
    if roles["inner-end"] != 2:
        raise InputError("The cabinet has exactly one inner end on each side (two inner ends in total).")
    runs = [_read_run(raw, index, seat_set) for index, raw in enumerate(sequence(data.get("runs"), "Cabinet runs", 1, 80))]
    pairs = Counter(tuple(sorted(run["ends"])) for run in runs)
    if any(count > 1 for count in pairs.values()):
        raise InputError("Two seats cannot be joined by more than one run.")
    if sum(1 for run in runs if run["kind"] == "bridge") != 1:
        raise InputError("The two inlets are joined by exactly one bridge run.")
    adjacency = {seat: set() for seat in ids}
    for run in runs:
        if not run["open"]:
            continue
        a, b = run["ends"]
        adjacency[a].add(b)
        adjacency[b].add(a)
    # A seat parked behind a closed siding is temporarily unmovable, which is
    # allowed; every other seat must sit on a usable open run.
    siding_seats = {seat["seat"] for seat in seats if seat["role"] == "siding"}
    isolated = sorted(
        seat for seat, neighbours in adjacency.items()
        if not neighbours and seat not in siding_seats
    )
    if isolated:
        raise InputError("Seat " + isolated[0] + " has no open run; every active seat must be reachable on the cabinet.")
    closed_sidings = sorted(
        seat for seat, neighbours in adjacency.items() if not neighbours and seat in siding_seats
    )
    # The two inlets must be mutually reachable through the open network.
    inlets = sorted(seat["seat"] for seat in seats if seat["role"] == "inlet")
    seen = set()
    todo = deque([inlets[0]])
    while todo:
        current = todo.popleft()
        for neighbour in adjacency[current]:
            if neighbour not in seen:
                seen.add(neighbour)
                todo.append(neighbour)
    if inlets[1] not in seen:
        raise InputError("The two inlets are not connected through the open runs.")
    return {
        "title": title,
        "seats": seats,
        "runs": runs,
        "adjacency": {seat: sorted(neighbours) for seat, neighbours in adjacency.items()},
    }


def _read_facing(raw, index, seat_set, tile_set, label):
    data = mapping(raw, f"{label} {index + 1}")
    seat = _seat_id(data.get("seat"), f"{label} seat")
    if seat not in seat_set:
        raise InputError(f"{label} {index + 1} references a seat that is not on the cabinet.")
    tile = data.get("tile")
    if tile is not None and not isinstance(tile, str):
        raise InputError(f"{label} {index + 1} tile must be text or null for the empty seat.")
    if isinstance(tile, str):
        tile = tile.strip()
        if not tile or len(tile) > 40:
            raise InputError(f"{label} {index + 1} tile name must contain 1 to 40 characters.")
        if tile not in tile_set:
            raise InputError(f"{label} {index + 1} tile {tile} is not one of the cabinet's original tiles.")
    return {"seat": seat, "tile": tile}


def _read_layout(payload, cabinet, label, *, empty_required=True):
    data = mapping(payload, label)
    seat_set = {seat["seat"] for seat in cabinet["seats"]}
    tile_set = set(cabinet["tiles"])
    if isinstance(data.get("start"), dict):
        # Normalised form produced by read_order and persisted in the ledger.
        facing = dict(data["start"])
        if set(facing) != seat_set:
            raise InputError(f"{label} must list every cabinet seat exactly once.")
        empties = sorted(seat for seat, tile in facing.items() if tile is None)
    else:
        rows = sequence(data.get("facing"), label, len(seat_set), len(seat_set))
        facings = [_read_facing(raw, index, seat_set, tile_set, label) for index, raw in enumerate(rows)]
        if len({row["seat"] for row in facings}) != len(facings):
            raise InputError(f"{label} lists a seat more than once.")
        facing = {row["seat"]: row["tile"] for row in facings}
        empties = sorted(seat for seat, tile in facing.items() if tile is None)
    if len(empties) != 1:
        raise InputError(f"{label} must contain exactly one empty seat.")
    occupied = [tile for tile in facing.values() if tile is not None]
    if Counter(occupied) != Counter(cabinet["tiles"]):
        raise InputError(f"{label} must use exactly the original tile set with no duplicates.")
    if empty_required:
        expected = cabinet.get("start_empty")
        if expected and empties[0] != expected:
            raise InputError(f"{label} leaves the empty seat at {empties[0]} but the original order parks it at {expected}.")
    return facing, empties[0]


def read_scenes(payload, cabinet):
    data = mapping(payload, "Scene list")
    raw_scenes = sequence(data.get("scenes"), "Scene list", 1, MAX_SCENES)
    seat_set = {seat["seat"] for seat in cabinet["seats"]}
    tile_set = set(cabinet["tiles"])
    scenes = []
    names = set()
    for index, raw in enumerate(raw_scenes):
        item = mapping(raw, f"Scene {index + 1}")
        name = text_value(item.get("name", f"Scene {index + 1}"), f"Scene {index + 1} name", 60)
        if name in names:
            raise InputError(f"Scene name {name} is repeated.")
        names.add(name)
        wants = sequence(item.get("wants"), f"Scene {name} requirements", 1, len(seat_set))
        requirements = []
        wanted_seats = set()
        for req in wants:
            detail = mapping(req, f"Scene {name} requirement")
            seat = _seat_id(detail.get("seat"), f"Scene {name} seat")
            tile = text_value(detail.get("tile"), f"Scene {name} tile", 40)
            if seat not in seat_set:
                raise InputError(f"Scene {name} references unknown seat {seat}.")
            if tile not in tile_set:
                raise InputError(f"Scene {name} requires tile {tile} which is not in the original tile set.")
            if seat in wanted_seats:
                raise InputError(f"Scene {name} names seat {seat} more than once.")
            wanted_seats.add(seat)
            requirements.append({"seat": seat, "tile": tile})
        # A single seat cannot show two tiles, so internally contradictory scenes fail outright.
        by_seat = {}
        for req in requirements:
            if req["seat"] in by_seat and by_seat[req["seat"]] != req["tile"]:
                raise InputError(f"Scene {name} asks seat {req['seat']} to show two different tiles.")
            by_seat[req["seat"]] = req["tile"]
        scenes.append({"name": name, "wants": requirements})
    return scenes


def read_order(payload, cabinet):
    """Validate an original work order: tile set, starting facing and scene list."""
    data = mapping(payload, "Work order")
    tiles = sequence(data.get("tiles"), "Original tile set", 1, MAX_SEATS - 1)
    clean_tiles = []
    for tile in tiles:
        if not isinstance(tile, str) or not tile.strip() or len(tile.strip()) > 40:
            raise InputError("Every original tile needs a 1-40 character name.")
        clean_tiles.append(tile.strip())
    if len(set(clean_tiles)) != len(clean_tiles):
        raise InputError("The original tile set cannot contain duplicates.")
    if len(clean_tiles) != len(cabinet["seats"]) - 1:
        raise InputError("A cabinet with N seats holds N-1 tiles and exactly one empty seat.")
    order = dict(cabinet)
    order["tiles"] = clean_tiles
    start, empty = _read_layout(data, order, "Starting facing", empty_required=False)
    order["start_empty"] = empty
    order["start"] = start
    order["scenes"] = read_scenes(data, order)
    return order


# ---------------------------------------------------------------------------
# Physical explanations of photographed nameplates
# ---------------------------------------------------------------------------


def explain_cards(cabinet, tiles, cards):
    """Find physical seat arrangements that explain every photographed reading.

    Each card carries the original tile identity claimed by the photograph, an
    observed seat nameplate (lit cells, dark cells and unknown cells) and an
    observed gate-lamp position.  A nameplate only lights its own digit, the
    empty seat is fully dark, and unphotographed cells stay unknown.
    """
    card_rows = sequence(cards, "Photographed card readings", 1, MAX_SEATS)
    seat_index = {seat["seat"]: seat for seat in cabinet["seats"]}
    tile_set = set(tiles)
    parsed = []
    observed_seats = set()
    for index, raw in enumerate(card_rows):
        item = mapping(raw, f"Card reading {index + 1}")
        tile = text_value(item.get("tile"), f"Card reading {index + 1} tile", 40)
        seat = item.get("seat")
        if seat is not None:
            seat = _seat_id(seat, f"Card reading {index + 1} observed seat")
            if seat not in seat_index:
                raise InputError(f"Card reading {index + 1} names an unknown seat {seat}.")
        lamp = item.get("lamp_seat")
        if lamp is not None:
            lamp = _seat_id(lamp, f"Card reading {index + 1} gate lamp position")
            if lamp not in seat_index:
                raise InputError(f"Card reading {index + 1} gate lamp seat {lamp} is not on the cabinet.")
            # The gate lamp has a fixed home position on the cabinet: a lamp seen
            # at seat X is direct evidence that the photographed card sits at X.
            if seat is None:
                seat = lamp
            elif seat != lamp:
                raise InputError(
                    f"Card reading {index + 1}: the gate lamp home position {lamp} "
                    f"disagrees with the observed seat {seat}."
                )
        if seat is not None and seat in observed_seats:
            raise InputError(f"Seat {seat} appears on more than one photographed card.")
        if seat is not None:
            observed_seats.add(seat)
        plate = item.get("plate")
        cells = [] if plate is UNKNOWN else [
            _code_cell(value, f"Card reading {index + 1} nameplate cell")
            for value in sequence(plate, f"Card reading {index + 1} nameplate", 0, 12)
        ]
        parsed.append({"tile": tile, "seat": seat, "lamp_seat": lamp, "plate": cells})

    tile_names = [card["tile"] for card in parsed]
    counts = Counter(tile_names)
    duplicate_tiles = sorted(name for name, count in counts.items() if count > 1)
    if duplicate_tiles:
        return {"verdict": "photo-conflict", "reason": f"Tile {duplicate_tiles[0]} appears on more than one photographed card; one physical tile set cannot explain these readings.", "arrangements": []}
    unknown_tiles = sorted(name for name in tile_names if name not in tile_set)
    if unknown_tiles:
        return {"verdict": "photo-conflict", "reason": f"Photographed tile {unknown_tiles[0]} is not part of the cabinet's original tile set.", "arrangements": []}
    if len(parsed) > len(cabinet["seats"]):
        return {"verdict": "photo-conflict", "reason": "There are more photographed cards than cabinet seats.", "arrangements": []}

    def plate_matches(seat_name, observed):
        if not observed:
            return True
        seat = seat_index[seat_name]
        expected = seat["plate"]
        if len(observed) != len(expected):
            return False
        for actual, wanted in zip(expected, observed, strict=True):
            if wanted is UNKNOWN:
                continue
            if actual != wanted:
                return False
        return True

    # Backtracking assignment of photographed tiles to the seats they can explain.
    free_seats = [seat["seat"] for seat in cabinet["seats"]]
    assignments = {}
    solutions = []

    def place(position):
        if position == len(parsed):
            solutions.append(dict(assignments))
            return
        card = parsed[position]
        candidates = [card["seat"]] if card["seat"] else free_seats
        for seat in candidates:
            if seat in assignments.values():
                continue
            if not plate_matches(seat, card["plate"]):
                continue
            assignments[card["tile"]] = seat
            place(position + 1)
            del assignments[card["tile"]]
            if len(solutions) >= 24:
                return

    place(0)
    if not solutions:
        return {"verdict": "rejected", "reason": "No physical seat arrangement reproduces every photographed nameplate and gate-lamp reading.", "arrangements": []}

    # The empty seat is fully dark: a photographed all-dark card, a gate lamp or
    # a directly observed seat can pin down where the single empty seat is.
    dark_cards = [card for card in parsed if card["plate"] and all(cell == DARK for cell in card["plate"])]
    arrangements = []
    empties_seen = set()
    for mapping_ in solutions:
        occupied_seats = set(mapping_.values())
        empty_options = [seat for seat in free_seats if seat not in occupied_seats]
        if dark_cards:
            dark_seats = {mapping_[card["tile"]] for card in dark_cards}
            empty_options = [seat for seat in empty_options if seat in dark_seats]
        for empty in empty_options:
            empties_seen.add(empty)
            facing = {seat: None for seat in free_seats}
            for tile, seat in mapping_.items():
                facing[seat] = tile
            arrangements.append({"facing": facing, "empty": empty})
    # Deduplicate arrangements.
    unique = {}
    for arrangement in arrangements:
        key = tuple(sorted(arrangement["facing"].items())) + (("__empty__", arrangement["empty"]),)
        unique[key] = arrangement
    arrangements = list(unique.values())[:12]
    if not arrangements:
        return {"verdict": "rejected", "reason": "The nameplates can be matched, but no arrangement respects the photographed dark empty seat.", "arrangements": [], "empty_fixed": False}
    # The empty seat is fixed only when the photographs pin it to a single seat.
    empty_fixed = len(empties_seen) == 1
    return {
        "verdict": "explained",
        "reason": f"{len(arrangements)} physical arrangement(s) explain all photographed readings.",
        "arrangements": arrangements,
        "empty_fixed": empty_fixed,
    }


def outcome_explains_cards(cabinet, tiles, facing, empty, cards):
    """Check one concrete facing against independently photographed readings.

    A card is explained when its observed seat (directly named or fixed by the
    gate-lamp home position) carries the same tile, and every photographed
    nameplate cell agrees with that seat's plate.  Unknown cells are unconstrained.
    """
    seat_index = {seat["seat"]: seat for seat in cabinet["seats"]}
    tile_set = set(tiles)
    if Counter(tile for tile in facing.values() if tile is not None) != Counter(tiles):
        return False, "The outcome does not hold the original tile set."
    if sum(1 for tile in facing.values() if tile is None) != 1 or facing.get(empty) is not None:
        return False, "The outcome does not have exactly one empty seat."
    for index, raw in enumerate(sequence(cards, "Photographed card readings", 1, MAX_SEATS)):
        item = mapping(raw, f"Card reading {index + 1}")
        tile = text_value(item.get("tile"), f"Card reading {index + 1} tile", 40)
        if tile not in tile_set:
            return False, f"Photographed tile {tile} is outside the original tile set."
        seat = item.get("seat")
        lamp = item.get("lamp_seat")
        if lamp is not None:
            lamp = _seat_id(lamp, f"Card reading {index + 1} gate lamp position")
            if lamp not in seat_index:
                return False, f"Gate lamp seat {lamp} is not on the cabinet."
            seat = lamp if seat is None else seat
            if seat != lamp:
                return False, f"Card {index + 1} gate lamp disagrees with its observed seat."
        observed_plate = item.get("plate")
        cells = [] if observed_plate is UNKNOWN else [
            _code_cell(value, f"Card reading {index + 1} nameplate cell")
            for value in sequence(observed_plate, f"Card reading {index + 1} nameplate", 0, 12)
        ]
        if seat is not None:
            seat = _seat_id(seat, f"Card reading {index + 1} observed seat")
            if seat not in seat_index:
                return False, f"Card {index + 1} names an unknown seat."
            if facing.get(seat) != tile:
                return False, f"Card {index + 1} expects tile {tile} at {seat} but the outcome places {facing.get(seat)} there."
            expected = seat_index[seat]["plate"]
            if cells and (len(cells) != len(expected) or
                          any(wanted is not UNKNOWN and wanted != actual for actual, wanted in zip(expected, cells, strict=True))):
                return False, f"Card {index + 1} nameplate reading does not match seat {seat}."
        else:
            # No seat fixed: the tile must simply exist somewhere with a matching
            # nameplate, otherwise the photographed code cannot be explained.
            if cells:
                homes = [name for name in seat_index if _plate_equal(seat_index[name]["plate"], cells)]
                if not any(facing.get(name) == tile for name in homes):
                    return False, f"Card {index + 1} nameplate cannot be placed for tile {tile}."
    return True, "The replayed outcome explains every photographed reading."


def _plate_equal(expected, observed):
    return len(expected) == len(observed) and all(
        wanted is UNKNOWN or wanted == actual for actual, wanted in zip(expected, observed, strict=True)
    )


# ---------------------------------------------------------------------------
# Sliding mechanics and planning
# ---------------------------------------------------------------------------


def state_key(facing):
    """Canonical state signature that also records where the empty seat sits."""
    return tuple((seat, facing[seat]) for seat in sorted(facing))


def apply_move(facing, empty, tile, target):
    """Return a new facing after pushing ``tile`` from ``target`` into ``empty``."""
    if facing.get(target) != tile:
        raise InputError("That tile is not parked at the claimed seat.")
    if facing.get(empty) is not None:
        raise InputError("A tile can only slide into the empty seat.")
    updated = dict(facing)
    updated[empty] = tile
    updated[target] = None
    return updated, target


def legal_moves(cabinet, facing, empty):
    for neighbour in cabinet["adjacency"][empty]:
        tile = facing[neighbour]
        if tile is not None:
            yield {"tile": tile, "from": neighbour, "to": empty}


def replay(cabinet, start_facing, start_empty, moves):
    """Replay a claimed push sequence and confirm every step is a legal slide."""
    facing = dict(start_facing)
    empty = start_empty
    steps = []
    for index, raw in enumerate(sequence(moves, "Push sequence", 0, PATH_BUDGET)):
        item = mapping(raw, f"Push {index + 1}")
        tile = text_value(item.get("tile"), f"Push {index + 1} tile", 40)
        origin = _seat_id(item.get("from"), f"Push {index + 1} origin seat")
        destination = _seat_id(item.get("to"), f"Push {index + 1} destination seat")
        if destination != empty:
            raise InputError(f"Push {index + 1} does not end in the current empty seat {empty}.")
        if origin not in cabinet["adjacency"][empty]:
            raise InputError(f"Push {index + 1} uses a run that is not open between {origin} and {empty}.")
        if facing.get(origin) != tile:
            raise InputError(f"Push {index + 1}: tile {tile} is not at seat {origin}.")
        facing, empty = apply_move(facing, empty, tile, origin)
        steps.append({"step": index + 1, "tile": tile, "from": origin, "to": destination, "empty": empty})
    return facing, empty, steps


def scene_status(scene, facing):
    missing = [req for req in scene["wants"] if facing.get(req["seat"]) != req["tile"]]
    return {"name": scene["name"], "complete": not missing, "missing": missing}


def _score(arrangement_key, scenes):
    facing = dict(arrangement_key)
    completed = sum(1 for scene in scenes if all(facing.get(req["seat"]) == req["tile"] for req in scene["wants"]))
    return completed


def plan_performances(cabinet, order, *, budget=STATE_BUDGET, max_solutions=MAX_SOLUTIONS):
    """Breadth-first search for performances that return the empty seat home.

    States are ranked by the number of fully completed scenes, then by push
    count, so the caller can offer several equally complete but distinct
    performances.
    """
    start = order["start"]
    home_empty = order["start_empty"]
    scenes = order["scenes"]
    start_key = state_key(start)
    parents = {start_key: (None, None)}
    frontier = deque([(dict(start), home_empty)])
    best = []
    seen_states = 1
    while frontier and seen_states <= budget:
        facing, empty = frontier.popleft()
        key = state_key(facing)
        if empty == home_empty:
            completed = _score(key, scenes)
            best.append((completed, key, facing))
        for move in legal_moves(cabinet, facing, empty):
            updated, new_empty = apply_move(facing, empty, move["tile"], move["from"])
            updated_key = state_key(updated)
            if updated_key in parents:
                continue
            parents[updated_key] = (key, move)
            frontier.append((updated, new_empty))
            seen_states += 1
    if not best:
        return {"exhausted": seen_states > budget, "solutions": [], "states_visited": seen_states}

    def path_length(key):
        length = 0
        current = key
        while parents[current][0] is not None:
            length += 1
            current = parents[current][0]
        return length

    def reconstruct(key):
        moves = []
        current = key
        while parents[current][0] is not None:
            parent, move = parents[current]
            moves.append(move)
            current = parent
        moves.reverse()
        return moves

    # Keep the strongest scenes first, shortest performances second, distinct
    # scene sets third so the user can switch between different bills.
    decorated = []
    for completed, key, facing in best:
        moves = reconstruct(key)
        scene_set = tuple(sorted(
            scene["name"] for scene in scenes
            if all(facing.get(req["seat"]) == req["tile"] for req in scene["wants"])
        ))
        decorated.append((completed, -len(moves), scene_set, key, facing, moves))
    decorated.sort(key=lambda item: (-item[0], item[1], item[2]))
    chosen = []
    used_scene_sets = set()
    # First take one performance per distinct scene bill, then fill remaining slots.
    for completed, neg_length, scene_set, key, facing, moves in decorated:
        if scene_set not in used_scene_sets:
            chosen.append((facing, moves, completed, scene_set))
            used_scene_sets.add(scene_set)
        if len(chosen) >= max_solutions:
            break
    for completed, neg_length, scene_set, key, facing, moves in decorated:
        if len(chosen) >= max_solutions:
            break
        if not any(existing[1] == moves for existing in chosen):
            chosen.append((facing, moves, completed, scene_set))
    solutions = []
    for facing, moves, completed, scene_set in chosen:
        solutions.append({
            "moves": moves,
            "move_count": len(moves),
            "final_facing": [{"seat": seat, "tile": facing[seat]} for seat in sorted(facing)],
            "empty_returns": _empty_of(facing) == home_empty,
            "scenes": [scene_status(scene, facing) for scene in scenes],
            "completed_scenes": list(scene_set),
            "completed_count": completed,
        })
    return {"exhausted": seen_states > budget, "solutions": solutions, "states_visited": seen_states,
            "maximum_completed": max(item[2] for item in chosen)}


def _empty_of(facing):
    empties = [seat for seat, tile in facing.items() if tile is None]
    return empties[0] if empties else None


def verify_performance(cabinet, order, claimed_facing, claimed_empty, moves):
    """Full three-stage verification of a saved or repaired performance.

    1. the photographed readings must admit a physical explanation;
    2. the claimed layout must be reachable from the original starting facing
       by legal pushes along open runs, with the empty seat returning home;
    3. the final layout must deliver every scene promised by the work order.
    """
    facing, empty, steps = replay(cabinet, order["start"], order["start_empty"], moves)
    reachable = state_key(facing) == state_key(claimed_facing) and empty == claimed_empty
    legal = reachable and empty == order["start_empty"]
    scene_results = [scene_status(scene, facing) for scene in order["scenes"]]
    delivered = all(result["complete"] for result in scene_results)
    return {
        "legal": legal,
        "reachable": reachable,
        "empty_returned": empty == order["start_empty"],
        "final_empty": empty,
        "steps": steps,
        "scenes": scene_results,
        "promises_kept": delivered,
    }


def validate_inventory(tiles, facing, empty):
    """An inventory only confirms the same tile set and one empty seat.

    It is recorded as an inventory check, never as proof of a legal slide.
    """
    held = sorted(tile for tile in facing.values() if tile is not None)
    same_set = Counter(held) == Counter(tiles)
    single_empty = sum(1 for tile in facing.values() if tile is None) == 1
    return {"same_tile_set": same_set, "single_empty_seat": single_empty and empty in facing,
            "legal_slide_evidence": False,
            "note": "Inventory confirms the original pieces only; cover-open replacement is not a legal push sequence."}
