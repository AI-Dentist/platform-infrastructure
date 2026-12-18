import datetime
import json
import pathlib
import subprocess
import sys
import unittest
import uuid

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / 'seed' / 'clinical_mongo.py'
COUNTS = {name: 300 for name in ('historias_clinicas', 'odontogramas',
          'odontograma_revisiones', 'consultas_odontologicas')}


def run(*args):
    return subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True)


def uid(kind, i):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f'dental-demo-2026/{kind}/{i}'))


class ClinicalPlanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = run('--as-of', '2026-11-13')
        if cls.result.returncode == 0:
            cls.plan = json.loads(cls.result.stdout)

    def test_deterministic_counts_and_dry_run(self):
        self.assertEqual(self.result.returncode, 0, self.result.stderr)
        self.assertEqual(self.result.stderr, '')
        self.assertEqual(self.result.stdout, run('--as-of', '2026-11-13').stdout)
        self.assertEqual(self.plan['manifest']['counts'], COUNTS)
        self.assertEqual(self.plan['manifest']['schemaVersion'], 1)
        self.assertEqual(self.plan['manifest']['asOf'], '2026-11-13')
        self.assertEqual({k: len(v) for k, v in self.plan['collections'].items()}, COUNTS)
        dry = run('--as-of', '2026-11-13', '--dry-run')
        self.assertEqual((dry.returncode, dry.stderr), (0, ''))
        self.assertEqual(json.loads(dry.stdout), COUNTS)

    def test_references_neutrality_and_dates(self):
        self.assertEqual(self.result.returncode, 0, self.result.stderr)
        c = self.plan['collections']
        fdi = {10*q+p for q in range(1, 9) for p in range(1, 9 if q <= 4 else 6)}
        surfaces = {'VESTIBULAR', 'PALATINA_LINGUAL', 'MESIAL', 'DISTAL', 'OCLUSAL_INCISAL'}
        ids = set()
        for i, (h, o, r, v) in enumerate(zip(*(c[k] for k in COUNTS)), 1):
            patient, dentist = uid('paciente', i), uid('odontologo', (i-1)%5+1)
            for doc in (h, o, r, v):
                self.assertNotIn(doc['_id'], ids)
                ids.add(doc['_id'])
            self.assertEqual((h['pacienteId'], o['pacienteId'], v['pacienteId']), (patient,)*3)
            self.assertEqual((h['odontologoResponsableId'], o['actualizadoPor'], r['registradoPor'], v['odontologoId'], v['creadoPor'], v['actualizadoPor']), (dentist,)*6)
            self.assertEqual((o['historiaClinicaId'], r['historiaClinicaId'], v['historiaClinicaId']), (h['_id'],)*3)
            self.assertEqual((o['revisionActualId'], r['odontogramaId']), (r['_id'], o['_id']))
            self.assertEqual(r['snapshotPiezas'], o['piezas'])
            self.assertEqual({p['numeroFDI'] for p in o['piezas']}, fdi)
            self.assertEqual(len(o['piezas']), 52)
            for p in o['piezas']:
                self.assertEqual((p['estadoAnatomico'], p['estadoEvaluacion'], p['tratamientosEstructurales']), ('DESCONOCIDO', 'NO_EVALUADO', []))
                self.assertEqual(set(p['superficies']), surfaces)
                for key, value in p['superficies'].items():
                    self.assertEqual(value, {'superficie': key, 'condicion': 'NO_EVALUADA', 'evaluada': False})
            self.assertEqual((r['numeroRevision'], r['tipoRevision'], r['consultaId'], r['aplicaAlEstadoActual']), (1, 'NUEVA_OBSERVACION', None, True))
            for field in h['antecedentes']['antecedentesOdontologicos'].values():
                self.assertEqual(field, dict(nombre=None, estado='NO_EVALUADO', detalle=None, registradoEn=None))
            self.assertEqual((h['estado'], h['version'], v['estado'], v['cerradaEn']), ('ACTIVA', 1, 'EN_CURSO', None))
            self.assertIn('DEMO', v['motivoConsulta'])
            self.assertEqual((v['diagnosticos'], v['procedimientosRealizados'], v['serviciosFacturables']), ([], [], []))
            dates = [h['creadoEn'], h['actualizadoEn'], o['creadoEn'], o['actualizadoEn'], r['fechaRegistro'], r['fechaObservacionClinica'], v['fechaAtencion'], v['creadoEn'], v['actualizadoEn'], v['snapshotRiesgoClinico']['capturadoEn']]
            self.assertEqual(len({d['$date'] for d in dates}), 1)
            for d in dates:
                self.assertEqual(set(d), {'$date'})
                self.assertEqual(datetime.datetime.fromisoformat(d['$date'].replace('Z', '+00:00')).utcoffset(), datetime.timedelta(0))

    def test_canonical_clinical_ids_and_references(self):
        self.assertEqual(self.result.returncode, 0, self.result.stderr)
        c = self.plan['collections']
        for i, (h, o, r, v) in enumerate(zip(*(c[k] for k in COUNTS)), 1):
            history = uid('clinical-v1/historia', i)
            chart = 'odo_' + uid('clinical-v1/odontograma', i)
            revision = 'rev_odo_' + uid('clinical-v1/revision', i)
            consultation = 'cons_' + uid('clinical-v1/consulta', i)
            self.assertEqual((h['_id'], o['_id'], r['_id'], v['_id']),
                             (history, chart, revision, consultation))
            self.assertEqual((o['revisionActualId'], r['odontogramaId']), (revision, chart))
            self.assertEqual((o['historiaClinicaId'], r['historiaClinicaId'], v['historiaClinicaId']),
                             (history, history, history))
            self.assertIsNone(r['consultaId'])

    def test_invalid_date_no_stdout(self):
        for date in ('2026-02-30', 'invalid', '20261113'):
            result = run('--as-of', date)
            self.assertEqual(result.returncode, 2)
            self.assertEqual(result.stdout, '')
            self.assertIn('error:', result.stderr)

    def test_help(self):
        result = run('--help')
        self.assertEqual((result.returncode, result.stderr), (0, ''))
        self.assertIn('--as-of', result.stdout)
        self.assertIn('--dry-run', result.stdout)


if __name__ == '__main__':
    unittest.main()
