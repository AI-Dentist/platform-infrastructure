# Preview a synthetic MS3 dataset

From the repository root, run the generator with a fixed reference date:

```sh
python -B scripts/seed/ms3_ml_demo.py --as-of 2026-11-12 --dry-run
```

The JSON preview contains reference IDs, a SHA-256 digest of the plan, and counts for 30 appointments, 30 supplies and 120 stock movements. The same date produces the same plan.

Omit `--dry-run` to print the complete plan to standard output. Neither mode writes files or connects to a database or cloud service. The generated IDs do not establish that matching records exist in another service.

Run `python -B scripts/tests/test_seed_ms3_ml_demo.py` to check the digest, references, inventory arithmetic and CLI behavior.
