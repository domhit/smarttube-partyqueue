# Mitwirken

- `main`: getesteter stabiler Stand; `develop`: laufende Entwicklung. Feature-Branches `feature/...`, Fixes `fix/...`.
- Lokale Tests: `python -m py_compile app/*.py`, `node --check app/static/host.js`, `node --check app/static/guest.js`, `node --check userscript/partyqueue.user.js`, `pytest -q`.
- Vor PR: `/api/health`, Host-/Gastansicht, Datenbankmigration und bei Playback-Änderungen die Diagnose prüfen. Keine Secrets oder realen Gästedaten hochladen.
- PR enthält Ziel, technische Änderung, Tests und gegebenenfalls Screenshots. Commit-Nachrichten bevorzugt nach Conventional Commits (`fix:`, `feat:`, `docs:`, `chore:`).
