# Known-defect reproductions

Each test here proves that a defect in `docs/Known_Defects.md` **still exists**.
The test passes while the defect is present and fails once it is fixed.

When a defect is fixed:

1. Move its test out of this folder.
2. Invert the assertion so it checks the correct behaviour (regression test).
3. Update the defect status in `docs/Known_Defects.md`.

Do not mark these tests `xfail` or `skip` to hide a failure.

- `test_kd_unit.py`: needs no services.
- `test_kd_live.py`: needs the running stack (API, PostgreSQL, Redis), same as `tests/test_*_live.py`.
