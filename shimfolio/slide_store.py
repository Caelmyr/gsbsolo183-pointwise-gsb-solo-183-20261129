"""Persistence for repeatable sliding-tile stage work orders and repair intake.

The slide ledger keeps its own tables and never alters the original capture,
result and review records, so old paper measurements and archived findings
remain untouched.
"""

from contextlib import closing
from uuid import uuid4

from .store import hash_data, json_text
from .values import InputError, now_iso, record_id, text_value


SLIDE_SCHEMA = """
CREATE TABLE IF NOT EXISTS slide_cabinet(
  id TEXT PRIMARY KEY,
  workspace_id TEXT NOT NULL REFERENCES workspace(id),
  title TEXT NOT NULL,
  spec TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS slide_cabinets_by_workspace ON slide_cabinet(workspace_id);
CREATE TABLE IF NOT EXISTS slide_order(
  id TEXT PRIMARY KEY,
  cabinet_id TEXT NOT NULL REFERENCES slide_cabinet(id),
  workspace_id TEXT NOT NULL REFERENCES workspace(id),
  label TEXT NOT NULL,
  spec TEXT NOT NULL,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS slide_orders_by_cabinet ON slide_order(cabinet_id);
CREATE TABLE IF NOT EXISTS slide_finding(
  id TEXT PRIMARY KEY,
  order_id TEXT NOT NULL REFERENCES slide_order(id),
  workspace_id TEXT NOT NULL REFERENCES workspace(id),
  label TEXT NOT NULL,
  moves TEXT NOT NULL,
  final_facing TEXT NOT NULL,
  final_empty TEXT NOT NULL,
  promises TEXT NOT NULL,
  report TEXT NOT NULL,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS slide_findings_by_order ON slide_finding(order_id);
CREATE TABLE IF NOT EXISTS slide_repair(
  id TEXT PRIMARY KEY,
  order_id TEXT NOT NULL REFERENCES slide_order(id),
  workspace_id TEXT NOT NULL REFERENCES workspace(id),
  label TEXT NOT NULL,
  cards TEXT NOT NULL,
  explanation TEXT NOT NULL,
  inventory TEXT,
  verification TEXT,
  status TEXT NOT NULL,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS slide_repairs_by_order ON slide_repair(order_id);
"""

ORDER_LIMIT = 40
FINDING_LIMIT = 60
REPAIR_LIMIT = 60
CABINET_LIMIT = 24


class SlideStore:
    def __init__(self, store):
        self.store = store
        with closing(store.connect()) as conn:
            conn.executescript(SLIDE_SCHEMA)

    # -- cabinets -----------------------------------------------------------

    def create_cabinet(self, workspace_id, spec):
        workspace = self.store.find_workspace(record_id(workspace_id, "survey"))
        title = text_value(spec.get("title", ""), "Cabinet title", 100)
        identity = uuid4().hex
        stamp = now_iso()
        with self.store.transaction() as conn:
            count = conn.execute("SELECT count(*) FROM slide_cabinet WHERE workspace_id=?", (workspace["id"],)).fetchone()[0]
            if count >= CABINET_LIMIT:
                raise InputError("This survey has reached its slide cabinet limit.")
            conn.execute(
                "INSERT INTO slide_cabinet VALUES (?,?,?,?,?,?)",
                (identity, workspace["id"], title, json_text(spec), stamp, stamp),
            )
        return self.read_cabinet(identity)

    def list_cabinets(self, workspace_id):
        workspace = self.store.find_workspace(record_id(workspace_id, "survey"))
        with closing(self.store.connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM slide_cabinet WHERE workspace_id=? ORDER BY created_at,id", (workspace["id"],)
            ).fetchall()
        return [self._cabinet_public(row) for row in rows]

    def read_cabinet(self, cabinet_id):
        key = record_id(cabinet_id, "slide cabinet")
        with closing(self.store.connect()) as conn:
            row = conn.execute("SELECT * FROM slide_cabinet WHERE id=?", (key,)).fetchone()
        if row is None:
            raise InputError("The slide cabinet no longer exists.")
        return self._cabinet_public(row)

    def find_cabinet_row(self, cabinet_id):
        key = record_id(cabinet_id, "slide cabinet")
        with closing(self.store.connect()) as conn:
            row = conn.execute("SELECT * FROM slide_cabinet WHERE id=?", (key,)).fetchone()
        if row is None:
            raise InputError("The slide cabinet no longer exists.")
        return row

    @staticmethod
    def _cabinet_public(row):
        return {
            "id": row["id"], "workspace_id": row["workspace_id"], "title": row["title"],
            "spec": __import__("json").loads(row["spec"]),
            "created_at": row["created_at"], "updated_at": row["updated_at"],
        }

    # -- work orders --------------------------------------------------------

    def create_order(self, workspace_id, cabinet_id, label, spec):
        workspace = self.store.find_workspace(record_id(workspace_id, "survey"))
        cabinet = self.find_cabinet_row(cabinet_id)
        if cabinet["workspace_id"] != workspace["id"]:
            raise InputError("The cabinet belongs to another survey.")
        label = text_value(label, "Work order label", 100)
        identity = uuid4().hex
        stamp = now_iso()
        with self.store.transaction() as conn:
            count = conn.execute("SELECT count(*) FROM slide_order WHERE cabinet_id=?", (cabinet["id"],)).fetchone()[0]
            if count >= ORDER_LIMIT:
                raise InputError("This cabinet has reached its work order limit.")
            conn.execute(
                "INSERT INTO slide_order VALUES (?,?,?,?,?,?,?)",
                (identity, cabinet["id"], workspace["id"], label, json_text(spec), stamp, stamp),
            )
        return self.read_order(identity)

    def list_orders(self, workspace_id, cabinet_id=None):
        workspace = self.store.find_workspace(record_id(workspace_id, "survey"))
        query = "SELECT * FROM slide_order WHERE workspace_id=?"
        args = [workspace["id"]]
        if cabinet_id:
            cabinet = self.find_cabinet_row(cabinet_id)
            query += " AND cabinet_id=?"
            args.append(cabinet["id"])
        query += " ORDER BY created_at,id"
        with closing(self.store.connect()) as conn:
            rows = conn.execute(query, args).fetchall()
        return [self._order_public(row) for row in rows]

    def find_order_row(self, order_id):
        key = record_id(order_id, "slide order")
        with closing(self.store.connect()) as conn:
            row = conn.execute("SELECT * FROM slide_order WHERE id=?", (key,)).fetchone()
        if row is None:
            raise InputError("The slide work order no longer exists.")
        return row

    def read_order(self, order_id):
        return self._order_public(self.find_order_row(order_id))

    @staticmethod
    def _order_public(row):
        import json
        return {
            "id": row["id"], "cabinet_id": row["cabinet_id"], "workspace_id": row["workspace_id"],
            "label": row["label"], "spec": json.loads(row["spec"]),
            "created_at": row["created_at"], "updated_at": row["updated_at"],
        }

    # -- saved findings -----------------------------------------------------

    def save_finding(self, order_id, label, moves, final_facing, final_empty, promises, report):
        order = self.find_order_row(order_id)
        label = text_value(label, "Finding label", 120)
        identity = uuid4().hex
        stamp = now_iso()
        status = report.get("verdict", "pending")
        with self.store.transaction() as conn:
            count = conn.execute("SELECT count(*) FROM slide_finding WHERE order_id=?", (order["id"],)).fetchone()[0]
            if count >= FINDING_LIMIT:
                raise InputError("This work order has reached its saved finding limit.")
            conn.execute(
                "INSERT INTO slide_finding VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (identity, order["id"], order["workspace_id"], label, json_text(moves),
                 json_text(final_facing), final_empty, json_text(promises), json_text(report), status, stamp),
            )
        return self.read_finding(identity)

    def list_findings(self, order_id):
        order = self.find_order_row(order_id)
        with closing(self.store.connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM slide_finding WHERE order_id=? ORDER BY created_at,id", (order["id"],)
            ).fetchall()
        return [self._finding_public(row) for row in rows]

    def find_finding_row(self, finding_id):
        key = record_id(finding_id, "slide finding")
        with closing(self.store.connect()) as conn:
            row = conn.execute("SELECT * FROM slide_finding WHERE id=?", (key,)).fetchone()
        if row is None:
            raise InputError("The saved slide finding no longer exists.")
        return row

    def read_finding(self, finding_id):
        return self._finding_public(self.find_finding_row(finding_id))

    def update_finding_verdict(self, finding_id, report, status):
        finding = self.find_finding_row(finding_id)
        with self.store.transaction() as conn:
            conn.execute(
                "UPDATE slide_finding SET report=?,status=? WHERE id=?",
                (json_text(report), status, finding["id"]),
            )
        return self.read_finding(finding["id"])

    @staticmethod
    def _finding_public(row):
        import json
        return {
            "id": row["id"], "order_id": row["order_id"], "workspace_id": row["workspace_id"],
            "label": row["label"], "moves": json.loads(row["moves"]),
            "final_facing": json.loads(row["final_facing"]), "final_empty": row["final_empty"],
            "promises": json.loads(row["promises"]), "report": json.loads(row["report"]),
            "status": row["status"], "created_at": row["created_at"],
        }

    # -- repair intake ------------------------------------------------------

    def save_repair(self, order_id, label, cards, explanation, inventory, verification, status):
        order = self.find_order_row(order_id)
        label = text_value(label, "Repair label", 120)
        identity = uuid4().hex
        stamp = now_iso()
        with self.store.transaction() as conn:
            count = conn.execute("SELECT count(*) FROM slide_repair WHERE order_id=?", (order["id"],)).fetchone()[0]
            if count >= REPAIR_LIMIT:
                raise InputError("This work order has reached its repair intake limit.")
            conn.execute(
                "INSERT INTO slide_repair VALUES (?,?,?,?,?,?,?,?,?,?)",
                (identity, order["id"], order["workspace_id"], label, json_text(cards),
                 json_text(explanation), json_text(inventory) if inventory is not None else None,
                 json_text(verification) if verification is not None else None, status, stamp),
            )
        return self.read_repair(identity)

    def list_repairs(self, order_id):
        order = self.find_order_row(order_id)
        with closing(self.store.connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM slide_repair WHERE order_id=? ORDER BY created_at,id", (order["id"],)
            ).fetchall()
        return [self._repair_public(row) for row in rows]

    def find_repair_row(self, repair_id):
        key = record_id(repair_id, "slide repair")
        with closing(self.store.connect()) as conn:
            row = conn.execute("SELECT * FROM slide_repair WHERE id=?", (key,)).fetchone()
        if row is None:
            raise InputError("The repair intake no longer exists.")
        return row

    def read_repair(self, repair_id):
        return self._repair_public(self.find_repair_row(repair_id))

    def update_repair_verdict(self, repair_id, verification, status):
        row = self.find_repair_row(repair_id)
        with self.store.transaction() as conn:
            conn.execute(
                "UPDATE slide_repair SET verification=?,status=? WHERE id=?",
                (json_text(verification), status, row["id"]),
            )
        return self.read_repair(row["id"])

    @staticmethod
    def _repair_public(row):
        import json
        return {
            "id": row["id"], "order_id": row["order_id"], "workspace_id": row["workspace_id"],
            "label": row["label"], "cards": json.loads(row["cards"]),
            "explanation": json.loads(row["explanation"]),
            "inventory": json.loads(row["inventory"]) if row["inventory"] is not None else None,
            "verification": json.loads(row["verification"]) if row["verification"] is not None else None,
            "status": row["status"], "created_at": row["created_at"],
        }
