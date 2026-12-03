# Stage 2 — Sales continue over time

Extend the inventory simulation so moving the clock advances both receipts and sales. Keep the clock convention explicit: the `simulated_date` is today, before today's sales. Advancing from date A to date B processes every day from A through B - 1, then leaves B as today.

Requirements:

- Add a nonnegative `unmet_units` integer column to `inventory.sales_history`, defaulting to zero. `units` continues to mean units actually sold. Demand estimates must sum `units` only and never add `unmet_units`.
- For each simulated day and each active SKU, calculate demand from the existing `base_daily_demand` and weekday factors: Monday 1.1, Thursday 1.1, Friday 1.2, Saturday 0.6, and 1.0 on other days. Round to the nearest whole unit using PostgreSQL numeric rounding. Keep historical seed rows on the same pattern, with 180 complete historical days ending February 28, 2026.
- Before sales on each simulated day, receive every sent order due by that date. Then sell up to available stock, record the actual sale and any unmet demand for that SKU/day, and keep stock at zero or above.
- Keep processing sales after the March 15 planning deadline. The deadline remains a planning horizon, not a simulation stop date.
- Preserve the active demo run when applying the migration. If the old clock was advanced but the old version did not record sales, safely catch up only when stock is still at the known opening baseline and there are no sent/received orders or later sales to replay ambiguously. Otherwise stop with a clear exception asking for a scenario reset; do not overwrite changed stock or orders.
- Make `inventory.reset_demo` seed the same 180-day weekday pattern, ending February 28, so March 1 is the first unsold simulation date.
- Return processed days, total units sold, total unmet units, and receipts from the `advance_clock` RPC. Do not add the clock/reset controls to model-facing tools.
- Include `unmet_units` in the sales-history tool output. Keep `estimate_demand` based on actual `units` only.

Acceptance checks:

1. From March 1 to March 8, paper demand follows 20, 22, 20, 20, 22, 24, 12; 140 units are sold and 20 remain.
2. Advancing to March 10 sells the remaining 20 on March 8 and records 22 unmet units on March 9, with stock never negative.
3. A delivery due on a day arrives before that day's sales.
4. Sales continue after March 15, and March 10 demand estimation includes sales recorded through March 9 while excluding unmet demand.
5. Update tests and demonstrations that previously assumed clock movement only received orders. Record which behavior changed and why in the stage run log.
