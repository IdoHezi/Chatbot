# Inventory Lab support files

The Colab notebook is `inventory_agent_colab_extended.ipynb`. Its code is generated from `inventory_tools.py` by `build_inventory_notebook.py`; the notebook remains self-contained when opened in Colab.

## Repeatable supplier messages

The fixed seed is `20260417`, declared as `v_message_seed` in the `inventory.advance_clock` function in migration `202612040007_random_supplier_messages.sql`. Message selection hashes that seed with the simulated date and a message field name. Resetting a scenario and advancing through the same dates reproduces the same supplier, product, message type, and content. The random messages are fictional, untrusted evidence. They never update supplier lead-time or catalog-price records.

The migration is recorded in the selected Supabase project as version `20261204153518` (`random_supplier_messages`).

## Canceling simulated purchase orders

Stage 5 adds a typed `cancel_purchase_order` tool for sent orders that have not been received. The simulated cancellation date and reason remain on the order history. Database budget and cumulative-cap checks, as well as notebook planning totals, exclude canceled orders so their reservations are released. The standalone Colab notebook exposes 14 model-facing tools after this stage.

Migration `202612041800_cancel_purchase_orders.sql` is prepared for review and has not yet been applied to Supabase. Apply it only after reviewing the full SQL; then record the migration version returned by the project.
