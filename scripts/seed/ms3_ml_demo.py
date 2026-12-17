#!/usr/bin/env python3
"""Create a local, deterministic MS3 demo manifest; never contact a service."""
import argparse
import datetime as dt
import hashlib
import json
import random
import re
import uuid

SEED = 2026


def identifier(kind, index, batch=True):
    prefix = 'dental-demo-2026/ml-v1' if batch else 'dental-demo-2026'
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f'{prefix}/{kind}/{index}'))


def parse_date(value):
    if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        raise argparse.ArgumentTypeError('expected YYYY-MM-DD')
    try:
        date = dt.date.fromisoformat(value)
        # Generation looks back at most 200 days.
        date - dt.timedelta(days=200)
    except (ValueError, OverflowError):
        raise argparse.ArgumentTypeError('invalid or unsupported YYYY-MM-DD date') from None
    return date


def timestamp(day, hour=9):
    return f'{day.isoformat()}T{hour:02d}:00:00-04:00'


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def generate(as_of):
    rng = random.Random(SEED)
    citas, insumos, movements = [], [], []
    refs = {'paciente': set(), 'odontologo': set(), 'consultorio': set()}
    states = ['COMPLETADA', 'COMPLETADA', 'COMPLETADA', 'CANCELADA', 'NO_ASISTIO']
    patients = [number for number, count in [(1, 5), (2, 5), (3, 5), (4, 3), (5, 3), (6, 3),
                                              (7, 1), (8, 1), (9, 1), (10, 1), (11, 1), (12, 1)]
                for _ in range(count)]
    for i in range(1, 31):
        day = as_of - dt.timedelta(days=2 + i * 5)
        patient = identifier('paciente', patients[i - 1], False)
        dentist = identifier('odontologo', (i - 1) % 5 + 1, False)
        office = identifier('consultorio', (i - 1) % 5 + 1, False)
        for kind, value in [('paciente', patient), ('odontologo', dentist), ('consultorio', office)]:
            refs[kind].add(value)
        citas.append({
            'id': identifier('cita', i), 'idempotency_key': identifier('cita-key', i),
            'paciente_id': patient, 'odontologo_id': dentist, 'consultorio_id': office,
            'fecha_hora': timestamp(day, 8 + i % 8), 'estado': states[(i - 1) % len(states)],
            'duracion_estimada_min': [20, 30, 45][i % 3],
            'tipo_tratamiento': ['DEMO control', 'DEMO limpieza', 'DEMO restauracion'][i % 3],
            'reservada_en': timestamp(day - dt.timedelta(days=2 + i % 14)),
        })
        level = (i - 1) % 3 + 1
        withdrawals = [[3, 2], [30, 30], [250, 250]][level - 1]
        purchases = [sum(withdrawals) + rng.randrange(1, 6), sum(withdrawals) + rng.randrange(1, 6)]
        interval = [3, 14, 30][level - 1]
        days = [as_of - dt.timedelta(days=60),
                as_of - dt.timedelta(days=60 - interval),
                as_of - dt.timedelta(days=20),
                as_of - dt.timedelta(days=3)]
        item_id = identifier('insumo', i)
        stock = 0
        for j, (day, amount) in enumerate(zip(days, purchases + withdrawals), 1):
            previous = stock
            stock += amount if j <= 2 else -amount
            movements.append({
                'id': identifier('movimiento', (i - 1) * 4 + j), 'insumo_id': item_id,
                'tipo_movimiento': 'ENTRADA_COMPRA' if j <= 2 else 'SALIDA_PROCEDIMIENTO',
                'cantidad': amount, 'stock_anterior': previous, 'stock_posterior': stock,
                'motivo': 'DEMO compra' if j <= 2 else 'DEMO procedimiento',
                'fecha_hora': timestamp(day),
            })
        minimum = 10 * level + (i % 4) * 5
        insumos.append({
            'id': item_id, 'codigo': f'DEMO-ML-{i:03d}', 'nombre': f'DEMO insumo {i:02d}',
            'stock_actual': stock, 'stock_minimo': minimum, 'unidad_medida': 'Unidades',
            'alerta_reposicion': stock <= minimum,
        })
    body = {
        'version': 1, 'as_of': as_of.isoformat(), 'seed': SEED,
        'references': {key: sorted(values) for key, values in refs.items()},
        'tables': {'citas': citas, 'insumos': insumos, 'movimientos_stock': movements},
    }
    return {**body, 'plan_sha256': hashlib.sha256(canonical(body).encode('utf-8')).hexdigest()}


def main():
    parser = argparse.ArgumentParser(prog='ms3_ml_demo.py', description='Generate a local deterministic MS3 DEMO plan; no file or cloud writes.')
    parser.add_argument('--as-of', required=True, type=parse_date, metavar='YYYY-MM-DD', help='required reference date')
    parser.add_argument('--dry-run', action='store_true', help='print only counts, reference IDs and plan SHA-256')
    args = parser.parse_args()
    plan = generate(args.as_of)
    if args.dry_run:
        plan = {'counts': {name: len(rows) for name, rows in plan['tables'].items()},
                'references': plan['references'], 'plan_sha256': plan['plan_sha256']}
    print(canonical(plan))


if __name__ == '__main__':
    main()
