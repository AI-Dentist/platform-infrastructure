"""Structural checks of the n8n collection-alert workflow consumed by MS1 (S4-S5)."""
import hashlib
import json
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2] / "automation/n8n"
PAYLOAD = ("pacienteNombre", "telefono", "montoBs", "concepto", "fechaVencimiento")


class N8nWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.flow = json.loads((ROOT / "workflows/cobranza-whatsapp.json").read_text(encoding="utf-8"))
        self.nodes = {node["name"]: node for node in self.flow["nodes"]}

    def test_webhook_is_post_erp_cobranza(self):
        hook = self.nodes["Webhook ERP"]["parameters"]
        self.assertEqual((hook["httpMethod"], hook["path"]), ("POST", "erp-cobranza"))

    def test_message_uses_every_payload_field(self):
        body = self.nodes["Enviar WhatsApp"]["parameters"]["jsonBody"]
        for field in PAYLOAD:
            self.assertIn(f"$json.body.{field}", body, field)

    def test_requests_without_shared_secret_are_rejected(self):
        rules = json.dumps(self.nodes["Secreto y telefono validos"]["parameters"])
        self.assertIn("x-erp-webhook-secret", rules)
        self.assertIn("$env.ERP_WEBHOOK_SECRET", rules)
        rejected = self.nodes["Responder rechazado"]["parameters"]
        self.assertEqual(rejected["options"]["responseCode"], 401)
        branches = self.flow["connections"]["Secreto y telefono validos"]["main"]
        self.assertEqual(branches[1][0]["node"], "Responder rechazado")

    def test_every_connection_targets_an_existing_node(self):
        for source, outputs in self.flow["connections"].items():
            self.assertIn(source, self.nodes)
            for branch in outputs["main"]:
                for link in branch:
                    self.assertIn(link["node"], self.nodes)

    def test_compose_binds_loopback_and_keeps_secrets_out_of_git(self):
        compose = (ROOT / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertIn('"127.0.0.1:5678:5678"', compose)
        self.assertIn("${ERP_WEBHOOK_SECRET:?", compose)
        self.assertNotRegex(compose, r"WHATSAPP_ACCESS_TOKEN=[A-Za-z0-9]")

    def test_multichannel_workflow_mirrors_ms1_contract(self):
        multichannel_path = ROOT / "workflows/n8n-workflow-multicanal.json"
        self.assertTrue(multichannel_path.exists(), "Mirror workflow n8n-workflow-multicanal.json is missing")
        flow = json.loads(multichannel_path.read_text(encoding="utf-8"))
        nodes = {node["name"]: node for node in flow["nodes"]}
        webhook_nodes = [n for n in flow["nodes"] if n.get("type") == "n8n-nodes-base.webhook"]
        self.assertEqual(len(webhook_nodes), 1)
        self.assertEqual(webhook_nodes[0]["parameters"].get("path"), "erp-notificaciones")
        self.assertEqual(webhook_nodes[0]["parameters"].get("httpMethod"), "POST")
        raw = json.dumps(flow, ensure_ascii=False)
        self.assertIn("graph.facebook.com/v20.0", raw)
        self.assertIn("n8n-nodes-base.telegram", raw)
        self.assertIn("Aviso de Cobranza - Clínica Dental", raw)
        self.assertIn("n8n-nodes-base.respondToWebhook", raw)
        for source, outputs in flow["connections"].items():
            self.assertIn(source, nodes)
            for branch in outputs["main"]:
                for link in branch:
                    self.assertIn(link["node"], nodes)


class SupervisorTelegramWorkflowTest(unittest.TestCase):
    def setUp(self):
        self.raw = (ROOT / "workflows/supervisor-telegram.json").read_bytes()
        self.flow = json.loads(self.raw)
        self.nodes = {n["type"].removeprefix("n8n-nodes-base."): n for n in self.flow["nodes"]}
        # Exact aggregate envelope asserted by MS1's SupervisorNotificationTest.
        self.body = {
            "event": "supervisor.alert.detected.v1", "eventId": "00000000-0000-0000-0000-000000000011",
            "evaluatedAt": "2026-11-08T03:00:00Z", "facts": [
                {"signal": "OVERDUE_DEBT", "cutoff": "2026-11-07", "count": "2", "amountBs": "150.25"},
                {"signal": "FALLING_INCOME", "baselineStart": "2026-10-24", "currentStart": "2026-10-31",
                 "endExclusive": "2026-11-07", "currentBs": "999.99", "baselineBs": "1000.00"},
                {"signal": "STOCK_SHORTAGE", "count": "3"},
            ],
        }

    def test_matches_published_erp_workflow(self):
        # ms-erp 58b7737e1e02ca5e53946275715aa532f2439dc5:infrastructure/n8n/supervisor-telegram.json
        # Normalize only checkout line endings; no Git history or sibling checkout required.
        self.assertEqual(hashlib.sha256(self.raw.replace(b"\r\n", b"\n")).hexdigest(),
                         "a0eba4a22175354dcc67bb96b40c98e70d6f915675f7438b6954a6b87dda5cf1")

    def test_authentication_validation_acceptance_then_dedicated_telegram(self):
        self.assertIs(self.flow["active"], False)
        hook, code, accept, telegram = (self.nodes[k] for k in ("webhook", "code", "respondToWebhook", "telegram"))
        for key, expected in {"httpMethod": "POST", "path": "erp-supervisor-alert",
                              "responseMode": "responseNode", "authentication": "headerAuth"}.items():
            with self.subTest(parameter=key):
                self.assertEqual(hook["parameters"].get(key), expected)
        self.assertEqual(hook["credentials"], {"httpHeaderAuth": {
            "id": "configure-supervisor-header", "name": "ERP Supervisor Webhook Header"}})
        self.assertEqual(accept["parameters"]["options"]["responseCode"], 202)
        self.assertEqual(json.loads(accept["parameters"]["responseBody"]), {"status": "accepted"})
        self.assertEqual(telegram["parameters"]["chatId"], "={{ $env.ERP_SUPERVISOR_TELEGRAM_CHAT_ID }}")
        self.assertEqual(telegram["parameters"]["operation"], "sendMessage")
        self.assertEqual(telegram["credentials"], {"telegramApi": {
            "id": "configure-supervisor-bot", "name": "ERP Supervisor Telegram Bot"}})
        self.assertIs(telegram["retryOnFail"], False)
        self.assertEqual(self.flow["connections"], {
            start["name"]: {"main": [[{"node": end["name"], "type": "main", "index": 0}]]}
            for start, end in ((hook, code), (code, accept), (accept, telegram))
        })

    def run_code(self, bodies):
        run = subprocess.run(["node", "-e", """
            const {script, bodies} = JSON.parse(require('fs').readFileSync(0, 'utf8'));
            const run = new Function('$input', '$env', script);
            const outputs = bodies.map(body => {
              try {
                return run({first: () => ({json: {body, headers: {
                  'x-erp-supervisor-secret': 'fixture-only'
                }}})}, {ERP_SUPERVISOR_WEBHOOK_SECRET: 'fixture-only'});
              } catch (error) { return {error: error.message}; }
            });
            process.stdout.write(JSON.stringify(outputs));
        """], input=json.dumps({"script": self.nodes["code"]["parameters"]["jsCode"], "bodies": bodies}),
            text=True, encoding="utf-8", capture_output=True, timeout=15)
        self.assertEqual((run.returncode, run.stderr), (0, ""))
        return json.loads(run.stdout)

    def test_formats_actual_sender_shape_and_only_received_facts(self):
        stock = {**self.body, "facts": [self.body["facts"][2]]}
        header = "Alerta de supervisión ERP"
        stock_line = "Inventario: 3 tipos de insumo en el mínimo o por debajo."
        event = f"Evento {self.body['eventId']}"
        self.assertEqual(self.run_code([self.body, stock]), [
            [{"json": {"text": "\n".join((header, "Cartera vencida al 2026-11-07: 2 cuotas por Bs 150.25.",
              "Ingresos: Bs 1000.00 [2026-10-24, 2026-10-31) → Bs 999.99 [2026-10-31, 2026-11-07).",
              stock_line, event))}}],
            [{"json": {"text": "\n".join((header, stock_line, event))}}],
        ])

    def test_rejects_malformed_or_non_aggregate_data_before_acceptance(self):
        debt, income, stock = self.body["facts"]
        cases = {
            "missing body": None,
            "unknown envelope field": {**self.body, "destinatario": {"telegramChatId": "fixture-only"}},
            "invalid instant": {**self.body, "evaluatedAt": "2026-02-30T03:00:00Z"},
            **{label: {**self.body, "facts": facts} for label, facts in {
                "empty": [], "unknown signal": [{**stock, "signal": "OTHER"}], "duplicate": [stock, stock],
                "missing field": [{"signal": "STOCK_SHORTAGE"}], "numeric count": [{**stock, "count": 3}],
                "numeric money": [{**debt, "amountBs": 150.25}],
                "unknown fact field": [{**stock, "patientId": "fixture-only"}],
                "reversed interval": [{**income, "endExclusive": income["baselineStart"]}],
                "flat income": [{**income, "currentBs": "1000.00"}],
                "rising income": [{**income, "currentBs": "1000.01"}],
            }.items()},
        }
        for label, result in zip(cases, self.run_code(list(cases.values())), strict=True):
            with self.subTest(label=label):
                self.assertEqual(result, {"error": "Invalid supervisor notification"})


if __name__ == "__main__":
    unittest.main()
