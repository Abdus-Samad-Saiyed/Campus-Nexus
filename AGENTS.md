# Campus Nexus — Workspace Environment Profile & Execution Rules

## 1. Verified Environment Profile

| Property | Value |
|---|---|
| **Operating System** | Windows (x64) |
| **Shell** | Windows PowerShell 5.1 (`powershell.exe`) |
| **Repository Root** | `S:\Campus-Nexus-Development` |
| **Project Virtualenv Python** | `S:\Campus-Nexus-Development\venv\Scripts\python.exe` (or `.\venv\Scripts\python.exe`) |
| **Python Version** | 3.14.3 |
| **Django Version** | 6.0.5 |
| **Node.js Version** | v24.14.1 (`node.exe` in PATH) |
| **Git Path** | `C:\Program Files\Git\cmd\git.exe` (`git` in PATH) |

---

## 2. Command Tool Availability & Alternatives

| Intent | Available / Preferred Command | Notes |
|---|---|---|
| **Run Django Management** | `.\venv\Scripts\python.exe manage.py <cmd>` | **Never** use bare `python` (global python lacks project venv packages) |
| **Run Tests** | `.\venv\Scripts\python.exe manage.py test <app> --settings=campus.settings.test` | Always use `--settings=campus.settings.test` for test execution |
| **Search Tracked Files** | `git grep -n '<pattern>'` | Fast and accurate for all tracked codebase files |
| **Search Arbitrary Files** | `Get-ChildItem -Recurse -File \| Select-String -Pattern '<pattern>'` | Use when untracked files must be included |
| **File Reading / Writing** | Agent native `read_file`, `write_file`, `edit_file` tools | Preferred over shell pipes |
| **Directory Contents** | `Get-ChildItem` | Native PowerShell |
| **Unavailable Unix Tools** | `rg`, `fd`, `grep`, `sed`, `awk`, `curl` | **Do not attempt** to call these executables directly |

---

## 3. Terminal Execution Guidelines

1. **Always use the virtual environment executable**:
   Use `.\venv\Scripts\python.exe` for all Python scripts, migrations, tests, and CLI tasks.
2. **Respect PowerShell syntax**:
   - Single-quote patterns in `git grep`: `git grep -n 'total_spots' coordinate/`
   - Use semicolons `;` instead of `&&` for sequencing commands when executing via PowerShell.
   - Use Windows backslashes `\` or forward slashes `/` consistently without Unix shell assumptions.
3. **Handle failures intelligently**:
   - Inspect error traces completely before retrying.
   - Never repeat a command that failed due to a missing utility or syntax error without fixing the root cause.
4. **Verify before and after changes**:
   - Run relevant unit tests via `.\venv\Scripts\python.exe manage.py test <test_label> --settings=campus.settings.test`.
   - Confirm status codes and side-effects.

---

## 4. Database Model Introspection & Domain Completeness

1. **Never guess model field names**:
   Before querying or filtering, always introspect fields via Python CLI or inspect `models.py`:
   `.\venv\Scripts\python.exe -c "import os, django; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'campus.settings.base'); django.setup(); from accounts.models import <Model>; print([f.name for f in <Model>._meta.fields])"`
2. **Check for parallel domain models**:
   Cross-cutting features (e.g. safety reporting, notifications, approvals) often span multiple models (e.g. `DirectMessageReport` in `accounts` alongside `RideIncidentReport` in `coordinate`). Search the codebase for all related entities before designing admin workflows.
3. **Parameterize telemetry and peak calculations**:
   Never hardcode historical aggregation windows (e.g. 30-day/lifetime). Always filter metrics by the requested time window (`7d`, `1m`, `3m`, `6m`, `1y`, `all`).

---

## 5. Test Execution & Database Engine Scoping

1. **App-scoped test execution**:
   The unit test configuration (`campus.settings.test`) uses an in-memory SQLite database. PostgreSQL-specific features (e.g. `DateRangeField` overlap queries in `accommodate`) raise `NotImplementedError` on SQLite.
2. **Run tests with specific app labels**:
   Execute: `.\venv\Scripts\python.exe manage.py test accounts coordinate campus --settings=campus.settings.test`.

---

## 6. UI Component Isolation & Dual-Theme Accessibility

1. **Bootstrap switch container isolation**:
   Never add padding utilities (`.p-2`, `.p-3`) directly to `.form-check.form-switch`. Bootstrap switches rely on `padding-left: 2.5em` with `.form-check-input { margin-left: -2.5em }`. Wrap the switch inside an outer flex container to prevent toggle knob overflow.
2. **Dual-theme token completeness**:
   Never assume dark mode classes (`.bg-black`, `.bg-dark`, `.text-white`) work inversely in light mode. Every dark card/container must have an explicit `[data-bs-theme="light"]` rule to prevent black-on-black text.
3. **Accessible accent contrast**:
   In light mode (`[data-bs-theme="light"]`), dynamic accents must map to WCAG AA-compliant deep shades (e.g. `#047857` emerald, `#0284c7` cyan, `#b45309` amber), never neon dark-mode values.

---

## 7. Client Lifecycle, Timers & Hardware Parity

1. **Window blur and visibility listeners**:
   Custom cursors, floating overlays, and UI trackers must always bind `window.addEventListener('blur')` and `document.addEventListener('visibilitychange')` to hide custom elements cleanly when users switch to DevTools / Inspect Element.
2. **Storage-backed timer states**:
   Timers stored in `localStorage` / `sessionStorage` must distinguish between uninitialized (`null` / `0`), actively running, and expired states to avoid premature cleanup on page reload.

