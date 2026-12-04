# Team Collaboration & Git Workflow

## Branches
- `main`: Stable, demo-ready releases only.
- `develop`: Integration branch where team features are merged and tested.
- `feature/voice-lakshith`: Lakshith's voice & parser work.
- `feature/controller-koushik`: Koushik's ADB & calibration work.
- `feature/vision-saaketh`: Saaketh's CV & template matching work.

## Rules
1. Do not modify `backend/models.py` or `docs/API_CONTRACT.md` without coordinating with the team.
2. Always run `python -m pytest -v` and `python scripts\smoke_test.py` before merging into `develop`.
3. Keep commits focused on your owned module.
