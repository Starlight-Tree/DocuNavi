# ops/django-saas/ (Django learning prototype)

Project-wide rules: root [CLAUDE.md](../../CLAUDE.md). Reproduction steps and structure: [README.md](README.md). Measurements: `docs/target-architecture.md` 「Django の測定」.

**Not part of the product.** A prototype measuring the effort of building organizations, members, roles and plans in Django. It never touches production, Cloud Run, the real API or an external auth server.

## Do not confuse

- The prototype's `Role` (owner / admin / member / viewer) is unrelated to the roles in `app/access.py` (bundles of collections).
- The operator role-assignment UI `ops/access_admin/` was a different thing; it is retired and deleted.

## Layout (one app: `saas`)

| Layer | Files | Responsibility |
|---|---|---|
| Models | `saas/models.py` | `Plan` `Organization` `Membership` `Subscription` `Usage`. The user ID is the JWT `sub` (`external_user_id`). Django's user table is not used |
| Rules | `saas/permissions.py` `saas/member_admin.py` | Role strength (`rank`, `allows`) and member-management rules. **No HTTP dependency.** Failures are `MemberError` (status and fixed text) |
| Presenters | `saas/presenters.py` | Wording for usage and subscription status. Never writes the DB |
| API | `saas/views.py` `saas/urls.py` (`/api/`) | Bearer JWT auth. JSON. Never returns exception strings |
| Web | `saas/web_views.py` `saas/web_urls.py` `saas/templates/saas/` | HTML. Only calls `member_admin`; holds no rules |
| Auth | `saas/jwt_auth.py` (API), `saas/session_auth.py` (web) | The web's "who is this" is `current_sub()` only; swap this function to add real auth |
| Admin | `saas/admin.py` | Django Admin (for operators) |
| Seed | `saas/management/commands/seed_demo.py` | Fictional data (repeatable) |
| Settings | `config/settings.py` | Uses only the `saas` schema (`search_path=saas`). Holds no secrets |
| Bench | `bench/` | Boundary checks and latency measurement. App code never imports it |
| Tests | `saas/tests/` | `helpers.py` holds shared parts. API: `test_api.py`; web: `test_web.py`; rules: `test_members.py` |

## Rules

- **Ask before a behavior change.** Even in a prototype, the permission rules (the table in `member_admin.py`), "another organization is 404" and "adding members via the API is owner-only" are spec.
- **Never create or run migrations.** Changing a model requires `makemigrations`: get approval first. After any change, confirm `manage.py makemigrations --check` reports nothing.
- **Never ship to production.** `SECRET_KEY` is a fixed dev value and `SAAS_DEMO_LOGIN` is an unauthenticated login; neither is usable in a public environment.
- **Do not change dependencies.** `requirements.txt` is separate from the product's.
- Check permissions on the server every time; hiding a button in the UI is not enough.

## Running tests

Not part of the product `pytest`; runs separately in `.venv-django`. First start your own temporary Postgres 17 on port 55432 ([README.md](README.md) 「再現」) and stop it yourself afterwards. If another session is using 55432, Postgres fails to start: do not stop the other one.

```bash
.venv-django/bin/python ops/django-saas/bench/bootstrap_db.py   # first time only
cd ops/django-saas && SAAS_DB_USER=postgres ../../.venv-django/bin/python manage.py test       # 88 tests
../../.venv-django/bin/python manage.py check
SAAS_DB_USER=postgres ../../.venv-django/bin/python manage.py makemigrations --check   # fails as saas_app (no permission on django_migrations)
```

Status: all three passed on 2026-11-01 (88 tests, `check`, `makemigrations --check` with "No changes detected"). The Postgres start/stop scripts used then were deleted in d693e86; no run is recorded since.
