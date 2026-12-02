# Campus Nexus

Campus Nexus is a student community platform built for NIT Srinagar. It brings together three live modules alongside student accounts, messaging, REST APIs, and ASGI WebSockets:

- **COORDINATE** (`/coordinate/`): Campus ride-sharing and intercity commute coordination.
- **ACCOMMODATE** (`/accommodate/`): Peer flatmate & PG stay groups for outstation internships and travel.
- **PERPETUATE** (`/perpetuate/`): Academic legacy & study vault with canonical 2023-onwards curriculum mapping, PYQs (`MidSem`, `EndSem`, `Quiz`), notes, SHA-256 deduplicated uploads (up to 100 MB/file), Google Drive link support, Study Lists, student-proposed course aliases, moderation, and the Trailblazers Hall of Fame.

> Documentation updated on 2026-12-02. See [demo.md](demo.md) for pre-seeded demo credentials and [docs/README.md](docs/README.md) for architecture and deployment references.

## What is here

- Student account applications, sign-in, 2FA, WebAuthn passkeys, privacy controls, direct messages, and directory search (`accounts/`).
- Ride sharing (`coordinate/`), stay groups (`accommodate/`), and academic resources & curriculum (`perpetuate/` + `LORE/`).
- Sandboxed Guest Demo mode (`GUEST_DEMO`) and PERPETUATE top-10 public showcase gating.
- Django REST endpoints under `/api/v1/`, Progressive Web App assets (`manifest.json`, `sw.js`), Web Push, and ASGI WebSockets (`campus/asgi.py`).

## Quickstart After Cloning (Recommended: `demo.ps1`)

On **Windows (PowerShell)**, you do not need to set up Python virtualenvs, `.env`, PostgreSQL databases, migrations, static files, or seed data manually. Run the single-command bootstrapper from the repository root:

```powershell
git clone https://github.com/Abdus-Samad-Saiyed/Campus-Nexus.git
cd Campus-Nexus
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
.\demo.ps1
```

### What `demo.ps1` does automatically

1. **Virtualenv & Packages:** Creates `venv/` (Python 3.12+) and installs `requirements.txt` with live `pip` download progress bars and ETAs.
2. **Environment File:** Copies `.env.example` to `.env` and generates a fresh `DJANGO_SECRET_KEY` (preserving any existing `.env`).
3. **PostgreSQL Check & Provisioning:** Verifies local PostgreSQL connectivity (starting the service or offering `winget` install if missing), creates the local app role (`campus_admin`) and both `campus_nexus` and `campus_guest_demo` databases if absent.
4. **Migrations & Static Assets:** Applies Django migrations on `default` and `guest_demo`, and runs `collectstatic`.
5. **Demo Data & Guide:** Seeds the `240` Bachelors cohort accounts (`2024–2028 × 8 branches × M/F`), `10` paired test/admin accounts, sample rides/stays/notices/chats, all NIT Srinagar 2023-onwards courses, and the bundled `LORE/` PYQ archive, then writes and opens [demo.md](demo.md).
6. **Local Server:** Starts Daphne ASGI directly on <http://localhost:8000/> with no Cloudflare tunnel.

### Useful `demo.ps1` flags

```powershell
.\demo.ps1 -Port 8080        # Run demo server on a custom localhost port
.\demo.ps1 -ResetDemoData    # Wipe & cleanly re-seed demo accounts and sample records
.\demo.ps1 -SkipInstall      # Skip pip verification when venv packages are already installed
.\demo.ps1 -NoLaunch         # Prepare venv, DBs, migrations, and seed data without starting the server
.\demo.ps1 -NoOpen           # Do not automatically open demo.md at the end
```

## Manual Local Setup

Requirements: Python 3.12+ and PostgreSQL 16/18+ (for full feature parity including `accommodate` range fields). Redis is optional in development (`campus.settings.dev` probes the host/port configured in `REDIS_URL` and falls back to `InMemoryChannelLayer` when Redis is offline).

### Windows PowerShell (Manual)

```powershell
py -3 -m venv venv
.\venv\Scripts\python.exe -m pip install --upgrade pip
.\venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
.\venv\Scripts\python.exe manage.py migrate
.\venv\Scripts\python.exe manage.py migrate --database=guest_demo
.\venv\Scripts\python.exe manage.py seed_demo_data
.\venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

### macOS or Linux

```bash
python3 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
cp .env.example .env
python manage.py migrate
python manage.py migrate --database=guest_demo
python manage.py seed_demo_data
python manage.py runserver 127.0.0.1:8000
```

Open <http://127.0.0.1:8000/>. Never use `.env.example` secrets in public/production deployments and never commit `.env` files.

## Isolated Development Alongside Running Production

If you run a live instance on `8000 / PostgreSQL 5432 / Redis 6379`, keep development completely isolated using **gitignored** overrides so merges to production never overwrite production ports:

- Set `CAMPUS_APP_PORT=8080`, `CAMPUS_NO_TUNNEL=1`, `DATABASE_URL=...:5433/campus_nexus`, `GUEST_DEMO_DATABASE_URL=...:5433/campus_guest_demo`, and `REDIS_URL=redis://127.0.0.1:6380/1` in your untracked `.env`.
- Use an optional gitignored `scripts/launch_profiles.local.json` with [launch.ps1](launch.ps1) / [launch.py](launch.py) (tracked `scripts/launch_profiles.json` stays pinned to production defaults).
- Place any isolated local PostgreSQL data cluster under gitignored `pgdata_dev/`; [scripts/bind_services.py](scripts/bind_services.py) and [demo.ps1](demo.ps1) auto-start `pgdata_dev` on non-`5432` ports and skip `cloudflared` when port ≠ `8000`.

## Tests and Checks

The default test configuration (`campus.settings.test`) uses in-memory SQLite unless `ALLOW_POSTGRES_TESTS=1` is set. Because `accommodate` uses PostgreSQL `DateRangeField` overlap constraints, scope SQLite runs to the compatible apps or enable PostgreSQL for the full suite:

```powershell
# SQLite fast test run (accounts, coordinate, perpetuate, campus)
.\venv\Scripts\python.exe manage.py test accounts coordinate perpetuate campus --settings=campus.settings.test

# Full test suite on PostgreSQL (including accommodate)
$env:ALLOW_POSTGRES_TESTS='1'; .\venv\Scripts\python.exe manage.py test --noinput
```

## Deployment & Deeper Guides

Start with [DEPLOYMENT.md](DEPLOYMENT.md) and [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) before deploying (`campus.settings.prod` enforces strict HTTPS, strong secret keys, allowed hosts, and WebAuthn HTTPS origin validation).

- [Local demo walkthrough & credentials](demo.md)
- [Documentation hub](docs/README.md)
- [Project map](PROJECT_MAP.md)
- [Architecture](docs/ARCHITECTURE.md)
- [API reference](docs/API_REFERENCE.md)
- [Authentication and security](docs/AUTHENTICATION_AND_SECURITY.md)
- [Operations](docs/OPERATIONS_AND_ADMINISTRATION.md)
- [Documentation audit](docs/DOCUMENTATION_AUDIT.md)
