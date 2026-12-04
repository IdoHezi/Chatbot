"""Fast, dependency-free tests for the deterministic inventory calculations."""

from datetime import date
from decimal import Decimal
import unittest

from inventory_tools import (
    InventoryService,
    apply_lead_time_overrides,
    average_daily_demand,
    basket_cost,
    choose_supplier_option,
    eoq,
    exact_json_numbers,
    feasible_quantities,
    forecast_stockout,
    money,
    project_inventory_coverage,
    quantity_due_by_date,
    reorder_point,
    select_unit_price,
)


class ArithmeticTests(unittest.TestCase):
    def test_reference_eoq_is_100(self):
        self.assertEqual(eoq(1000, 10, 2), Decimal("100.0"))

    def test_zero_demand_has_zero_eoq_and_no_stockout(self):
        self.assertEqual(eoq(0, 10, 2), 0)
        forecast = forecast_stockout(0, 0, Decimal(0), date(2026, 3, 1), 10)
        self.assertIsNone(forecast.stockout_date)
        self.assertIsNone(forecast.days_to_stockout)

    def test_money_uses_decimal_two_place_rounding(self):
        self.assertEqual(money(Decimal("1.005")), Decimal("1.01"))
        self.assertEqual(money(Decimal("1.004")), Decimal("1.00"))
        with self.assertRaises(TypeError):
            money(1.005)

    def test_postgrest_json_numbers_are_normalized_before_money_math(self):
        row = exact_json_numbers({"unit_price": 5.6, "fees": [1.2, 30]})
        self.assertEqual(row["unit_price"], Decimal("5.6"))
        self.assertEqual(money(row["unit_price"]), Decimal("5.60"))
        self.assertEqual(row["fees"], [Decimal("1.2"), 30])
        with self.assertRaises(TypeError):
            money(5.6)

    def test_average_uses_calendar_denominator_and_annotated_exclusion(self):
        rows = [
            {"sale_id": "bulk-day", "sku": "PEN-BLU", "sale_date": "2026-02-14",
             "units": 915, "annotation": "ordinary 15 plus one-off 900"},
            {"sale_id": "ordinary-day", "sku": "PEN-BLU", "sale_date": "2026-02-15",
             "units": 15, "annotation": None},
            {"sale_id": "outside", "sku": "PEN-BLU", "sale_date": "2026-01-01",
             "units": 1000, "annotation": "old"},
        ]
        start, end = date(2026, 2, 14), date(2026, 2, 15)
        self.assertEqual(average_daily_demand(rows, start, end, sku="PEN-BLU"), Decimal("465"))
        # Exclusion removes that day's normal 15 units along with the extra 900.
        self.assertEqual(average_daily_demand(rows, start, end, ["bulk-day"], "PEN-BLU"), Decimal("7.5"))
        with self.assertRaises(ValueError):
            average_daily_demand(rows, start, end, ["ordinary-day"], "PEN-BLU")
        with self.assertRaises(ValueError):
            average_daily_demand(rows, start, end, ["outside"], "PEN-BLU")

    def test_unmet_demand_is_not_counted_as_sales(self):
        rows = [
            {"sale_id": "sold", "sku": "PAPER-A4", "sale_date": "2026-03-08",
             "units": 20, "unmet_units": 0, "annotation": None},
            {"sale_id": "stockout", "sku": "PAPER-A4", "sale_date": "2026-03-09",
             "units": 0, "unmet_units": 22, "annotation": None},
        ]
        self.assertEqual(
            average_daily_demand(rows, date(2026, 3, 8), date(2026, 3, 9), sku="PAPER-A4"),
            Decimal("10"),
        )

    def test_price_break_is_all_units(self):
        breaks = [{"minimum_quantity": 1, "unit_price": "1.00"},
                  {"minimum_quantity": 500, "unit_price": "0.95"}]
        self.assertEqual(select_unit_price(breaks, 499), Decimal("1.00"))
        self.assertEqual(select_unit_price(breaks, 500), Decimal("0.95"))

    def test_reorder_point(self):
        self.assertEqual(reorder_point(20, 2, 40), Decimal(80))

    def test_evidence_override_switches_from_disrupted_supplier(self):
        suppliers = [{"supplier_id": "NORTH", "lead_time_days": 2},
                     {"supplier_id": "WEST", "lead_time_days": 3}]
        self.assertEqual(choose_supplier_option(suppliers, {"NORTH": 21})["supplier_id"], "WEST")

    def test_supplier_options_apply_evidence_without_changing_master_lead_time(self):
        options = [{"supplier_id": "NORTH", "lead_time_days": 2},
                   {"supplier_id": "WEST", "lead_time_days": 3}]
        result = apply_lead_time_overrides(options, {"NORTH": 21})
        self.assertEqual(result[0]["lead_time_days"], 21)
        self.assertEqual(result[0]["master_lead_time_days"], 2)
        self.assertEqual(result[0]["lead_time_override_days"], 21)
        self.assertEqual(options[0]["lead_time_days"], 2)
        with self.assertRaises(ValueError):
            apply_lead_time_overrides(options, {"UNKNOWN": 21})
        for invalid in (True, -1, 367, 2.5):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                apply_lead_time_overrides(options, {"NORTH": invalid})

    def test_feasible_quantities_respect_moq_pack_and_cap(self):
        candidates = feasible_quantities(Decimal(107), pack_size=50, moq_units=100, cap_units=1200)
        self.assertIn(100, candidates)
        self.assertIn(150, candidates)
        self.assertTrue(all(q >= 100 and q % 50 == 0 and q <= 1200 for q in candidates))
        self.assertEqual(feasible_quantities(Decimal(10), 100, 101, 150), [])

    def test_basket_has_single_fee_and_shipping_charge(self):
        supplier = {"ordering_fee": "20", "shipping_fee": "30", "free_shipping_threshold": "600"}
        prices = {
            "PEN-BLU": [{"minimum_quantity": 1, "unit_price": "1.00"}],
            "NOTE-A4": [{"minimum_quantity": 1, "unit_price": "3.00"}],
            "MARK-BLU": [{"minimum_quantity": 1, "unit_price": "2.00"}],
        }
        lines = [{"sku": "PEN-BLU", "quantity": 100},
                 {"sku": "NOTE-A4", "quantity": 100},
                 {"sku": "MARK-BLU", "quantity": 100}]
        separate = sum((basket_cost([line], supplier, prices)["total"] for line in lines), Decimal(0))
        combined = basket_cost(lines, supplier, prices)["total"]
        self.assertEqual(separate, Decimal("750.00"))
        self.assertEqual(combined, Decimal("620.00"))
        self.assertEqual(separate - combined, Decimal("130.00"))

    def test_budget_feasibility_respects_fixed_order_fees(self):
        supplier = {"ordering_fee": "20", "shipping_fee": "30", "free_shipping_threshold": "600"}
        prices = {"PEN-BLU": [{"minimum_quantity": 1, "unit_price": "1.00"}]}
        feasible = basket_cost([{"sku": "PEN-BLU", "quantity": 100}], supplier, prices)["total"]
        self.assertEqual(feasible, Decimal("150.00"))
        self.assertLessEqual(feasible, Decimal("150.00"))
        self.assertGreater(feasible, Decimal("149.99"))

    def test_basket_rejects_noninteger_duplicate_and_nonpositive_quantities(self):
        supplier = {"ordering_fee": 0, "shipping_fee": 0, "free_shipping_threshold": 0}
        prices = {"A": [{"minimum_quantity": 1, "unit_price": "1"}]}
        for quantity in (0, -1, 1.5, True):
            with self.subTest(quantity=quantity), self.assertRaises(ValueError):
                basket_cost([{"sku": "A", "quantity": quantity}], supplier, prices)
        with self.assertRaises(ValueError):
            basket_cost([{"sku": "A", "quantity": 1}, {"sku": "A", "quantity": 2}],
                        supplier, prices)

    def test_scheduled_receipt_arrives_at_start_of_due_date(self):
        forecast = forecast_stockout(10, 0, Decimal(5), date(2026, 3, 1), 3,
            [{"due_on": "2026-03-02", "quantity": 10}])
        self.assertEqual(forecast.stockout_date, date(2026, 3, 4))

    def test_late_receipt_is_not_counted_before_its_due_date(self):
        receipts = [{"due_on": "2026-03-12", "quantity": 200}]
        self.assertEqual(quantity_due_by_date(receipts, date(2026, 3, 4)), 0)
        self.assertEqual(quantity_due_by_date(receipts, date(2026, 3, 12)), 200)

    def test_deadline_coverage_reports_gap_before_late_receipt(self):
        result = project_inventory_coverage(
            160, 20, date(2026, 3, 1), 14,
            [{"due_on": "2026-03-12", "quantity": 200}],
        )
        self.assertEqual(result["first_uncovered_date"], date(2026, 3, 9))
        self.assertEqual(result["projected_unmet_units"], Decimal(60))
        self.assertEqual(result["projected_on_hand"], Decimal(140))

    def test_overdue_sent_receipt_is_available_from_the_current_date(self):
        result = project_inventory_coverage(
            0, 5, date(2026, 3, 1), 1,
            [{"due_on": "2026-02-28", "quantity": 10}],
        )
        self.assertEqual(result["projected_unmet_units"], Decimal(0))
        self.assertEqual(result["projected_on_hand"], Decimal(5))

    def test_reorder_point_excludes_order_arriving_after_stockout(self):
        class DueAwareService(InventoryService):
            def _state(self):
                return {"simulated_date": "2026-03-01"}

            def list_inventory(self):
                return [{"sku": "PAPER-A4", "on_hand_units": 80,
                         "safety_stock_units": 40, "on_order": 200,
                         "inventory_position": 280}]

            def get_supplier_options(self, _sku, _quantity):
                return [{"supplier_id": "NORTH", "lead_time_days": 3}]

            def estimate_demand(self, _sku):
                return {"average_daily_demand": Decimal(20)}

            def _scheduled_receipts(self, _sku):
                return getattr(self, "receipts", [{"due_on": "2026-03-12", "quantity": 200}])

            def predict_stockout(self, _sku, _lead_time_days):
                return {"stockout_date": date(2026, 3, 4)}

        result = DueAwareService(None).reorder_point("PAPER-A4", "NORTH")
        self.assertEqual(result["reorder_point"], Decimal(100))
        self.assertEqual(result["inventory_position"], 80)
        self.assertEqual(result["all_sent_on_order"], 200)
        self.assertTrue(result["below_reorder_point"])

    def test_plan_warns_when_existing_receipt_arrives_after_stockout(self):
        class Response:
            def __init__(self, rows):
                self.data = rows

        class Query:
            def __init__(self, rows):
                self.rows = rows
                self.filters = {}

            def select(self, *_args, **_kwargs):
                return self

            def eq(self, key, value):
                self.filters[key] = value
                return self

            def in_(self, key, values):
                self.filters[key] = set(values)
                return self

            def limit(self, _count):
                return self

            def execute(self):
                return Response([row for row in self.rows
                                 if all(row.get(k) in v if isinstance(v, set) else row.get(k) == v
                                        for k, v in self.filters.items())])

        class DueAwareService(InventoryService):
            def _state(self):
                return {"run_id": "run", "scenario_key": "budget",
                        "simulated_date": "2026-03-01", "deadline": "2026-03-15",
                        "budget_limit": Decimal("300.00")}

            def _table(self, name):
                rows = {
                    "purchase_orders": [{"run_id": "run", "order_id": "o1", "status": "sent",
                                         "total_amount": Decimal("0.00")}],
                    "po_lines": [{"run_id": "run", "order_id": "o1", "sku": "PAPER-A4", "quantity": 200}],
                    "products": [{"sku": "PAPER-A4", "cumulative_cap_units": 1200}],
                }.get(name, [])
                return Query(rows)

            def list_inventory(self):
                return [{"sku": "PAPER-A4", "on_hand_units": 160,
                         "safety_stock_units": 40, "on_order": 200,
                         "inventory_position": 360}]

            def estimate_demand(self, _sku, _excluded=()):
                return {"average_daily_demand": Decimal(20)}

            def _scheduled_receipts(self, _sku):
                return getattr(self, "receipts", [{"due_on": "2026-03-12", "quantity": 200}])

            def get_supplier_options(self, _sku, _quantity):
                return [{"supplier_id": "NORTH", "lead_time_days": 2,
                         "pack_size": 50, "moq_units": 100,
                         "price_breaks": [{"minimum_quantity": 1, "unit_price": "5.60"}],
                         "ordering_fee": Decimal("20"), "shipping_fee": Decimal("30"),
                         "free_shipping_threshold": Decimal("600")}]

            def predict_stockout(self, _sku, _lead_time_days):
                return {"stockout_date": date(2026, 3, 9), "days_to_stockout": 8,
                        "delivery_gap_days": 0}

        result = DueAwareService(None).plan_orders()
        warning = next(item for item in result["coverage_warnings"]
                       if item["sku"] == "PAPER-A4")
        self.assertEqual(warning["first_uncovered_date"], date(2026, 3, 9))
        self.assertEqual(warning["projected_unmet_units"], Decimal(60))
        self.assertIn("PAPER-A4", [item["sku"] for item in result["items"]])
        self.assertEqual(result["remaining_budget_before_plan"], Decimal("300.00"))
        self.assertEqual(len(result["orders"]), 0)
        self.assertIn("PAPER-A4", [item["sku"] for item in result["skipped"]])

        late_service = DueAwareService(None)
        late_service.receipts = [{"due_on": "2026-03-16", "quantity": 200}]
        late_warning = next(item for item in late_service.plan_orders()["coverage_warnings"]
                            if item["sku"] == "PAPER-A4")
        self.assertEqual(late_warning["projected_unmet_units"], Decimal(120))

        no_order_service = DueAwareService(None)
        no_order_service.receipts = []
        no_order_warning = next(item for item in no_order_service.plan_orders()["coverage_warnings"]
                                if item["sku"] == "PAPER-A4")
        self.assertEqual(no_order_warning["projected_unmet_units"], Decimal(120))

    def test_delivery_gap_is_reported(self):
        forecast = forecast_stockout(10, 0, Decimal(5), date(2026, 3, 1), 4)
        self.assertEqual(forecast.stockout_date, date(2026, 3, 2))
        self.assertEqual(forecast.delivery_gap_days, 3)


class DashboardSnapshotTests(unittest.TestCase):
    def test_dashboard_summarizes_current_run_without_float_money(self):
        class Response:
            def __init__(self, data):
                self.data = data

        class Query:
            def __init__(self, rows):
                self.rows = rows

            def select(self, *_args, **_kwargs):
                return self

            def eq(self, *_args, **_kwargs):
                return self

            def order(self, *_args, **_kwargs):
                return self

            def execute(self):
                return Response(self.rows)

        class DashboardService(InventoryService):
            def __init__(self):
                self.state = {
                    "run_id": "run-1", "scenario_key": "budget",
                    "simulated_date": "2026-03-01", "deadline": "2026-03-15",
                    "budget_limit": Decimal("20000.00"),
                }
                self.orders = [
                    {"order_id": "order-1", "status": "sent", "total_amount": Decimal("123.45")},
                    {"order_id": "order-2", "status": "draft", "total_amount": Decimal("67.89")},
                    {"order_id": "order-3", "status": "cancelled", "total_amount": Decimal("900.00")},
                ]

            def _state(self):
                return self.state

            def _table(self, name):
                self.assert_table = name
                return Query(self.orders)

            def list_inventory(self):
                return [{"sku": "PAPER-A4", "on_hand_units": 20, "on_order": 10}]

        snapshot = DashboardService().dashboard_snapshot()
        self.assertEqual(snapshot["scenario_key"], "budget")
        self.assertEqual(snapshot["budget_used"], Decimal("191.34"))
        self.assertEqual(snapshot["budget_remaining"], Decimal("19808.66"))
        self.assertEqual(len(snapshot["orders"]), 3)
        self.assertEqual(snapshot["inventory"][0]["sku"], "PAPER-A4")

    def test_cancel_purchase_order_calls_validated_rpc(self):
        class CancelService(InventoryService):
            def _rpc(self, name, params):
                self.call = (name, params)
                return {"status": "cancelled"}

        service = CancelService(None)
        self.assertEqual(service.cancel_purchase_order("order-1", "Supplier delay evidence"),
                         {"status": "cancelled"})
        self.assertEqual(service.call, ("cancel_purchase_order", {
            "p_order_id": "order-1", "p_reason": "Supplier delay evidence"
        }))
        with self.assertRaises(ValueError):
            service.cancel_purchase_order("order-1", "no")


if __name__ == "__main__":
    unittest.main()
