# Closed Items

Completed tasks moved from `todo.md`. Ordered by phase then approximate completion date.

---

## Critical — remaining

- [x] **⚠️ Verify `backup.sh` is actually scheduled** — 2026-06-06
  - Host cron installed on VPS (`0 2 * * * docker exec ...`). Manual dry-run confirmed: `2026-06-06` backup directory created under `/var/lib/dokploy/volumes/life-data/backups/`. Added `scripts/setup_cron.sh` (idempotent installer) and Step 9 to `docs/deploy.md`.

---

## Critical — DB consolidation & deploy readiness

- [x] **⚠️ Repoint `app/auth.py` at `app.db`**
  - `app/auth.py:12` — changed `DB_PATH` to `... / "data" / "app.db"`.

- [x] **⚠️ Repoint route-level DB paths**
  - `app/routes/auth_routes.py` and `app/routes/admin.py` — no `library.db` references remain. All route-level DB access now goes through model functions that use `app.db`.

- [x] **⚠️ Verify every `app/models/*.py` reads from `app.db`**
  - Grepped; zero legacy DB references (`library.db`, `gallery.db`, etc.) found in `app/`.

- [x] **⚠️ Audit the per-domain `init_db()` calls in `main.py` startup**
  - `app/main.py:31-33` still calls `expenses_model.init_db()`, `health_model.init_db()`, `wealth_model.init_db()`. Each function opens `app.db` (via the model's `_connect()` which points to `app.db`) and runs its migration SQL idempotently. No orphan legacy DBs are created.

- [x] **⚠️ Run `scripts/migrate_to_app_db.py` against the real data once**
  - All rows copied clean (449 transactions, 9 wealth accounts, 39 health records, 12 gallery images, 22 library items). Legacy DBs renamed to `.bak`. Script deleted.

- [x] **⚠️ Local Docker dry-run end-to-end**
  - Passed: fresh build, mounted volume, `init_db.sh`, admin user created, post written, image uploaded, wealth account edited, container restarted — data survived, no orphan `.db` files.

- [x] **⚠️ Chain `init_db.sh` before `uvicorn` in container `CMD`**
  - `Dockerfile:23` — `CMD ["bash", "-c", "bash scripts/init_db.sh && uvicorn app.main:app --host 0.0.0.0 --port 8000"]`

- [x] **⚠️ Verify 2FA login flow actually challenges for TOTP**
  - Traced `POST /login` → on `totp_enabled=1`, sets only a 5-min signed `pending_2fa` cookie and redirects to `/login/2fa`. The real `session` cookie is only issued after `pyotp.TOTP(secret).verify(code)` succeeds at `auth_routes.py:184`. Confirmed not theatre.

- [x] **⚠️ Add 2FA backup codes (lockout recovery)**
  - 8 codes per batch, format `xxxxx-xxxxx`, bcrypt-hashed, single-use. Generated on TOTP confirm; regeneratable from `/admin/account` (requires password).
  - Login path: `/login/2fa/recovery` — same rate-limit pocket as TOTP; consumes code on success.
  - `migrations/011_backup_codes.sql` and `app/templates/login_recovery.html` added.

- [x] **⚠️ Re-run local Docker dry-run after backup-codes change**
  - Passed 2026-05-30: built fresh image (after pinning `fastapi==0.128.8` + `starlette<1.0` in `requirements.in` to resolve the starlette 1.x `TemplateResponse` API break), enabled 2FA, confirmed 8 codes shown once, verified TOTP login, verified backup-code login, confirmed count decrements (8→7), regenerated codes and confirmed old codes rejected.

- [x] **Verify `.env` is not tracked by git**
  - Verified 2026-05-30: `git ls-files .env` returned empty. Safe.

---

## Phase 1 — Security & operability

- [x] **Production env in Dokploy** — 2026-06-06
  - Set `HTTPS_ONLY=true` in Dokploy environment tab; confirmed fresh `SECRET_KEY` set (not copied from `.env`).

- [x] **Validate `session_version` in `get_current_user`**
  - Verified 2026-05-30: `auth.py:77` compares cookie version against DB row; `admin.py` password-change increments the column and re-issues the cookie. Working correctly.

- [x] **Reconcile `requirements.txt`**
  - Regenerated 2026-05-30 via `pip-compile requirements.in` (no hashes) targeting Python 3.11. Tracks `requirements.lock`: fastapi==0.136.3, starlette==1.2.1, uvicorn==0.48.0.

- [x] **Migrate `templates.TemplateResponse` calls to starlette ≥1.0 API**
  - Migrated all 32 call sites 2026-05-30: `TemplateResponse(request, "name.html", {...})`. Removed `starlette<1.0` and `fastapi==0.128.8` pins from `requirements.in`; regenerated lock and txt. Now on starlette 1.2.1 / fastapi 0.136.3.

- [x] **Narrow CSV-import exception catch** (`app/routes/expenses.py`)
  - Narrowed 2026-05-30 to `(ValueError, KeyError, csv.Error, UnicodeDecodeError)`. Moved inline `import logging` and `import csv` to top of file (also closes the Phase 2.5 hygiene item).

---

## Phase 2 — Data correctness

- [x] **Wealth projection regression test** — 2026-10-31
  - `tests/test_wealth_projection.py`: forward and backward projections with hand-worked expected values in comments, a retirement-year scenario, a forward/backward round-trip, and a missing `finance.csv` case. That last one caught a real bug: `/wealth` returned 500 on any deploy without `data/finance.csv`; `load_history()` now returns `[]`.
- [x] **Rate-limit dict prune** — 2026-10-31
  - `app/routes/auth_routes.py`: a lookup no longer creates an entry per IP, expired IPs are dropped on lookup, and `_record_failure` sweeps stale IPs at most once per window. Covered by `tests/test_auth_hardening.py`.

- [x] **CSV-import calibration** — 2026-06-06
  - Feature removed entirely. Switched to manual expense entry only. Deleted `app/services/expenses.py`, removed `POST /expenses/import` route, and removed the Import CSV panel from the template.

- [x] **Blog slug uniqueness**
  - `app/routes/blog.py:93` — checks for existing slug before insert; rejects collision with 422 + error message in the form. Completed in commit `dc40127`.

---

## Phase 2.5 — Code hygiene

- [x] **Retire the Library area** — 2026-10-30
  - Removed `/library` (model, routes, five templates, `scripts/seed_library.py`, nav + home links, orphaned `.incomplete` CSS). Added `migrations/012_drop_library.sql` (drops `library_items`, `library_item_tags`, `tags`) and wired it into `scripts/init_db.sh`. Docs updated to five areas. Rationale and Paperless-ngx mapping in `docs/library_paperless.md`.

- [x] **Move inline `import logging` in `app/routes/expenses.py` to top of file**
  - Done as part of the Phase 1 narrow-exception-catch item (2026-05-30). `expenses.py:1-2` now has `import csv` and `import logging` at the top.

- [x] **Fix `deployment_for_dummy.md` line 155**
  - Resolved 2026-05-30: full rewrite of `deployment_for_dummy.md`. New version reflects Dokploy + Traefik deployment; includes Common Gotchas section. Old stale `sqlite3 data/expenses.db` loop removed.

- [x] **Delete `scripts/migrate_to_app_db.py`**
  - Deleted after the Critical-section migration run completed.

- [x] **Remove unused imports**
  - Removed `RedirectResponse` from `app/auth.py` and `timedelta` from `app/routes/expenses.py`. Completed 2026-05-31.

- [x] **Remove `all_categories`**
  - Removed import from `app/routes/gallery.py` and deleted function from `app/models/gallery.py`. Completed 2026-05-31.

- [x] **Remove dead model functions**
  - Deleted `get_account()` from `app/models/wealth.py`, `delete_item()` from `app/models/library.py`, and `generate_missing_thumbs()` from `app/services/gallery.py`. Completed 2026-05-31.

- [x] **Remove `issue_csrf()`**
  - Deleted from `app/auth.py` — was never called; all routes inline token generation. Completed 2026-05-31.

- [x] **Archive Hetzner legacy scripts**
  - Deleted `scripts/deploy.sh` and `scripts/server_setup.sh` 2026-05-30.

- [x] **Delete `docs/render_standard.md`** — 2026-10-21
  - It described the old per-DB files and a Render deployment; deployment is Dokploy (`docs/deploy.md`).

- [x] **OpenTelemetry security update** — 2026-12-26
  - `opentelemetry-api` 1.45.1 → 1.45.2 (PR #32), closing Dependabot alerts 44 and 45.

---

## Phase 3 — Usability

- [x] **2D Flutter web tool** — 2026-10-23
  - `30_2DFlutter` packaged as `flutter2d` (PR #15, tag `v1.0.0`) with a pyplot-free `draw_vg_vf(fig, ...)`; pinned in `requirements.in` and re-locked.
  - `/projects/flutter`: public GET form (SI, p-k only, optional flap DOF, three preset links), results table and inline SVG V-f / V-g chart, plus geometry figure, method and verification text. `app/services/flutter_tool.py` bounds every field, caps the sweep at 500 points, runs one solve at a time (10 s wait, then a "busy" message) and `lru_cache`s results. Per-IP rate limit dropped: the caps keep a solve under ~0.3 s.

- [x] **Mobile pass on all restricted pages** — 2026-06-06
  - Hamburger nav (SVG toggle, `.open` class, no JS library). Chart heights increased 80→200px. Table horizontal scroll containers on Expenses, Health, Wealth, Library. `user.username` display added to Account page. All covered by mobile review findings.

- [x] **"Today" page** — 2026-06-06
  - `/today` route (require_auth GET, require_admin POST). Shows expense totals for today/week(Sat-Fri)/month, 7-day health tracker with logged/missed indicators, quick expense and health entry forms.

- [x] **JS local date defaults** — 2026-06-06
  - Inline script in `base.html` sets all `input[type=date]` fields with no value to browser local date, fixing UTC-vs-local mismatch for form defaults.

- [x] **Uptime monitoring** — 2026-12-09
  - UptimeRobot monitor (free plan) on `/healthz` every 5 minutes with email alerts; shows Up and the test alert was sent. No code change: `/healthz` already runs a database query. Documented in `docs/deploy.md` under "Uptime monitoring", along with `APP_TIMEZONE` in the environment step.

- [x] **Projects showcase page** — closed 2026-12-26
  - `/projects` lists sloads, ATMOS, 2D Flutter and Russian Atelier Year from a registry in `app/routes/projects.py`, and is in the public nav. Tags, status and repo links were not built; they stay in `todo.md` as "Projects page extras".

- [x] **Restricted blog posts** — 2026-12-26
  - A checkbox in the editor hides a post, and images used only by restricted posts, from logged-out visitors (PR #33).

- [x] **Stay logged in on a device** — 2026-12-26
  - Opt-in 90-day session on the 2FA page, "Log out all devices" on the Account page, and a fix for the password change failing after it saved (PR #34).

- [x] **Workout page** — 2026-12-26
  - `/workout`: general core with set tracking and timers, and a rated 60-second fitness test (PR #35).

---

## Phase 4 — Once it's live

- [x] **Restore drill, local half** — 2026-12-26
  - Fresh clone plus the latest Mac mini snapshot, running in 2 min 18 s. Replaced the unsafe `cp` restore step and documented recovery (PR #31). The full rebuild on a new VPS stays in `todo.md`.

---

## Phase 5 — Secrets vault (prerequisites)

- [x] **Stand up a pytest suite** — 2026-10-31
  - `tests/` with `pytest.ini` and `requirements-dev.txt` (pytest + httpx). `conftest.py` builds a temp DB from `migrations/` and patches every `DB_PATH`. Smoke tests cover `/healthz`, public pages, the retired `/library` 404, restricted redirects, and a full login.
- [x] **Hard-fail on default `SECRET_KEY` in production** — 2026-10-31
  - `check_secret_key()` in `app/auth.py`, called from the lifespan. Refuses to start when `HTTPS_ONLY=true` and the key is unset, empty (a copied `.env.example`), or the dev default; warns once in dev instead of on every request.
