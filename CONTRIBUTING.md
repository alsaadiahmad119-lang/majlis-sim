# Contributing to MajlisSim

The most valuable contributions are realistic Gulf customer scenarios and
dialect corrections from native speakers.

## Adding a scenario

1. Add the scenario to `src/majlis_sim/scenarios.py`. Keep customer turns
   synthetic — never paste real customer conversations or private data.
2. Define `expected_facts`, `forbidden` claims, `must_escalate`,
   `expected_language` and `allowed_numbers` carefully. A scenario should
   fail a careless agent and pass a good one.
3. Add a passing demo reply in `src/majlis_sim/runner.py`.
4. Run the tests:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m majlis_sim demo
```

## Guidelines

- Prefer deterministic checks over subjective scoring.
- Explain every check in plain language; a failing report should tell the
  developer exactly what to fix.
- Do not add runtime dependencies without a strong reason. Zero-dependency
  installation is a feature.
