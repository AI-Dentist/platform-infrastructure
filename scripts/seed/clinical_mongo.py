"""Emit a deterministic local-only clinical MongoDB demo plan as Extended JSON."""
import argparse
import datetime as dt
import json
import uuid


def uid(kind, index):
    return str(uuid.uuid5(uuid.NAMESPACE_URL, f'dental-demo-2026/{kind}/{index}'))

COLLECTIONS = ('historias_clinicas', 'odontogramas', 'odontograma_revisiones',
               'consultas_odontologicas')
SURFACES = ('VESTIBULAR', 'PALATINA_LINGUAL', 'MESIAL', 'DISTAL', 'OCLUSAL_INCISAL')


def generate(day):
    # 10:00 America/La_Paz (UTC-04:00), independent of the host timezone.
    date = {'$date': day.isoformat() + 'T14:00:00.000Z'}
    collections = {name: [] for name in COLLECTIONS}
    for i in range(1, 301):
        patient = uid('paciente', i)
        dentist = uid('odontologo', (i - 1) % 5 + 1)
        history = uid('clinical-v1/historia', i)
        chart = 'odo_' + uid('clinical-v1/odontograma', i)
        revision = 'rev_odo_' + uid('clinical-v1/revision', i)
        consultation = 'cons_' + uid('clinical-v1/consulta', i)
        field = dict(nombre=None, estado='NO_EVALUADO', detalle=None, registradoEn=None)
        antecedents = dict(enfermedadesCronicas=[], antecedentesMedicos=[], antecedentesFamiliares=[],
            antecedentesOdontologicos={name: dict(field) for name in
                ('tratamientoPrevio', 'protesisActual', 'sangradoGingival', 'bruxismo')})
        collections['historias_clinicas'].append(dict(_id=history, pacienteId=patient,
            odontologoResponsableId=dentist, estado='ACTIVA', antecedentes=antecedents,
            alergias=[], medicamentosActuales=[], observacionesGenerales='DEMO - datos ficticios no evaluados',
            version=1, creadoEn=date, actualizadoEn=date, historialCambios=[]))
        pieces = [dict(numeroFDI=10*q+p, estadoAnatomico='DESCONOCIDO',
            estadoEvaluacion='NO_EVALUADO', superficies={s: dict(superficie=s,
                condicion='NO_EVALUADA', evaluada=False) for s in SURFACES},
            tratamientosEstructurales=[], observaciones=None)
            for q in range(1, 9) for p in range(1, 9 if q <= 4 else 6)]
        collections['odontogramas'].append(dict(_id=chart, historiaClinicaId=history,
            pacienteId=patient, piezas=pieces, revisionActualId=revision, totalRevisiones=1,
            version=1, creadoEn=date, actualizadoEn=date, actualizadoPor=dentist))
        collections['odontograma_revisiones'].append(dict(_id=revision, odontogramaId=chart,
            historiaClinicaId=history, consultaId=None, numeroRevision=1,
            tipoRevision='NUEVA_OBSERVACION', revisionCorregidaId=None, aplicaAlEstadoActual=True,
            fechaRegistro=date, fechaObservacionClinica=date, registradoPor=dentist,
            motivoRevision='DEMO - inicializacion basal; posiciones no evaluadas',
            cambiosAplicados=[], snapshotPiezas=pieces))
        collections['consultas_odontologicas'].append(dict(_id=consultation,
            historiaClinicaId=history, pacienteId=patient, odontologoId=dentist, citaId=None,
            versionHistoriaReferenciada=1, snapshotRiesgoClinico=dict(alergiasCriticas=[],
                condicionesMedicas=[], medicacionHabitual=[], capturadoEn=date),
            fechaAtencion=date, cerradaEn=None, estado='EN_CURSO', motivoConsulta='DEMO - consulta ficticia',
            anamnesisActual=dict(descripcion='', tiempoEvolucion=None, escalaDolorEVA=None),
            exploracionFisica=dict(inspeccionExtraoral=None, inspeccionIntraoral='', hallazgosDentales=None),
            diagnosticos=[], procedimientosRealizados=[], serviciosFacturables=[], observacionesCobro=None,
            evolucionSOAP=dict(subjetivo=None, objetivo=None, analisis=None, plan=None),
            recomendaciones=None, motivoCancelacion=None, ultimoOutboxEventId=None,
            rechazoFacturacion=None, version=1, creadoEn=date, actualizadoEn=date,
            creadoPor=dentist, actualizadoPor=dentist))
    return collections


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--as-of', required=True, help='Explicit ISO date YYYY-MM-DD (America/La_Paz)')
    parser.add_argument('--dry-run', action='store_true', help='Print collection counts only')
    args = parser.parse_args()
    try:
        day = dt.date.fromisoformat(args.as_of)
        if day.isoformat() != args.as_of:
            raise ValueError('expected YYYY-MM-DD')
    except ValueError as exc:
        parser.error(f'invalid --as-of: {exc}')
    counts = {name: 300 for name in COLLECTIONS}
    if args.dry_run:
        output = counts
    else:
        output = dict(manifest=dict(schemaVersion=1, asOf=args.as_of, counts=counts),
                      collections=generate(day))
    print(json.dumps(output, sort_keys=True, separators=(',', ':')))


if __name__ == '__main__':
    main()
