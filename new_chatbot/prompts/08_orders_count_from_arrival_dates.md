# Part 4 — Orders count from their arrival dates

Update `reorder_point` and `plan_orders` so an order contributes inventory only from its due date. Keep each order's quantity and arrival date together in the forecast; do not treat all sent orders as available today.

Requirements:

- `reorder_point` must not count an order that arrives after the stockout/replenishment cutoff. Report the usable inventory position and the total still-on-order quantity clearly.
- `plan_orders` must project available stock day by day through the deadline, applying each scheduled receipt at the start of its due date and sales afterward. Warn when the existing arrival schedule leaves unmet demand or ends below safety stock.
- Keep the no-order plan unchanged, including the disruption example of 520 paper units from West for $2,937.
- Preserve urgency-first ordering, lead-time overrides, supplier fees, the shared budget and cumulative caps. Do not claim global optimality.
- Add tests for paper with 80 units on hand and a 200-unit order due March 12: with 20 units/day demand and a 3-day lead, the order must not hide the below-reorder-point result when stock is exhausted before the delivery.
- Add tests for 160 units on hand and a 200-unit order due March 12 under a $300 remaining budget: planning must report the uncovered days before receipt. An order due after March 15 must not count toward deadline coverage. The same planning warning should exist when no order is sent.
- Keep all behavior deterministic. No database migration is required for this calculation change.
- Regenerate the standalone Colab notebook, clear outputs, validate code cells, and run the local tests.
