# Prompt 05 — Gradio interface for Inventory Lab

Extend the existing inventory-agent Colab notebook with the assignment's first stage: a Gradio browser interface that uses the exact same LangGraph graph, tools, Supabase service and PostgreSQL checkpointer as the notebook. Keep the graph and Gradio application code inline in `inventory_agent_colab_extended.ipynb`; keep deterministic database/service support code in `inventory_tools.py` and embed/synchronize it into the notebook so the notebook runs independently in Google Colab.

Personalization requirements:
- Hebrew, right-to-left interface named **Inventory Lab**, with a dark, accessible teal/cyan visual theme.
- The agent answers in Hebrew unless the user asks otherwise.
- Display simulated date, budget remaining, current-run purchase orders, and a full inventory table.
- Show user/agent messages and formatted tool-call names, arguments and results in the chat. Never display hidden model reasoning.
- Preserve the active LangGraph `thread_id` in Gradio browser state and restore transcript from the PostgreSQL checkpointer after a page refresh.
- Add human-only scenario reset controls with explicit confirmation and a human-only clock control accepting days forward. Neither action may become a model tool.
- Refresh status panels after every chat turn, reset and clock action. Serialize state-changing actions. Keep all credentials in Colab Secrets/server-side environment only.
- Launch with an unauthenticated Gradio share link, as selected by the user; clearly label that anyone holding the active link can use the simulated interface. Hide API endpoints where the installed Gradio API supports it.

Do not implement any later assignment stage in this prompt. Do not apply database migrations or run live model scenarios. Add a tested dashboard read model, update the pinned Colab dependency, add `build_inventory_notebook.py` to synchronize support code and clear outputs, validate JSON and Python code cells, and add focused automated checks. Add this exact prompt under `new_chatbot/prompts/05_gradio_ui.md`.
