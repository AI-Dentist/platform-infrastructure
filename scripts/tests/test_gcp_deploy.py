"""Static checks for the Azure-to-GCP clinical gateway."""
import json
import re
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_deploy_config import locations

ROOT = Path(__file__).resolve().parents[2]


class GcpArtifactsTest(unittest.TestCase):
    def test_compose_and_inactive_workflow(self):
        text = (ROOT / 'deploy/gcp/compose.yml').read_text()
        for value in ('network_mode: host', 'quay.io/keycloak/keycloak:26.8.1',
                      'start --import-realm', 'docker.n8n.io/n8nio/n8n:2.47.2',
                      '127.0.0.1:8081:8080', '127.0.0.1:5678:5678',
                      'N8N_SECURE_COOKIE: "true"', 'N8N_ENCRYPTION_KEY:',
                      'WEBHOOK_URL: https://n8n.35-237-1-132.sslip.io/'):
            self.assertIn(value, text)
        self.assertNotIn('start-dev', text)
        self.assertNotIn('ports:', text.split('  keycloak-db:')[1].split('  keycloak:')[0])
        workflow = json.loads((ROOT / 'automation/n8n/workflows/n8n-workflow-multicanal.json').read_text())
        self.assertFalse(workflow['active'])
        self.assertIn('import:workflow', text)
        self.assertIn('.multicanal-imported', text)
        for service, binding in (('keycloak', '127.0.0.1:8081:8080'), ('n8n', '127.0.0.1:5678:5678')):
            block = re.split(r'\n  [a-z][a-z0-9-]*:\n', text.split('  ' + service + ':\n', 1)[1], maxsplit=1)[0]
            ports = re.findall(r'^      - "([^\"]+)"', block, re.M)
            self.assertEqual(ports, [binding])
        self.assertNotIn('6443:', text)

    def test_supervisor_telegram_workflow_import_and_env(self):
        text = (ROOT / 'deploy/gcp/compose.yml').read_text(encoding='utf-8')
        workflow_path = ROOT / 'automation/n8n/workflows/supervisor-telegram.json'
        self.assertTrue(workflow_path.exists(), 'supervisor-telegram.json is missing')
        workflow = json.loads(workflow_path.read_text(encoding='utf-8'))
        self.assertIs(workflow['active'], False)
        import_block = text.split('  n8n-import:\n', 1)[1].split('\n  n8n:\n', 1)[0]
        self.assertIn('.multicanal-imported', import_block)
        self.assertIn('.supervisor-telegram-imported', import_block)
        self.assertIn('/workflow/supervisor-telegram.json', import_block)
        n8n_block = text.split('\n  n8n:\n', 1)[1].split('\nvolumes:\n', 1)[0]
        self.assertIn('ERP_SUPERVISOR_TELEGRAM_CHAT_ID: ${ERP_SUPERVISOR_TELEGRAM_CHAT_ID:-}', n8n_block)
        self.assertNotIn('ERP_SUPERVISOR_WEBHOOK_SECRET:', n8n_block)
        self.assertNotIn('SUPERVISOR_CHAT_ID:', n8n_block)
        self.assertIn('N8N_BLOCK_ENV_ACCESS_IN_NODE: "false"', n8n_block)  # Existing multichannel setting.
        self.assertNotRegex(text, r'\b\d{8,10}:[A-Za-z0-9_-]{30,}\b')

    def test_importer_stops_and_resumes_at_the_failed_step(self):
        text = (ROOT / 'deploy/gcp/compose.yml').read_text(encoding='utf-8')
        block = text.split('  n8n-import:\n', 1)[1].split('\n  n8n:\n', 1)[0]
        command = re.search(r'^    command: (.+)$', block, re.M)[1]
        # Execute the Compose shell body with synthetic paths and local command stubs only.
        command = command.replace('/home/node/.n8n/', './').replace('/workflow/', './')
        flag, script = shlex.split(command)
        self.assertEqual(flag, '-c')
        self.assertNotIn('/home/', script)
        self.assertNotIn('/workflow/', script)
        stub = '''
            n8n() {
                [ "$1" = import:workflow ] || return 99
                input=${2#--input=./}
                printf '%s\\n' "$input" >> calls
                if [ "$input" = "$import_failure" ]; then return 17; fi
            }
            touch() {
                if [ "$1" = "$marker_failure" ]; then return 23; fi
                : > "$1"
            }
        '''
        first, second = 'n8n-workflow-multicanal.json', 'supervisor-telegram.json'
        first_marker, second_marker = '.multicanal-imported', '.supervisor-telegram-imported'
        for failed_import, failed_marker, expected_status, attempted, saved in (
            (first, '', 17, [first], []),
            (second, '', 17, [first, second], [first_marker]),
            ('', './' + first_marker, 23, [first], []),
            ('', './' + second_marker, 23, [first, second], [first_marker]),
        ):
            with self.subTest(failed_import=failed_import, failed_marker=failed_marker), \
                 tempfile.TemporaryDirectory() as scratch:
                root = Path(scratch)

                def verify(import_failure, marker_failure, status, calls, markers):
                    proc = subprocess.run(['sh', flag, 'import_failure=$1; marker_failure=$2;\n' + stub + script,
                                           'importer', import_failure, marker_failure],
                                          cwd=root, capture_output=True, timeout=15)
                    log = root / 'calls'
                    self.assertEqual((proc.returncode, proc.stdout, proc.stderr,
                                      log.read_text().splitlines() if log.exists() else [],
                                      sorted(p.name for p in root.glob('.*-imported'))),
                                     (status, b'', b'', calls, markers))

                verify(failed_import, failed_marker, expected_status, attempted, saved)
                resumed = attempted + ([second] if saved else [first, second])
                verify('', '', 0, resumed, [first_marker, second_marker])
                verify('', '', 0, resumed, [first_marker, second_marker])

    def test_realm_contract(self):
        realm = json.loads((ROOT / 'identity/keycloak/dental-erp-realm.json').read_text())
        self.assertEqual(realm['realm'], 'dental-erp')
        self.assertNotIn('users', realm)
        self.assertEqual({r['name'] for r in realm['roles']['realm']},
                         {'ADMIN', 'ODONTOLOGO', 'RECEPCIONISTA', 'CAJERO', 'PACIENTE'})
        clients = {c['clientId']: c for c in realm['clients']}
        for client in clients.values():
            self.assertTrue(client['publicClient'])
            self.assertEqual(client['attributes']['pkce.code.challenge.method'], 'S256')
            self.assertNotIn('*', ''.join(client['redirectUris'] + client['webOrigins']))
        self.assertEqual(clients['mf-erp']['redirectUris'], ['https://20-83-242-208.sslip.io/auth/callback'])
        self.assertEqual(clients['dental-mobile']['redirectUris'], ['dentalmobile://auth'])
        for cid in ('mf-erp', 'dental-mobile'):
            audiences = {
                m['config']['included.custom.audience']
                for m in clients[cid]['protocolMappers']
                if m['protocolMapper'] == 'oidc-audience-mapper'
            }
            self.assertEqual(audiences, {'ms-erp', 'ms2-clinico-ia', 'ms3-agenda-stock'})
            attr_mappers = [
                m for m in clients[cid]['protocolMappers']
                if m['protocolMapper'] == 'oidc-usermodel-attribute-mapper'
                and m['config'].get('claim.name') == 'paciente_id'
            ]
            self.assertEqual(len(attr_mappers), 1)
            self.assertEqual(attr_mappers[0]['config']['user.attribute'], 'paciente_id')
            self.assertEqual(attr_mappers[0]['config']['access.token.claim'], 'true')

    def test_k3s_edge_and_issuer(self):
        manifests = '\n'.join(p.read_text() for p in (ROOT / 'k8s').glob('*.yml'))
        caddy = (ROOT / 'deploy/gcp/Caddyfile').read_text()
        for value in ('kind: StatefulSet', 'image: mongo:7.0', 'clusterIP: None',
                      '--replSet', 'pacienteId: 1, fechaInferencia: -1',
                      'odontologoId: 1, estado: 1', 'livenessProbe:', 'readinessProbe:',
                      'imagePullPolicy: Never', 'minReplicas: 1', 'maxReplicas: 3',
                      'averageUtilization: 70'):
            self.assertIn(value, manifests)
        for ip in re.findall(r'clusterIP: (10\.43\.\d+\.\d+)', manifests):
            self.assertIn(ip, caddy)
        self.assertEqual(len(re.findall(r'clusterIP: 10\.43\.\d+\.\d+', manifests)), 2)
        self.assertNotIn('NodePort', manifests)
        self.assertIn('remote_ip 20.83.242.208', caddy)
        self.assertIn('respond 403', caddy)
        self.assertIn('25MB', caddy)
        self.assertEqual(manifests.count('minReplicas: 1'), 2)
        self.assertEqual(manifests.count('maxReplicas: 3'), 2)
        self.assertEqual(manifests.count('averageUtilization: 70'), 2)
        for probe in ('/api/expediente/health', '/api/expediente/health/ready', '/health'):
            self.assertIn(probe, manifests)
        self.assertEqual(manifests.count('livenessProbe:'), 2)
        self.assertEqual(manifests.count('readinessProbe:'), 2)
        self.assertNotIn('hostPort:', manifests)
        issuer = 'https://auth.35-237-1-132.sslip.io/realms/dental-erp'
        files = [ROOT / 'deploy/README.md', ROOT / 'deploy/azure/env.template',
                 ROOT / 'deploy/aws/env.template', ROOT / 'k8s/ms2-env.secret.template']
        found = set()
        for path in files:
            found.update(re.findall(r'https://auth\.35-237-1-132\.sslip\.io/realms/[a-z0-9-]+', path.read_text()))
        self.assertEqual(found, {issuer})


class GcpGatewayTest(unittest.TestCase):
    def test_clinical_proxy_preserves_security_and_routing(self):
        text = (ROOT / 'deploy/azure/gateway.conf.template').read_text(encoding='utf-8')
        body = locations(text)['/api/expediente/']
        for directive in (
            'if ($erp_preflight_denied) { return 403; }',
            'if ($erp_preflight_ok) { return 204; }',
            'client_max_body_size 25M;',
            'proxy_set_header Host 35-237-1-132.sslip.io;',
            'proxy_set_header X-Dev-User "";',
            'proxy_ssl_server_name on;',
            'proxy_ssl_name 35-237-1-132.sslip.io;',
            'proxy_ssl_verify on;',
            'proxy_ssl_trusted_certificate /etc/ssl/certs/ca-certificates.crt;',
            'proxy_pass $gcp_edge;',
        ):
            self.assertIn(directive, body)
        self.assertIn('set $gcp_edge https://35-237-1-132.sslip.io;', text)
        self.assertNotIn('return 503', body)
