-- Stage 3: create repeatable supplier messages as simulated time advances.
-- The seed is intentionally fixed for comparable runs; see new_chatbot/README.md.

ALTER TABLE inventory.supplier_messages
    DROP CONSTRAINT supplier_messages_run_id_scenario_key_key;

CREATE OR REPLACE FUNCTION inventory.advance_clock(p_days integer)
RETURNS jsonb
LANGUAGE plpgsql
SECURITY INVOKER
SET search_path = pg_catalog, inventory
AS $function$
DECLARE
    v_state inventory.demo_state%ROWTYPE;
    v_day_offset integer;
    v_day date;
    v_order record;
    v_line record;
    v_item record;
    v_supplier_id text;
    v_sku text;
    v_master_lead integer;
    v_reported_lead integer;
    v_supplier_count integer;
    v_sku_count integer;
    v_supplier_offset integer;
    v_sku_offset integer;
    v_message_kind integer;
    v_message_seed CONSTANT integer := 20260417;
    v_message_id uuid;
    v_weekday_factor numeric(4, 2);
    v_demand integer;
    v_sold integer;
    v_unmet integer;
    v_received integer := 0;
    v_total_sold integer := 0;
    v_total_unmet integer := 0;
    v_messages_added integer := 0;
    v_hash bigint;
    v_subject text;
    v_body text;
BEGIN
    IF p_days IS NULL OR p_days < 1 OR p_days > 366 THEN
        RAISE EXCEPTION 'Clock advancement must be between 1 and 366 days'
            USING ERRCODE = '22023';
    END IF;
    SELECT * INTO v_state FROM inventory.demo_state WHERE singleton FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'Demo state is not initialized' USING ERRCODE = '55000';
    END IF;

    FOR v_day_offset IN 0..(p_days - 1) LOOP
        -- The date in demo_state is today, before sales. Process each day up to
        -- (but excluding) the destination date, receiving due orders first.
        v_day := v_state.simulated_date + v_day_offset;

        FOR v_order IN
            SELECT o.order_id
              FROM inventory.purchase_orders AS o
             WHERE o.run_id = v_state.run_id
               AND o.status = 'sent'
               AND o.due_on <= v_day
             ORDER BY o.due_on, o.created_on, o.order_id
             FOR UPDATE
        LOOP
            FOR v_line IN
                SELECT l.sku, l.quantity
                  FROM inventory.po_lines AS l
                 WHERE l.run_id = v_state.run_id
                   AND l.order_id = v_order.order_id
                 ORDER BY l.sku
            LOOP
                UPDATE inventory.stock AS s
                   SET on_hand_units = s.on_hand_units + v_line.quantity
                 WHERE s.run_id = v_state.run_id AND s.sku = v_line.sku;
                IF NOT FOUND THEN
                    RAISE EXCEPTION 'Missing stock row for SKU %', v_line.sku
                        USING ERRCODE = '23503';
                END IF;
            END LOOP;
            UPDATE inventory.purchase_orders AS o
               SET status = 'received', received_on = v_day
             WHERE o.run_id = v_state.run_id AND o.order_id = v_order.order_id;
            v_received := v_received + 1;
        END LOOP;

        -- Pick one supplier and one of its available SKUs from a stable hash
        -- of the documented seed and date. No supplier master data is changed.
        SELECT count(*) INTO v_supplier_count FROM inventory.suppliers;
        IF v_supplier_count = 0 THEN
            RAISE EXCEPTION 'No suppliers are available for simulated messages';
        END IF;
        v_hash := get_byte(decode(md5(v_message_seed::text || ':' || v_day::text || ':supplier'), 'hex'), 0)::bigint * 256
                  + get_byte(decode(md5(v_message_seed::text || ':' || v_day::text || ':supplier'), 'hex'), 1);
        v_supplier_offset := (v_hash % v_supplier_count)::integer;
        SELECT supplier_id INTO v_supplier_id
          FROM inventory.suppliers ORDER BY supplier_id
         OFFSET v_supplier_offset LIMIT 1;

        SELECT count(*) INTO v_sku_count
          FROM inventory.supplier_products
         WHERE supplier_id = v_supplier_id AND available;
        IF v_sku_count = 0 THEN
            RAISE EXCEPTION 'Supplier % has no available products for simulated messages', v_supplier_id;
        END IF;
        v_hash := get_byte(decode(md5(v_message_seed::text || ':' || v_day::text || ':sku'), 'hex'), 0)::bigint * 256
                  + get_byte(decode(md5(v_message_seed::text || ':' || v_day::text || ':sku'), 'hex'), 1);
        v_sku_offset := (v_hash % v_sku_count)::integer;
        SELECT sp.sku, sp.lead_time_days INTO v_sku, v_master_lead
          FROM inventory.supplier_products AS sp
         WHERE sp.supplier_id = v_supplier_id AND sp.available
         ORDER BY sp.sku OFFSET v_sku_offset LIMIT 1;

        v_hash := get_byte(decode(md5(v_message_seed::text || ':' || v_day::text || ':kind'), 'hex'), 0)::bigint * 256
                  + get_byte(decode(md5(v_message_seed::text || ':' || v_day::text || ':kind'), 'hex'), 1);
        v_message_kind := (v_hash % 3)::integer;
        IF v_message_kind = 0 THEN
            v_hash := get_byte(decode(md5(v_message_seed::text || ':' || v_day::text || ':delay'), 'hex'), 0)::bigint * 256
                      + get_byte(decode(md5(v_message_seed::text || ':' || v_day::text || ':delay'), 'hex'), 1);
            v_reported_lead := v_master_lead + 3 + (v_hash % 5)::integer;
            v_subject := 'Reported lead-time update for ' || v_sku;
            v_body := format(
                'Supplier %s reports a lead time of %s days for %s, compared with the catalog lead time of %s days. This is unverified evidence.',
                v_supplier_id, v_reported_lead, v_sku, v_master_lead
            );
        ELSIF v_message_kind = 1 THEN
            v_subject := 'Price notice for ' || v_sku;
            v_body := format(
                'Supplier %s reports a possible upcoming price change for %s. This notice does not update the catalog price; verify any quote before purchasing.',
                v_supplier_id, v_sku
            );
        ELSE
            v_subject := 'Routine availability confirmation for ' || v_sku;
            v_body := format(
                'Supplier %s confirms routine availability for %s. No lead-time or price change is reported.',
                v_supplier_id, v_sku
            );
        END IF;

        v_message_id := (
            substr(md5(v_message_seed::text || ':' || v_day::text || ':message-id'), 1, 8) || '-' ||
            substr(md5(v_message_seed::text || ':' || v_day::text || ':message-id'), 9, 4) || '-' ||
            substr(md5(v_message_seed::text || ':' || v_day::text || ':message-id'), 13, 4) || '-' ||
            substr(md5(v_message_seed::text || ':' || v_day::text || ':message-id'), 17, 4) || '-' ||
            substr(md5(v_message_seed::text || ':' || v_day::text || ':message-id'), 21, 12)
        )::uuid;

        INSERT INTO inventory.supplier_messages
            (run_id, message_id, scenario_key, supplier_id, subject, body, message_date)
        VALUES
            (v_state.run_id, v_message_id, v_state.scenario_key, v_supplier_id,
             v_subject, v_body, v_day);
        v_messages_added := v_messages_added + 1;

        FOR v_item IN
            SELECT p.sku, p.base_daily_demand, s.on_hand_units
              FROM inventory.products AS p
              JOIN inventory.stock AS s
                ON s.run_id = v_state.run_id AND s.sku = p.sku
             WHERE p.active
             ORDER BY p.sku
             FOR UPDATE OF s
        LOOP
            v_weekday_factor := CASE EXTRACT(ISODOW FROM v_day)::integer
                WHEN 1 THEN 1.10
                WHEN 4 THEN 1.10
                WHEN 5 THEN 1.20
                WHEN 6 THEN 0.60
                ELSE 1.00
            END;
            v_demand := ROUND(v_item.base_daily_demand::numeric * v_weekday_factor)::integer;
            v_sold := LEAST(v_item.on_hand_units, v_demand);
            v_unmet := v_demand - v_sold;

            UPDATE inventory.stock AS s
               SET on_hand_units = s.on_hand_units - v_sold
             WHERE s.run_id = v_state.run_id AND s.sku = v_item.sku;
            INSERT INTO inventory.sales_history
                (run_id, sku, sale_date, units, unmet_units)
            VALUES
                (v_state.run_id, v_item.sku, v_day, v_sold, v_unmet);

            v_total_sold := v_total_sold + v_sold;
            v_total_unmet := v_total_unmet + v_unmet;
        END LOOP;
    END LOOP;

    UPDATE inventory.demo_state
       SET simulated_date = v_state.simulated_date + p_days
     WHERE singleton
     RETURNING * INTO v_state;

    RETURN jsonb_build_object(
        'run_id', v_state.run_id,
        'simulated_date', v_state.simulated_date,
        'deadline', v_state.deadline,
        'days_processed', p_days,
        'units_sold', v_total_sold,
        'unmet_units', v_total_unmet,
        'orders_received', v_received,
        'messages_added', v_messages_added,
        'message_seed', v_message_seed
    );
END;
$function$;

NOTIFY pgrst, 'reload schema';
