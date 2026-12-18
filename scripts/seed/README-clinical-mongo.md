# Clinical Mongo demo plan (local only)

`python scripts/seed/clinical_mongo.py --as-of 2026-11-13 --dry-run` prints only collection counts. Remove `--dry-run` to print a deterministic Extended JSON plan to stdout. Supply an explicit `YYYY-MM-DD`; reuse it for identical bytes and externally computed SHA-256. No database connection, file write, loader or removal operation is performed. Dates represent 10:00 America/La_Paz in UTC BSON Extended JSON (`$date`).

The manifest has `schemaVersion`, `asOf` and per-collection `counts`; `collections` contains the documents. It includes 300 each of `historias_clinicas`, `odontogramas`, `odontograma_revisiones` and `consultas_odontologicas`: 1,200 documents, of which 900 are non-revision business records. UUIDv5 uses the shared `dental-demo-2026` patient/dentist identifiers and distinct `clinical-v1/` kinds for clinical IDs. History IDs are bare UUIDs; odontogram, revision and consultation IDs use `odo_<uuid>`, `rev_odo_<uuid>` and `cons_<uuid>` respectively, with deterministic UUIDv5 suffixes. References are planned, not verified against a target.

Everything is synthetic DEMO. Histories and odontograms are unevaluated, not negative or healthy findings. Risk snapshot arrays are empty because nothing was recorded, not a clinical clearance. Consultations are explicitly **EN_CURSO**, including when the chosen date is historical; they are not completed encounters. No AI studies, results, diagnoses, procedures, billable services or payments are fabricated.

Run `python -B -m unittest -v scripts/tests/test_seed_clinical_mongo.py` to check determinism, references, neutrality, ID formats, dates and CLI behavior.
