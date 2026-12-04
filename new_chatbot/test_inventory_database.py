"""PostgreSQL integration checks; only run with explicit TEST_DATABASE_URL.

The suite snapshots and restores the exercise's mutable inventory tables in the
selected Supabase project. Do not use the Gradio app while this suite is running.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
import unittest
from decimal import Decimal

try:
    import psycopg
    from psycopg.rows import dict_row
    from psycopg.types.json import Jsonb
except ImportError:  # pragma: no cover - optional integration dependency
    psycopg = None
    dict_row = None
    Jsonb = None


TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")


@unittest.skipUnless(TEST_DATABASE_URL and psycopg, "requires explicit TEST_DATABASE_URL and psycopg")
class InventoryDatabaseTests(unittest.TestCase):
    SNAPSHOT_COLUMNS = {
        "demo_state": ("singleton", "run_id", "scenario_key", "simulated_date", "deadline", "currency", "budget_limit"),
        "stock": ("run_id", "sku", "on_hand_units", "safety_stock_units"),
        "sales_history": ("run_id", "sale_id", "sku", "sale_date", "units", "unmet_units", "annotation"),
        "supplier_messages": ("run_id", "message_id", "scenario_key", "supplier_id", "subject", "body", "message_date"),
        "purchase_orders": ("run_id", "order_id", "supplier_id", "status", "idempotency_key", "request_payload", "created_on", "due_on", "sent_on", "received_on", "cancelled_on", "cancellation_reason", "merchandise_total", "order_fee", "shipping_fee"),
        "po_lines": ("run_id", "order_id", "sku", "quantity", "unit_price"),
        "agent_decisions": ("run_id", "decision_id", "scenario_key", "action", "rationale", "evidence", "created_at"),
    }
    JSONB_COLUMNS = {"purchase_orders": {"request_payload"}, "agent_decisions": {"evidence"}}

    @classmethod
    def setUpClass(cls):
        # Fail closed if this is not a database initialized with our fixtures.
        cls._snapshot = {}
        with psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row) as conn:
            row = conn.execute("""
                select to_regclass('inventory.demo_state'),
                       to_regclass('inventory.purchase_orders'),
                       to_regclass('inventory_checkpoints.checkpoints'),
                       count(*),
                       (select count(*) from information_schema.columns
                         where table_schema='inventory' and table_name='sales_history'
                           and column_name='unmet_units')
                  from inventory.products
            """).fetchone()
            if tuple(row.values()) != ("inventory.demo_state", "inventory.purchase_orders",
                                       "inventory_checkpoints.checkpoints", 12, 1):
                raise RuntimeError("TEST_DATABASE_URL is not the initialized stage-2 inventory database")
            for table, columns in cls.SNAPSHOT_COLUMNS.items():
                cls._snapshot[table] = [dict(record) for record in conn.execute(
                    f"select {', '.join(columns)} from inventory.{table}"
                ).fetchall()]

    @classmethod
    def tearDownClass(cls):
        if not getattr(cls, "_snapshot", None):
            return
        with psycopg.connect(TEST_DATABASE_URL) as conn:
            # Clear test writes in FK order, then restore the saved demo data in
            # one transaction so a failed restore rolls back as a unit.
            for table in ("po_lines", "purchase_orders", "agent_decisions", "stock",
                          "sales_history", "supplier_messages", "demo_state"):
                conn.execute(f"delete from inventory.{table}")
            for table in ("demo_state", "stock", "sales_history", "supplier_messages",
                          "purchase_orders", "po_lines", "agent_decisions"):
                columns = cls.SNAPSHOT_COLUMNS[table]
                names = ", ".join(columns)
                placeholders = ", ".join(
                    "%s::jsonb" if column in cls.JSONB_COLUMNS.get(table, set()) else "%s"
                    for column in columns
                )
                rows = cls._snapshot[table]
                if rows:
                    values = [tuple(
                        Jsonb(row[column]) if column in cls.JSONB_COLUMNS.get(table, set()) else row[column]
                        for column in columns
                    ) for row in rows]
                    conn.cursor().executemany(
                        f"insert into inventory.{table} ({names}) values ({placeholders})", values
                    )

    def setUp(self):
        with psycopg.connect(TEST_DATABASE_URL) as conn:
            conn.execute("select inventory.reset_demo('budget')")

    @staticmethod
    def _create(conn, supplier: str, key: str, lines: list[dict]):
        return conn.execute(
            "select inventory.create_purchase_order(%s, %s, %s::jsonb)",
            (supplier, key, json.dumps(lines)),
        ).fetchone()[0]

    def test_invalid_quantities_packs_and_caps_rollback(self):
        invalid = [
            ("DESK", "frac", [{"sku": "PEN-BLU", "quantity": 100.5}]),
            ("DESK", "pack", [{"sku": "PEN-BLU", "quantity": 101}]),
            ("DESK", "moq", [{"sku": "PEN-BLU", "quantity": 50}]),
            ("NORTH", "cap", [{"sku": "PAPER-A4", "quantity": 1300}]),
        ]
        with psycopg.connect(TEST_DATABASE_URL) as conn:
            for supplier, key, lines in invalid:
                with conn.transaction():
                    conn.execute("SAVEPOINT invalid_order")
                    with self.assertRaises(psycopg.Error):
                        self._create(conn, supplier, key, lines)
                    conn.execute("ROLLBACK TO SAVEPOINT invalid_order")
            count = conn.execute("""
                select count(*) from inventory.purchase_orders o
                join inventory.demo_state d on d.run_id=o.run_id where d.singleton
            """).fetchone()[0]
            self.assertEqual(count, 0)

    def test_idempotency_replay_and_changed_payload_rejection(self):
        lines = [{"sku": "PEN-BLU", "quantity": 100}]
        with psycopg.connect(TEST_DATABASE_URL) as conn:
            first = self._create(conn, "DESK", "idempotent-test", lines)
            replay = self._create(conn, "DESK", "idempotent-test", lines)
            self.assertEqual(first["order_id"], replay["order_id"])
            self.assertTrue(replay["idempotent_replay"])
            with self.assertRaises(psycopg.Error):
                self._create(conn, "DESK", "idempotent-test", [{"sku": "PEN-BLU", "quantity": 150}])

    def test_cumulative_cap_is_shared_across_split_orders(self):
        with psycopg.connect(TEST_DATABASE_URL) as conn:
            self._create(conn, "DESK", "cap-700", [{"sku": "PEN-BLU", "quantity": 700}])
            self._create(conn, "DESK", "cap-500", [{"sku": "PEN-BLU", "quantity": 500}])
            with self.assertRaises(psycopg.Error):
                self._create(conn, "DESK", "cap-over", [{"sku": "PEN-BLU", "quantity": 100}])

    def test_send_and_receipt_are_repeat_safe(self):
        with psycopg.connect(TEST_DATABASE_URL) as conn:
            order = self._create(conn, "DESK", "receipt-test", [{"sku": "PEN-BLU", "quantity": 100}])
            first_send = conn.execute("select inventory.send_purchase_order(%s::uuid)",
                                      (order["order_id"],)).fetchone()[0]
            replay_send = conn.execute("select inventory.send_purchase_order(%s::uuid)",
                                       (order["order_id"],)).fetchone()[0]
            self.assertEqual(first_send["sent_on"], replay_send["sent_on"])
            conn.execute("select inventory.advance_clock(2)")
            first_receipt = conn.execute("select inventory.receive_due_orders()").fetchone()[0]
            replay_receipt = conn.execute("select inventory.receive_due_orders()").fetchone()[0]
            self.assertEqual(first_receipt["orders_received"], 1)
            self.assertEqual(replay_receipt["orders_received"], 0)
            stock = conn.execute("select on_hand_units from inventory.stock where sku='PEN-BLU'").fetchone()[0]
            self.assertEqual(stock, 268)  # 200 + receipt 100 - March 1/2 sales 32.

    def test_cancel_sent_order_is_repeat_safe_and_releases_cap_and_budget(self):
        with psycopg.connect(TEST_DATABASE_URL) as conn:
            conn.execute("update inventory.demo_state set budget_limit=200 where singleton")
            first = self._create(conn, "DESK", "cancel-budget", [{"sku": "PEN-BLU", "quantity": 100}])
            conn.execute("select inventory.send_purchase_order(%s::uuid)", (first["order_id"],))
            with conn.transaction():
                conn.execute("SAVEPOINT budget_reserved")
                with self.assertRaises(psycopg.Error):
                    self._create(conn, "DESK", "blocked-by-budget", [{"sku": "PEN-BLU", "quantity": 100}])
                conn.execute("ROLLBACK TO SAVEPOINT budget_reserved")

            canceled = conn.execute(
                "select inventory.cancel_purchase_order(%s::uuid, %s)",
                (first["order_id"], "Supplier delay makes delivery too late"),
            ).fetchone()[0]
            self.assertEqual(canceled["status"], "cancelled")
            self.assertFalse(canceled["idempotent_replay"])
            replay = conn.execute(
                "select inventory.cancel_purchase_order(%s::uuid, %s)",
                (first["order_id"], "Supplier delay makes delivery too late"),
            ).fetchone()[0]
            self.assertTrue(replay["idempotent_replay"])
            # The cancelled row and its lines remain auditable, but no longer reserve budget/cap.
            active_budget = conn.execute("""
                select sum(total_amount) from inventory.purchase_orders
                 where run_id=(select run_id from inventory.demo_state where singleton)
                   and status <> 'cancelled'
            """).fetchone()[0]
            self.assertEqual(active_budget, None)
            second = self._create(conn, "DESK", "after-cancel-budget", [{"sku": "PEN-BLU", "quantity": 100}])
            self.assertEqual(second["status"], "draft")
            history = conn.execute("""
                select status, cancellation_reason, cancelled_on from inventory.purchase_orders
                 where order_id=%s::uuid
            """, (first["order_id"],)).fetchone()
            self.assertEqual(history[0:2], ("cancelled", "Supplier delay makes delivery too late"))
            self.assertIsNotNone(history[2])

            conn.execute("update inventory.demo_state set budget_limit=20000 where singleton")
            capped = self._create(conn, "DESK", "cancel-cap-700", [{"sku": "PEN-BLU", "quantity": 700}])
            conn.execute("select inventory.send_purchase_order(%s::uuid)", (capped["order_id"],))
            conn.execute("select inventory.cancel_purchase_order(%s::uuid, %s)",
                         (capped["order_id"], "New evidence shows the delivery misses the need date"))
            cap_released = self._create(conn, "DESK", "after-cap-cancel-700", [{"sku": "PEN-BLU", "quantity": 700}])
            self.assertEqual(cap_released["status"], "draft")

    def test_cancel_rejects_draft_received_and_changed_reason(self):
        with psycopg.connect(TEST_DATABASE_URL) as conn:
            draft = self._create(conn, "DESK", "cancel-draft", [{"sku": "PEN-BLU", "quantity": 100}])
            with conn.transaction():
                conn.execute("SAVEPOINT invalid_cancel")
                with self.assertRaises(psycopg.Error):
                    conn.execute("select inventory.cancel_purchase_order(%s::uuid, %s)",
                                 (draft["order_id"], "Not sent yet"))
                conn.execute("ROLLBACK TO SAVEPOINT invalid_cancel")
            conn.execute("select inventory.send_purchase_order(%s::uuid)", (draft["order_id"],))
            conn.execute("select inventory.cancel_purchase_order(%s::uuid, %s)",
                         (draft["order_id"], "Supplier delay evidence"))
            with conn.transaction():
                conn.execute("SAVEPOINT changed_reason")
                with self.assertRaises(psycopg.Error):
                    conn.execute("select inventory.cancel_purchase_order(%s::uuid, %s)",
                                 (draft["order_id"], "Different supplier delay"))
                conn.execute("ROLLBACK TO SAVEPOINT changed_reason")

            received = self._create(conn, "NORTH", "cancel-received", [{"sku": "PAPER-A4", "quantity": 100}])
            conn.execute("select inventory.send_purchase_order(%s::uuid)", (received["order_id"],))
            conn.execute("select inventory.advance_clock(3)")
            with conn.transaction():
                conn.execute("SAVEPOINT received_cancel")
                with self.assertRaises(psycopg.Error):
                    conn.execute("select inventory.cancel_purchase_order(%s::uuid, %s)",
                                 (received["order_id"], "Too late to cancel now"))
                conn.execute("ROLLBACK TO SAVEPOINT received_cancel")

    def test_weekly_sales_stockout_and_unmet_demand(self):
        with psycopg.connect(TEST_DATABASE_URL) as conn:
            first = conn.execute("select inventory.advance_clock(7)").fetchone()[0]
            self.assertEqual(first["simulated_date"], "2026-03-08")
            paper = conn.execute("""
                select on_hand_units from inventory.stock s
                join inventory.demo_state d on d.run_id=s.run_id
                where d.singleton and s.sku='PAPER-A4'
            """).fetchone()[0]
            self.assertEqual(paper, 20)
            sold = conn.execute("""
                select array_agg(units order by sale_date), sum(units)
                  from inventory.sales_history h
                  join inventory.demo_state d on d.run_id=h.run_id
                 where d.singleton and h.sku='PAPER-A4'
                   and h.sale_date between date '2026-03-01' and date '2026-03-07'
            """).fetchone()
            self.assertEqual(sold, ([20, 22, 20, 20, 22, 24, 12], 140))

            second = conn.execute("select inventory.advance_clock(2)").fetchone()[0]
            self.assertEqual(second["simulated_date"], "2026-03-10")
            days = conn.execute("""
                select sale_date, units, unmet_units from inventory.sales_history h
                join inventory.demo_state d on d.run_id=h.run_id
                where d.singleton and h.sku='PAPER-A4'
                  and h.sale_date between date '2026-03-08' and date '2026-03-09'
                order by sale_date
            """).fetchall()
            self.assertEqual(days, [(date(2026, 3, 8), 20, 0), (date(2026, 3, 9), 0, 22)])
            remaining = conn.execute("""
                select on_hand_units from inventory.stock s
                join inventory.demo_state d on d.run_id=s.run_id
                where d.singleton and s.sku='PAPER-A4'
            """).fetchone()[0]
            self.assertEqual(remaining, 0)
            self.assertEqual(conn.execute(
                "select min(on_hand_units) from inventory.stock"
            ).fetchone()[0], 0)

    def test_delivery_arrives_before_same_day_sales(self):
        with psycopg.connect(TEST_DATABASE_URL) as conn:
            order = self._create(conn, "NORTH", "same-day-paper-delivery",
                                 [{"sku": "PAPER-A4", "quantity": 100}])
            conn.execute("select inventory.send_purchase_order(%s::uuid)", (order["order_id"],))
            conn.execute("select inventory.advance_clock(2)")
            conn.execute("select inventory.advance_clock(1)")
            row = conn.execute("""
                select o.status, o.received_on, s.on_hand_units, h.units, h.unmet_units
                  from inventory.demo_state d
                  join inventory.purchase_orders o on o.run_id=d.run_id
                  join inventory.stock s on s.run_id=d.run_id and s.sku='PAPER-A4'
                  join inventory.sales_history h on h.run_id=d.run_id and h.sku='PAPER-A4'
                 where d.singleton and h.sale_date=date '2026-03-03'
            """).fetchone()
            self.assertEqual(row, ("received", date(2026, 3, 3), 198, 20, 0))

    def test_clock_keeps_selling_after_planning_deadline(self):
        with psycopg.connect(TEST_DATABASE_URL) as conn:
            result = conn.execute("select inventory.advance_clock(16)").fetchone()[0]
            self.assertEqual(result["simulated_date"], "2026-03-17")
            rows = conn.execute("""
                select count(*) from inventory.sales_history h
                join inventory.demo_state d on d.run_id=h.run_id
                where d.singleton and h.sale_date between date '2026-03-01' and date '2026-03-16'
            """).fetchone()[0]
            self.assertEqual(rows, 12 * 16)

    def test_clock_messages_are_seeded_dated_and_leave_supplier_master_unchanged(self):
        with psycopg.connect(TEST_DATABASE_URL) as conn:
            master_before = conn.execute("""
                select supplier_id, sku, lead_time_days
                  from inventory.supplier_products
                 order by supplier_id, sku
            """).fetchall()
            first = conn.execute("select inventory.advance_clock(7)").fetchone()[0]
            self.assertEqual(first["messages_added"], 7)
            first_messages = conn.execute("""
                select message_id, supplier_id, subject, body, message_date
                  from inventory.supplier_messages m
                  join inventory.demo_state d on d.run_id=m.run_id
                 where d.singleton and (
                    m.subject like 'Reported lead-time update for %'
                    or m.subject like 'Price notice for %'
                    or m.subject like 'Routine availability confirmation for %'
                 )
                 order by message_date, subject
            """).fetchall()
            self.assertEqual(len(first_messages), 7)
            self.assertEqual(
                [row["message_date"] for row in first_messages],
                [date(2026, 3, day) for day in range(1, 8)],
            )
            master_after = conn.execute("""
                select supplier_id, sku, lead_time_days
                  from inventory.supplier_products
                 order by supplier_id, sku
            """).fetchall()
            self.assertEqual(master_before, master_after)

            conn.execute("select inventory.reset_demo('budget')")
            replay = conn.execute("select inventory.advance_clock(7)").fetchone()[0]
            self.assertEqual(replay["messages_added"], 7)
            replay_messages = conn.execute("""
                select message_id, supplier_id, subject, body, message_date
                  from inventory.supplier_messages m
                  join inventory.demo_state d on d.run_id=m.run_id
                 where d.singleton and (
                    m.subject like 'Reported lead-time update for %'
                    or m.subject like 'Price notice for %'
                    or m.subject like 'Routine availability confirmation for %'
                 )
                 order by message_date, subject
            """).fetchall()
            self.assertEqual(first_messages, replay_messages)

    def test_fixture_counts_and_privileges(self):
        with psycopg.connect(TEST_DATABASE_URL) as conn:
            counts = conn.execute("""
                select (select count(*) from inventory.products),
                       (select count(*) from inventory.suppliers),
                       (select count(*) from inventory.sales_history),
                       (select count(*) from inventory.supplier_messages),
                       (select count(*) from inventory_checkpoints.checkpoint_migrations where v=8)
            """).fetchone()
            self.assertEqual(counts, (12, 4, 2160, 5, 1))
            denied = conn.execute("""
                select bool_and(c.relrowsecurity)
                   and bool_and(not has_table_privilege('anon', c.oid, 'select'))
                   and bool_and(not has_table_privilege('authenticated', c.oid, 'select'))
                  from pg_class c join pg_namespace n on n.oid=c.relnamespace
                 where n.nspname='inventory' and c.relkind='r'
            """).fetchone()[0]
            self.assertTrue(denied)

    def test_concurrent_orders_cannot_exceed_shared_budget(self):
        orders = [
            ("TECH", "parallel-toner", [{"sku": "TONER-BLK", "quantity": 100}]),
            ("TECH", "parallel-chairs", [{"sku": "CHAIR-ERG", "quantity": 50}]),
        ]

        def attempt(args):
            supplier, key, lines = args
            try:
                with psycopg.connect(TEST_DATABASE_URL) as conn:
                    return self._create(conn, supplier, key, lines)
            except psycopg.Error as exc:
                return {"error": exc.sqlstate}

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(attempt, orders))
        accepted = [result for result in results if "error" not in result]
        rejected = [result for result in results if "error" in result]
        self.assertEqual(len(accepted), 1, results)
        self.assertEqual(len(rejected), 1, results)
        total = Decimal(str(accepted[0]["total_amount"]))
        self.assertIn(total, {Decimal("11430.00"), Decimal("8580.00")})


if __name__ == "__main__":
    unittest.main()
