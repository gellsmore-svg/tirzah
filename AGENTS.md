# Working on Tirzah

Tirzah gives a mind or a model memory that stays faithful to its sources. It is useful by itself. [Abigail](https://github.com/gellsmore-svg/Abigail) and
[Jethro](https://github.com/gellsmore-svg/Jethro) are among its present or intended consumers.

Read [BUILD-NEXT.md](BUILD-NEXT.md) for the current direction. It is the only one. [`docs/history/`](docs/history) holds earlier
directions, which explain decisions and give no instructions.

## Principles

- Keep evidence, its revisions and its history exact. Retrieval returns evidence, not a conclusion.
- Two stores exist: the MongoDB product, and the file-based semantic store that Abigail uses. A change to one does not cover the other.
- Start from the latest `main` and open a pull request. Graham decides merges to `main`. Do not force-push or reset others' work.
- Change the product model only through SCL's model service. Never claim an approval that nobody gave.
- Say what was really run, and keep failed attempts. Add no unattended work or recurring model cost without being asked.

## Checks

```bash
python -m pip install -e ".[dev]" "ruff>=0.4,<0.16"
ruff check src tests
pytest -q
```
