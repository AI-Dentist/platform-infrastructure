import datetime as dt
from collections import Counter
import hashlib
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
import uuid

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / 'seed' / 'ms3_ml_demo.py'
ASOF = '2026-11-12'


def run(*args, cwd=None):
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=cwd,
                          text=True, capture_output=True, timeout=20)


class SeedCliTests(unittest.TestCase):
    def plan(self, date=ASOF):
        result = run('--as-of', date)
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        plan = json.loads(result.stdout)
        self.assertEqual(result.stdout, json.dumps(plan, sort_keys=True, separators=(',', ':'), ensure_ascii=False) + '\n')
        return plan

    def test_counts_hash_and_preview(self):
        plan = self.plan()
        body = {k: v for k, v in plan.items() if k != 'plan_sha256'}
        canonical = json.dumps(body, sort_keys=True, separators=(',', ':'), ensure_ascii=False).encode()
        self.assertEqual(plan['plan_sha256'], hashlib.sha256(canonical).hexdigest())
        self.assertEqual(plan['version'], 1)
        self.assertEqual(plan['plan_sha256'], 'a84504f16a612b77861c08f7643b13285d3fbf5b5460bc93b6d1d72406a996e0')
        self.assertEqual({k: len(v) for k, v in plan['tables'].items()},
                         {'citas': 30, 'insumos': 30, 'movimientos_stock': 120})
        result = run('--as-of', ASOF, '--dry-run')
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        references = {kind: sorted(str(uuid.uuid5(uuid.NAMESPACE_URL, f'dental-demo-2026/{kind}/{i}'))
                                      for i in range(1, count + 1))
                      for kind, count in [('paciente', 12), ('odontologo', 5), ('consultorio', 5)]}
        self.assertEqual(plan['references'], references)
        preview = {'counts': {'citas': 30, 'insumos': 30, 'movimientos_stock': 120},
                   'references': references, 'plan_sha256': plan['plan_sha256']}
        self.assertEqual(result.stdout, json.dumps(preview, sort_keys=True, separators=(',', ':'), ensure_ascii=False) + '\n')

    def test_determinism_ids_and_references(self):
        a, b, c = self.plan(), self.plan(), self.plan('2026-11-13')
        self.assertEqual(a, b)
        for table in a['tables']:
            ids = [r['id'] for r in a['tables'][table]]
            self.assertEqual(len(ids), len(set(ids)))
            self.assertEqual(ids, [r['id'] for r in c['tables'][table]])
        for kind, field in [('paciente', 'paciente_id'), ('odontologo', 'odontologo_id'), ('consultorio', 'consultorio_id')]:
            refs = a['references'][kind]
            self.assertEqual(set(refs), {r[field] for r in a['tables']['citas']})
            maximum = 300 if kind == 'paciente' else 5
            self.assertTrue(set(refs) <= {str(uuid.uuid5(uuid.NAMESPACE_URL, f'dental-demo-2026/{kind}/{i}')) for i in range(1, maximum + 1)})
        keys = [r['idempotency_key'] for r in a['tables']['citas']]
        self.assertEqual(len(set(keys)), 30)
        self.assertEqual(keys, [r['idempotency_key'] for r in c['tables']['citas']])
        self.assertFalse(set(r['id'] for r in a['tables']['citas']) & {str(uuid.uuid5(uuid.NAMESPACE_URL, f'dental-demo-2026/cita/{i}')) for i in range(1, 1401)})

    def test_appointment_shape_and_profiles(self):
        rows = self.plan()['tables']['citas']
        fields = {'id', 'idempotency_key', 'odontologo_id', 'consultorio_id', 'paciente_id', 'fecha_hora', 'estado', 'duracion_estimada_min', 'tipo_tratamiento', 'reservada_en'}
        self.assertEqual({r['estado'] for r in rows}, {'COMPLETADA', 'CANCELADA', 'NO_ASISTIO'})
        self.assertGreater(len({r['duracion_estimada_min'] for r in rows}), 1)
        counts = Counter(r['paciente_id'] for r in rows)
        self.assertEqual(sorted(counts.values()), [1] * 6 + [3] * 3 + [5] * 3)
        ratios = {sum(r['estado'] == 'COMPLETADA' for r in rows if r['paciente_id'] == patient) / count
                  for patient, count in counts.items()}
        self.assertGreater(len(ratios), 1)
        for r in rows:
            self.assertEqual(set(r), fields)
            self.assertLess(dt.datetime.fromisoformat(r['reservada_en']), dt.datetime.fromisoformat(r['fecha_hora']))
            self.assertLess(dt.date.fromisoformat(r['fecha_hora'][:10]), dt.date.fromisoformat(ASOF))
            self.assertTrue(r['fecha_hora'].endswith('-04:00'))
            self.assertIn('DEMO', r['tipo_tratamiento'])

    def test_inventory_history_and_shape(self):
        tables = self.plan()['tables']
        quantities, intervals = set(), set()
        for item in tables['insumos']:
            self.assertEqual(set(item), {'id', 'codigo', 'nombre', 'stock_actual', 'stock_minimo', 'unidad_medida', 'alerta_reposicion'})
            self.assertTrue(item['codigo'].startswith('DEMO-'))
            self.assertIn('DEMO', item['nombre'])
            self.assertEqual(item['alerta_reposicion'], item['stock_actual'] <= item['stock_minimo'])
            history = sorted((m for m in tables['movimientos_stock'] if m['insumo_id'] == item['id']), key=lambda m: m['fecha_hora'])
            self.assertEqual([m['tipo_movimiento'] for m in history], ['ENTRADA_COMPRA'] * 2 + ['SALIDA_PROCEDIMIENTO'] * 2)
            stock = 0
            for m in history:
                self.assertEqual(set(m), {'id', 'insumo_id', 'tipo_movimiento', 'cantidad', 'stock_anterior', 'stock_posterior', 'motivo', 'fecha_hora'})
                self.assertIn('DEMO', m['motivo'])
                self.assertTrue(m['fecha_hora'].endswith('-04:00'))
                self.assertGreater(m['cantidad'], 0)
                self.assertEqual(m['stock_anterior'], stock)
                stock += m['cantidad'] * (1 if m['tipo_movimiento'] == 'ENTRADA_COMPRA' else -1)
                self.assertGreaterEqual(stock, 0)
                self.assertEqual(m['stock_posterior'], stock)
            self.assertEqual(stock, item['stock_actual'])
            for m in history[2:]:
                self.assertTrue(1 <= (dt.date.fromisoformat(ASOF) - dt.date.fromisoformat(m['fecha_hora'][:10])).days <= 30)
            quantities.add(history[2]['cantidad'])
            intervals.add((dt.date.fromisoformat(history[1]['fecha_hora'][:10]) - dt.date.fromisoformat(history[0]['fecha_hora'][:10])).days)
        self.assertEqual(quantities, {3, 30, 250})
        self.assertEqual(intervals, {3, 14, 30})
        totals = Counter(sum(m['cantidad'] for m in tables['movimientos_stock']
                             if m['insumo_id'] == item['id'] and m['tipo_movimiento'] == 'SALIDA_PROCEDIMIENTO')
                         for item in tables['insumos'])
        self.assertEqual(totals, {5: 10, 60: 10, 500: 10})

    def test_rejected_arguments_and_help_no_files(self):
        with tempfile.TemporaryDirectory() as directory:
            usage = 'usage: ms3_ml_demo.py [-h] --as-of YYYY-MM-DD [--dry-run]\n'
            cases = [((), 'the following arguments are required: --as-of'),
                     (('--as-of', '2026-02-30'), 'argument --as-of: invalid or unsupported YYYY-MM-DD date'),
                     (('--as-of', '20261112'), 'argument --as-of: expected YYYY-MM-DD'),
                     (('--as-of', ASOF, '--unknown'), 'unrecognized arguments: --unknown')]
            for args, message in cases:
                result = run(*args, cwd=directory)
                self.assertEqual((result.returncode, result.stdout, result.stderr),
                                 (2, '', usage + 'ms3_ml_demo.py: error: ' + message + '\n'))
                self.assertEqual(list(pathlib.Path(directory).iterdir()), [])
            result = run('--help', cwd=directory)
            help_text = (usage + '\nGenerate a local deterministic MS3 DEMO plan; no file or cloud writes.\n\n'
                         'options:\n  -h, --help          show this help message and exit\n'
                         '  --as-of YYYY-MM-DD  required reference date\n'
                         '  --dry-run           print only counts, reference IDs and plan SHA-256\n')
            self.assertEqual((result.returncode, result.stdout, result.stderr), (0, help_text, ''))
            self.assertEqual(list(pathlib.Path(directory).iterdir()), [])


if __name__ == '__main__':
    unittest.main()
