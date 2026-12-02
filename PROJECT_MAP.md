# Project map

Updated 2026-12-02. This is a navigation guide, not an exhaustive inventory. Use `git ls-files` for tracked files and source code for exact behavior.

## Application structure

| Area | Important paths |
| --- | --- |
| Quickstart & orchestration | `demo.ps1`, `demo.md`, `launch.ps1`, `launch.py`, `scripts/bind_services.py`, `scripts/run_multiworker_cluster.py`, `scripts/launch_profiles.json` |
| Project settings & entry points | `campus/settings/`, `campus/urls.py`, `campus/asgi.py`, `campus/wsgi.py`, `campus/services.py`, `campus/channel_layers.py` |
| Account, sign-in, profile, directory | `accounts/models.py`, `accounts/forms.py`, `accounts/views.py`, `accounts/urls.py`, `accounts/middleware.py`, `accounts/demo.py` |
| Ride coordination (`COORDINATE`) | `coordinate/models.py`, `coordinate/services.py`, `coordinate/views.py`, `coordinate/urls.py`, `coordinate/consumers.py` |
| Stay coordination (`ACCOMMODATE`) | `accommodate/models.py`, `accommodate/services/`, `accommodate/views/`, `accommodate/urls.py`, `accommodate/api/` |
| Academic archive (`PERPETUATE`) | `perpetuate/models.py`, `perpetuate/scheme_data.py`, `perpetuate/services/`, `perpetuate/views.py`, `perpetuate/urls.py`, `LORE/` |
| REST API | `campus/api/urls.py`, `campus/api/views.py`, `campus/api/auth.py` |
| WebSocket routing | `campus/asgi.py`, `coordinate/routing.py`, `accounts/consumers.py`, `campus/consumers.py` |
| Staff operations | `campus/operations.py`, `templates/nexus/operations_dashboard.html` |
| Web interface | `templates/`, `static/css/`, `static/js/` |
| PWA | `static/manifest.json`, `static/sw.js`, root views in `campus/urls.py` |
| Deployment | `Dockerfile`, `docker-compose.yml`, `.env.example`, `.env.docker.example` |
| Load testing | `load-testing/` |

## Settings modules

- `campus.settings.base`: common application setup and environment schema.
- `campus.settings.dev`: local overrides (respects `REDIS_URL`, `CAMPUS_APP_PORT`, and optional `secrets_local.py`).
- `campus.settings.prod`: production environment validation (strict HTTPS/secret/origin checks).
- `campus.settings.test`: isolated test configuration (in-memory SQLite by default, or PostgreSQL when `ALLOW_POSTGRES_TESTS=1`).

## Useful URL sources

- Root routes: `campus/urls.py`
- Account routes: `accounts/urls.py`
- Ride routes: `coordinate/urls.py`
- Accommodation routes: `accommodate/urls.py`
- Perpetuate routes: `perpetuate/urls.py`
- API routes: `campus/api/urls.py`
- WebSocket routes: `coordinate/routing.py` and `campus/asgi.py`

See [README.md](README.md) for the `demo.ps1` fresh-clone quickstart, [demo.md](demo.md) for seeded demo accounts, [docs/API_REFERENCE.md](docs/API_REFERENCE.md) for endpoint groups, and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for runtime relationships.
