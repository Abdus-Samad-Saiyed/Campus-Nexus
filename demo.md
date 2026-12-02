# Campus Nexus — Local Demo Guide & Test Credentials

- **Local Server URL:** http://localhost:8000/ (also http://127.0.0.1:8000/)
- **Django Admin:** http://localhost:8000/admin/
- **Shared Password (All Demo & Test Accounts):** `DemoPass123!`
- **2FA:** Disabled on demo/test accounts for instant sign-in.

## Quick Launch (`demo.ps1`)

On Windows PowerShell after cloning the repository, bootstrap everything (virtualenv, dependencies, `.env`, PostgreSQL databases, migrations, demo users, curriculum, `LORE/` archive, and localhost server) with one command:

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass -Force
.\demo.ps1
```

Optional flags: `-Port 8080`, `-ResetDemoData`, `-SkipInstall`, `-NoLaunch`, `-NoOpen`.

---

## 1. Test & Debug Accounts (Paired by Role & Gender)

Two accounts of each category (Male Admin, Female Admin, Male Student, Female Student) are pre-connected for testing friendships, chats, ride sharing, stay applications, and governance workflows.

| Category | Enrollment / Username | Password | Name | Verified | Staff / Superuser |
|---|---|---|---|---|---|
| Admin (Male #1) | `20XXBCSE001` | `DemoPass123!` | Aarav Sharma | Yes | Yes (Admin) |
| Admin (Male #2) | `20XXBECE002` | `DemoPass123!` | Vikram Rathore | Yes | Yes (Admin) |
| Admin (Female #1) | `20XXBCSE003` | `DemoPass123!` | Zoya Khan | Yes | Yes (Admin) |
| Admin (Female #2) | `20XXBITE004` | `DemoPass123!` | Neha Kulkarni | Yes | Yes (Admin) |
| Non-Admin Verified (Male #1) | `20XXBECE005` | `DemoPass123!` | Kabir Verma | Yes | No |
| Non-Admin Verified (Male #2) | `20XXBMEC006` | `DemoPass123!` | Arjun Malhotra | Yes | No |
| Non-Admin Verified (Female #1) | `20XXBMME007` | `DemoPass123!` | Meera Nair | Yes | No |
| Non-Admin Verified (Female #2) | `20XXBCHE008` | `DemoPass123!` | Priya Deshmukh | Yes | No |
| Non-Admin Unverified (Male) | `20XXBCIV009` | `DemoPass123!` | Rohan Bhat | No (Pending) | No |
| Non-Admin Unverified (Female) | `20XXBELE010` | `DemoPass123!` | Ananya Joshi | No (Pending) | No |

- **Guest Demo Mode:** Click **Guest Demo** on the login page (`GUEST_DEMO` sandboxed read-only/isolated session).

---

## 2. Extensive Demo Matrix (240 Bachelors Accounts Across 2024–2028)

Three Bachelors (`B`) users exist for **every** `(Year, Branch, Gender)` combination (`5 years × 8 branches × 2 genders × 3 users = 240` accounts):

- **Years:** 2024, 2025, 2026, 2027, 2028
- **Branches:** CSE, ITE, ECE, MEC, ELE, CIV, MME, CHE
- **Degree:** Bachelors (`B`) only
- **Per-Cell Rolls:**
  - **Male (`M`):** `<YEAR>B<BRANCH>801` (Verified), `<YEAR>B<BRANCH>802` (Verified), `<YEAR>B<BRANCH>803` (Unverified)
  - **Female (`F`):** `<YEAR>B<BRANCH>901` (Verified), `<YEAR>B<BRANCH>902` (Verified), `<YEAR>B<BRANCH>903` (Unverified)

### Sample Matrix Enrollments

| Year | Branch | Gender | Sample Enrollment | Degree | Verified | Password |
|---|---|---|---|---|---|---|
| 2024 | CSE | M | `2024BCSE801` | Bachelors | Yes | `DemoPass123!` |
| 2024 | CSE | M | `2024BCSE802` | Bachelors | Yes | `DemoPass123!` |
| 2024 | CSE | M | `2024BCSE803` | Bachelors | No | `DemoPass123!` |
| 2024 | CSE | F | `2024BCSE901` | Bachelors | Yes | `DemoPass123!` |
| 2024 | CSE | F | `2024BCSE902` | Bachelors | Yes | `DemoPass123!` |
| 2024 | CSE | F | `2024BCSE903` | Bachelors | No | `DemoPass123!` |
| 2024 | ITE | M | `2024BITE801` | Bachelors | Yes | `DemoPass123!` |
| 2024 | ITE | M | `2024BITE802` | Bachelors | Yes | `DemoPass123!` |
| 2024 | ITE | M | `2024BITE803` | Bachelors | No | `DemoPass123!` |
| 2024 | ITE | F | `2024BITE901` | Bachelors | Yes | `DemoPass123!` |
| 2024 | ITE | F | `2024BITE902` | Bachelors | Yes | `DemoPass123!` |
| 2024 | ITE | F | `2024BITE903` | Bachelors | No | `DemoPass123!` |

*(Full matrix spans all 240 combinations following `<YEAR>B<BRANCH><801-803 for M | 901-903 for F>`.)*

---

## 3. Useful CLI Flags

- Reset & re-seed demo data cleanly: `.\demo.ps1 -ResetDemoData`
- Custom port: `.\demo.ps1 -Port 8080`
- Seed/migrate without starting the server: `.\demo.ps1 -NoLaunch`
