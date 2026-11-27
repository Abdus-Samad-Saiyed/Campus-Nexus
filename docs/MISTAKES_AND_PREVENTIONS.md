# Campus Nexus — Post-Mortem, Mistakes Register & Countermeasures

This document catalogs recurring mistakes, false assumptions, environmental traps, and architectural oversights encountered throughout the development of **Campus Nexus**, paired with rigorous inference, root cause analysis, and preventative countermeasures.

---

## 1. Catalog of Frequent Project Mistakes

### Category A: Database Schema, Models & Query Assumptions
| ID | Mistake / Incident | Manifestation | Root Cause |
|---|---|---|---|
| **M-01** | Guessing model field names without schema introspection | `AttributeError: 'PlatformFeedback' object has no attribute 'subject'` (field is `title`); `'category'` (field is `feedback_type` / `module_category`); `'reason'` on `DirectMessageReport` (field is `reason_category`) | Assuming generic/Django-standard field naming conventions instead of inspecting `_meta.fields` or reading `models.py`. |
| **M-02** | Querying incomplete model domains | Misconduct reports not appearing on `/operations/` dashboard because queries only targeted `RideIncidentReport`, completely missing `accounts.models.DirectMessageReport`. | Siloed feature implementation; failing to search across the entire project for all models representing a business concept (e.g., reports, notifications). |
| **M-03** | Running full test suite on SQLite test runner with PostgreSQL-specific fields | Running `manage.py test` without app scope threw 51 `NotImplementedError: Subclasses must implement as_sql()` in `accommodate` tests. | SQLite in-memory test runner cannot execute PostgreSQL range lookups (`DateRangeField` overlap lookup `planned_stay__overlap`). |
| **M-04** | Hardcoded aggregate query windows causing stale metrics | "Peak concurrency stuck at 47 req/s for 11 days" because `DailyTrafficMetric` aggregation hardcoded a 30-day/lifetime window instead of calculating dynamically across the user's selected period (`7d`, `1m`, `3m`, `6m`, `1y`, `all`). | Conflating "lifetime peak" with current operational telemetry without parameterizing time windows in query functions. |

---

### Category B: PowerShell Environment & Shell Tool Execution
| ID | Mistake / Incident | Manifestation | Root Cause |
|---|---|---|---|
| **M-05** | Invoking Unix utilities in Windows PowerShell | Calling `head`, `grep`, `curl`, `sed`, `awk` resulting in `CommandNotFoundException`. | Forgetting the operating system shell environment profile (Windows PowerShell 5.1). |
| **M-06** | Double-quote escaping collisions in PowerShell one-liners | `python -c "print(f'#{f.id} ... {f.user.username if f.user else \"Anon\"}')"` failing with `SyntaxError: unterminated string literal`. | PowerShell strips outer quotes and corrupts inner escaped double quotes when passing string literals to Python CLI. |
| **M-07** | Bare `python` invocation vs Virtualenv | Executing bare `python manage.py ...` which runs global system Python lacking virtualenv dependencies. | Muscle memory from standard Unix setups instead of adhering strictly to `.\venv\Scripts\python.exe`. |

---

### Category C: CSS Layout, Bootstrap Component Clashes & Wide Viewports
| ID | Mistake / Incident | Manifestation | Root Cause |
|---|---|---|---|
| **M-08** | Combining `.p-3` directly on `.form-check.form-switch` | Toggle switch knob sticking out 24px past the left border of the enclosing card. | Bootstrap 5 `.form-check.form-switch` relies on `padding-left: 2.5em` with `.form-check-input { margin-left: -2.5em }`. Applying `.p-3` overrides `padding-left` to `1rem` (16px), causing `16px - 40px = -24px` leftwards protrusion. |
| **M-09** | Global `overflow-x: clip` causing button clipping on wide viewports (1920px) | Right border and drop shadow of navbar "Apply" button clipped off on 1920px screens. | Applying `max-width: 100%; overflow-x: clip;` globally to `.container-fluid` while navbar utility flex container lacked `flex-shrink: 0`. |
| **M-10** | Asymmetric flex children in mobile sub-bars | Mobile sub-nav pills (`Services`, `Directory`, `Feedback`) rendering with inconsistent, erratic widths. | Mixing a wrapper `<div>` around a dropdown with direct `<a>` elements without applying `flex: 1 1 0; min-width: 0; text-align: center;` across all pill items. |

---

### Category D: Light Theme Inversions & Color Contrast Failures
| ID | Mistake / Incident | Manifestation | Root Cause |
|---|---|---|---|
| **M-11** | Neon accents failing WCAG contrast on `#ffffff` backgrounds | `.green-accent` (`#08B74F`), cyan (`#00D2FF`), amber (`#F59E0B`) headings washing out into near-white illegibility (2.3:1 contrast ratio). | Dark mode neon colors chosen for `#050B08` lack sufficient luminance contrast on pure white without dynamic light-mode tone mapping (`#047857`, `#0284c7`, `#b45309`). |
| **M-12** | Black-on-black cards from compounding Bootstrap dark classes | Pitch-black Bug Hunter and contributor cards (`bg-black bg-opacity-40`) with dark black text (`text-white` forced to `#0f172a`). | Forcing text colors to dark in light mode while leaving background classes (`bg-black`, `bg-dark`) untouched created black-on-black UI blocks. |
| **M-13** | Ghosted icon buttons in light mode | Empty white circular buttons for the theme palette and nav controls. | `.btn-icon-nav` lacking explicit light-mode borders, background tone, and high-contrast icon styling. |

---

### Category E: Client Lifecycle, Timers & Hardware Interactions
| ID | Mistake / Incident | Manifestation | Root Cause |
|---|---|---|---|
| **M-14** | Custom cursor freezing on Inspect Element / DevTools | Custom cursor dot and ring stay frozen at old coordinates while native cursor disappears. | `watermark.js` listened to mouse coordinates and `mouseleave`, but omitted `window.blur` and `document.visibilitychange` listeners. |
| **M-15** | Premature timer termination in purgatory/penance protocol | Penance timer aborting on page reload because `penaltyUntil` was uninitialized (`0`), triggering `now >= penaltyUntil` exit branch. | Guard clauses evaluating uninitialized storage as expired rather than recognizing that penance was active or unstarted. |
| **M-16** | Android Passkey Credential Manager unknown error | Android devices throwing Credential Manager errors during passkey registration. | Excluding Android from platform authenticator attachment while passing invalid RP domain candidate or lacking retry fallbacks. |
| **M-17** | Missing default VAPID configuration aborting background push | Background push notifications failing silently when app is closed on MacOS/iOS. | Defaulting `VAPID_PUBLIC_KEY` and `VAPID_PRIVATE_KEY` to `''` in `base.py`, causing the browser client registration script to abort push subscription. |

---

## 2. Inferred Meta-Patterns

Synthesizing across these 17 incidents reveals five underlying root tendencies:

1. **The Nominal Assumption Trap**:
   Assuming attributes, models, or configurations exist based on standard naming without inspecting the database or codebase first.
2. **The Environment Amnesia Trap**:
   Switching contexts between Linux/Unix patterns and Windows PowerShell 5.1, or between development SQLite and production PostgreSQL.
3. **The Unilateral Theming Bias**:
   Developing components in dark mode first and relying on generic invert filters or incomplete CSS overrides, creating contrast and visual failures in light mode.
4. **The Lifecycle Boundary Blindspot**:
   Handling active in-page interactions while neglecting window focus loss, DevTools detachment, background tabs, service worker cache invalidation, and page reloads.
5. **The Premature Execution Urge**:
   Starting code modification before completing a full audit of all related models, UI states, and edge cases.

---

## 3. Strict Operational Countermeasures

### Rule 1: Introspect Before Querying
- **Always** run model inspection before writing queries:
  ```powershell
  .\venv\Scripts\python.exe -c "import os, django; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'campus.settings.base'); django.setup(); from accounts.models import <Model>; print([f.name for f in <Model>._meta.fields])"
  ```
- Search for **all** related models across the repository when implementing cross-cutting domains (e.g. `RideIncidentReport` AND `DirectMessageReport`).

### Rule 2: Shell & Virtualenv Discipline
- **Never** use bare `python`, `pip`, or Unix tools (`head`, `curl`, `grep`, `sed`, `awk`).
- **Always** use:
  - Python: `.\venv\Scripts\python.exe`
  - Tests: `.\venv\Scripts\python.exe manage.py test <app1> <app2> --settings=campus.settings.test`
  - Search: `git grep -n '<pattern>'`
  - Native file read: `read_file`

### Rule 3: Component Isolation & CSS Hierarchy
- **Never** combine `.p-*` or margin utilities directly onto Bootstrap `.form-check.form-switch` containers. Wrap switch components in an outer flex container.
- **Always** verify light-mode token pairings: every `.bg-*` container must have an explicit, contrast-tested `[data-bs-theme="light"]` rule.

### Rule 4: Client Lifecycle Parity
- Custom cursors, overlays, and animations must **always** bind `window.addEventListener('blur')` and `document.addEventListener('visibilitychange')`.
- State stored in `localStorage` / `sessionStorage` must distinguish between uninitialized (`null`), active, and expired states.

### Rule 5: Audit & Flaw Review First
- Always produce a strict implementation plan with an explicit "Second-Pass Flaw Review" examining scaling, edge cases, and permissions before writing code.
