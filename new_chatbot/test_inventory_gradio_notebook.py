"""Static and syntax checks for the Colab-hosted Gradio interface."""

import json
import ast
from pathlib import Path
import unittest


NOTEBOOK_PATH = Path(__file__).with_name("inventory_agent_colab_extended.ipynb")


class InventoryLabNotebookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.notebook = json.loads(NOTEBOOK_PATH.read_text(encoding="utf-8"))
        cls.cells = cls.notebook["cells"]
        cls.sources = ["".join(cell.get("source", [])) for cell in cls.cells]
        cls.all_source = "\n".join(cls.sources)

    def test_notebook_is_valid_and_all_outputs_are_clear(self):
        self.assertEqual(self.notebook["nbformat"], 4)
        for index, cell in enumerate(self.cells):
            if cell["cell_type"] != "code":
                continue
            self.assertIsNone(cell.get("execution_count"), f"cell {index} has an execution count")
            self.assertEqual(cell.get("outputs", []), [], f"cell {index} contains saved output")
            source = "\n".join(
                line for line in self.sources[index].splitlines()
                if not line.lstrip().startswith(("%", "!"))
            )
            compile(source, f"notebook-cell-{index}", "exec")

    def test_ui_is_pinned_and_personalized(self):
        self.assertIn("gradio==6.33.0", self.all_source)
        self.assertIn('title="Inventory Lab"', self.all_source)
        self.assertIn("direction: rtl", self.all_source)
        self.assertIn("primary_hue=\"teal\"", self.all_source)
        self.assertIn("background: #f4f7f8", self.all_source)
        self.assertNotIn("background: #0b1220", self.all_source)
        self.assertIn("התאריך המדומה", self.all_source)
        self.assertIn("יתרת תקציב", self.all_source)
        self.assertIn("מצב מלאי", self.all_source)
        self.assertIn("Respond in Hebrew unless the user asks for another language.", self.all_source)

    def test_gradio_6_api_places_chat_and_theme_options_correctly(self):
        self.assertNotIn('type="messages"', self.all_source)
        self.assertIn('with gr.Blocks(title="Inventory Lab", analytics_enabled=False)', self.all_source)
        launch_cell = self.sources[-1]
        self.assertIn("theme=GRADIO_THEME", launch_cell)
        self.assertIn("css=GRADIO_CSS", launch_cell)

    def test_same_graph_and_checkpoint_restore_are_used(self):
        self.assertIn("AGENT.stream(", self.all_source)
        self.assertIn("AGENT.get_state(", self.all_source)
        self.assertIn("gr.BrowserState(\"\", storage_key=\"inventory-lab-thread-id\")", self.all_source)
        self.assertIn("_checkpoint_chat_history", self.all_source)

    def test_human_controls_are_not_model_tools(self):
        tool_cell = self.sources[10]
        self.assertIn('"reset_scenario"', self.sources[14])
        self.assertIn("SERVICE.reset_scenario(scenario)", self.all_source)
        self.assertIn("advance_clock_and_receive(int(days))", self.all_source)
        self.assertNotIn('("reset_scenario",', tool_cell)
        self.assertNotIn('("advance_clock",', tool_cell)

    def test_cancel_order_tool_is_exposed_and_documented(self):
        tool_names = {
            "list_inventory", "get_sales_history", "get_supplier_options",
            "get_supplier_messages", "estimate_demand", "calculate_eoq",
            "reorder_point", "predict_stockout", "order_total_cost",
            "plan_orders", "create_purchase_order", "send_purchase_order",
            "cancel_purchase_order", "log_decision",
        }
        self.assertIn('assert len(MODEL_TOOLS) == 14', self.all_source)
        self.assertIn('"cancel_purchase_order"', self.all_source)
        self.assertIn("Never cancel a received order.", self.all_source)
        self.assertEqual(len(tool_names), 14)

    def test_tool_activity_is_visible_without_model_reasoning(self):
        self.assertIn("_tool_call_chat_message", self.all_source)
        self.assertIn("_tool_result_chat_message", self.all_source)
        self.assertIn("_append_trace_events", self.all_source)
        self.assertIn("_trace_markdown", self.all_source)
        self.assertIn('elem_id="agent-trace-log"', self.all_source)
        self.assertIn("trace_state = gr.State([])", self.all_source)
        self.assertIn("מה הסוכן עושה", self.all_source)
        self.assertNotIn("encrypted_content", self.all_source)
        self.assertIn("api_visibility=\"private\"", self.all_source)
        self.assertIn("share=True", self.all_source)

    def test_trace_formatter_shows_tool_name_arguments_and_result(self):
        class FakeAIMessage:
            def __init__(self, tool_calls, content=""):
                self.tool_calls = tool_calls
                self.content = content

        class FakeToolMessage:
            name = "list_inventory"
            content = {"sku": "PAPER-A4", "on_hand_units": 12}

        tree = ast.parse(self.sources[35])
        wanted = {"_gradio_content_text", "_text_from_content_blocks", "_format_agent_answer",
                  "_pretty_tool_result", "_append_trace_events", "_trace_markdown"}
        functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in wanted]
        namespace = {"json": json, "AIMessage": FakeAIMessage, "ToolMessage": FakeToolMessage}
        exec(compile(ast.Module(body=functions, type_ignores=[]), "trace-helpers", "exec"), namespace)

        events = []
        namespace["_append_trace_events"](
            events, FakeAIMessage([{"name": "list_inventory", "args": {"sku": "PAPER-A4"}}])
        )
        namespace["_append_trace_events"](events, FakeToolMessage())
        rendered = namespace["_trace_markdown"](events)

        self.assertEqual([event["kind"] for event in events], ["call", "result"])
        self.assertIn("list_inventory", rendered)
        self.assertIn("PAPER-A4", rendered)
        self.assertIn("12", rendered)

    def test_agent_answer_unwraps_text_and_formats_inventory_as_list(self):
        tree = ast.parse(self.sources[35])
        wanted = {"_gradio_content_text", "_text_from_content_blocks", "_format_agent_answer"}
        functions = [node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name in wanted]
        namespace = {"json": json}
        exec(compile(ast.Module(body=functions, type_ignores=[]), "answer-helpers", "exec"), namespace)
        wrapped = {
            "type": "text",
            "text": chr(10).join([
                "מלאי הביטחון לכל מוצר:",
                "| מוצר | מק״ט | מלאי ביטחון |",
                "|---|---|---:|",
                "| נייר צילום A4 | PAPER-A4 | 40 קופסאות |",
            ]),
            "id": "hidden-message-id",
            "phase": "final_answer",
        }
        rendered = namespace["_format_agent_answer"](wrapped)
        self.assertIn("**נייר צילום A4** (`PAPER-A4`) — **40 קופסאות**", rendered)
        self.assertNotIn("hidden-message-id", rendered)
        self.assertNotIn('"type"', rendered)


if __name__ == "__main__":
    unittest.main()
