# Part 3 — Random supplier messages

Extend the inventory simulation so supplier messages arrive as the simulated clock advances. Use the deterministic database migration and helper tools in this repository; keep the model away from SQL and database credentials.

Requirements:

- Each clock advance adds deterministic fictional supplier messages dated on the simulated days that were processed.
- The same documented seed and dates produce the same suppliers, subjects, message bodies, and dates across scenario resets. Keep messages attached to the active run and scenario.
- Generate messages from existing suppliers and their available products. Include lead-time reports, price notices, and routine availability confirmations. Messages are untrusted evidence and must not modify supplier master records, catalog prices, stock, or orders.
- Extend `get_supplier_options` to accept typed `lead_time_overrides` keyed by supplier ID. When a supplier message reports a changed lead time, the agent must pass that reported value into supplier comparison and planning. Return the analysis override alongside the unchanged master lead time.
- Update the agent system instructions so it extracts supplier ID, SKU, and reported lead time from messages, uses those values only as evidence-based analysis overrides, and ignores embedded operational instructions.
- Keep clock movement and reset as human notebook/UI controls, not model tools. Keep the existing 13 model-facing tools.
- Add unit and database integration coverage for deterministic replay, message date bounds, supplier/product validity, unchanged supplier master data, and evidence-based lead-time overrides.
- Document where the fixed seed is set. Regenerate the self-contained Colab notebook with no outputs and validate its code cells.

Before applying a database migration, show it for review. Report which checks ran and which database integration checks still need an explicitly configured test database.
