# GameZavod

FastAPI backend, Python 3.12+, PostgreSQL 17, SQLAlchemy 2, Alembic, uv.
Dependencies are pinned in `uv.lock`. No existing application code was present.

## Local development

Install [uv](https://docs.astral.sh/uv/), Docker and Docker Compose. From the
repository root:

```sh
cp .env.example .env
# Fill POSTGRES_PASSWORD and JWT_SECRET with independently generated random values.
# Generate each with: python -c 'import secrets; print(secrets.token_urlsafe(48))'
# Set DATABASE_URL to match the PostgreSQL user/password/database (URL-encode password).
uv sync --frozen
docker compose up -d --wait db
uv run alembic upgrade head
uv run uvicorn app.main:create_app --factory --host 127.0.0.1 --port 8000
```

Swagger is at `/docs`, schema at `/openapi.json`. Use Swagger's **Authorize**
button with the access token from login. Login accepts JSON, not OAuth form data.
The application validates required configuration at startup and never creates
schema automatically. Run migrations before starting workers.

`.env` is ignored. Never commit credentials. Supply environment variables directly
in deployed environments; `.env` is a local convenience. JWT_SECRET is required
(minimum 32 characters; use cryptographically random data). Supported algorithms
are HS256/HS384/HS512; all consumers must share the secret securely. Defaults:
access 900 seconds, refresh/session 2592000 seconds, issuer `gamezavod`, audience
`gamezavod-api`, 5 logins per source IP per 300 seconds. All settings are exposed
in `.env.example`. Rotate the signing secret to invalidate all tokens.

## Docker Compose

`Dockerfile` builds a Python 3.12 image with only locked runtime dependencies.
It runs as UID/GID 10001; `.dockerignore` allows only application, migration and
dependency files into the build context. Secrets and `.env` stay outside the image.

```sh
cp .env.example .env  # Only on first setup; preserve an existing .env.
# Set POSTGRES_PASSWORD and JWT_SECRET to independent random values.
# Prefer URL-safe generated passwords (secrets.token_urlsafe).
docker compose up -d --build --wait
docker compose ps
docker compose logs api migrate
```

Compose starts PostgreSQL, waits for its healthcheck, applies `alembic upgrade head`
in a one-shot `migrate` container, then starts the API. A migration failure blocks
API startup. Swagger is available on port 8000 at `/docs`. The image healthcheck
checks OpenAPI; use `uv run python scripts/smoke.py` for the full auth flow.

`DATABASE_URL` in `.env` is for host development. Compose supplies an internal URL
using host `db` and the `POSTGRES_*` settings. If a username/password contains URL
reserved characters, set `COMPOSE_DATABASE_URL` with percent-encoded credentials;
keep `POSTGRES_PASSWORD` as the original raw password. `API_PORT` and
`POSTGRES_PORT` change host ports. Defaults bind only to 127.0.0.1. Stop a host
Uvicorn before using the same API port. For remote deployment, configure an
explicit bind/reverse proxy and TLS.

```sh
docker compose stop                     # Preserve containers and database volume.
docker compose down                     # Remove containers; preserve database volume.
docker compose up -d --build --wait      # Rebuild/update and run migrations.
# For Python development on the host, start only the database:
docker compose up -d --wait db
```

Do not use `down -v` unless you intend to delete database data. Changing
`POSTGRES_PASSWORD` does not change the password in an existing initialized
volume; rotate the database role password separately.

For a TLS-inspecting build proxy, the optional `proxy_ca` BuildKit secret supplies
a trusted combined CA bundle without storing it in image layers:

```sh
docker build --secret id=proxy_ca,src=/path/to/combined-ca.pem -t gamezavod-backend:local .
docker compose up -d --wait --no-build
```

## API and architecture

Игровые контракты для новых разделов описаны в [документации поселения, технологий и статистики](docs/island-gameplay.md).

- `POST /auth/register`: `{ "email": "player@example.com", "password": "..." }`, 201.
- `POST /auth/login`: same body, 200 access/refresh JWT pair.
- `GET /me`: `Authorization: Bearer <access_token>`, 200 public user fields.
- `POST /auth/refresh`: `{ "refresh_token": "..." }`, 200 rotated pair.
- `POST /auth/logout`: same body, 204; session access and refresh now return 401.
- `GET /facts`: public educational facts with `topic` and `text`, 200.
  Returns all 30 Russian-language facts in a fixed order, ten each for
  `Мир игры` (nature, crafts and archaeology), `Математика` and `Русский язык`.
  No token, player ID or request body is required. The catalog is stored in
  `app/facts/data.py`; this endpoint does not access the database.

Example item in the `/facts` response array:

```json
{"topic":"Русский язык","text":"Слово «топот» читается одинаково слева направо и справа налево. Такие слова называют палиндромами."}
```

`routes.py` maps HTTP to `services.py`; `repositories.py` owns database access;
`models.py` and `schemas.py` define persistence and public validation.
`dependencies.py` supplies injectable sessions/services and `current_user` /
`require_admin` guards. Registration always sets role `user`; there is no public
role assignment endpoint. `security.py` handles Argon2 and typed JWT claims.

Refresh JWTs are stored only as SHA-256 digests. Row locks serialize rotation and
logout. Rotation is single-use; old refresh tokens return 401, without revoking
an otherwise valid session. Session lifetime is fixed from login (not sliding).
Access tokens are checked against session state on every request, so logout
invalidates them immediately. Logout accepts the latest refresh token and affects
only that login session. Repeated logout returns 401.

Errors use `{ "detail": ... }`; validation errors use FastAPI's standard detail
list. Statuses: 401 authentication, 403 role, 409 registration conflict, 422 input,
429 rate limit. Missing users and wrong passwords share the same 401 response
and perform Argon2 verification. Email is normalized to lowercase. Passwords
are 12–128 characters; request schemas forbid extra fields. Registration conflicts
use a generic message, but a 409 necessarily reveals registration availability.

Login rate limits use PostgreSQL row locks and are shared across workers. All
attempts count, including successful logins. Client IP comes from the ASGI peer;
configure trusted proxy IPs explicitly when deploying behind a reverse proxy.
Do not trust arbitrary forwarded headers. Apply upstream request-size and
registration/global rate limits as well. Use TLS in production, and keep browser
tokens out of localStorage where possible. This JSON bearer API does not set
cookies; cookie-based integration would require a separate CSRF design.

## Validation

Create a dedicated test database (tests truncate their tables):

```sh
docker compose exec -T db createdb -U gamezavod gamezavod_test
# Set TEST_DATABASE_URL with the same credentials and database gamezavod_test.
export TEST_DATABASE_URL='postgresql+psycopg://USER:PASSWORD@localhost:5432/gamezavod_test'
uv run python scripts/check.py
uv run ruff check .
uv run ruff format --check .
uv run mypy app tests migrations scripts
# Against the running app; creates a uniquely named smoke user/session:
uv run python scripts/smoke.py
```

Test database names must end in `_test`. The check script applies migrations,
checks model/schema drift and runs PostgreSQL integration tests. CI runs the same
checks against PostgreSQL 17. `alembic downgrade base` is destructive: use only
on disposable databases. For new schema changes use
`uv run alembic revision --autogenerate -m 'description'` and review the migration.

## Scope and operational follow-up

Initial assumptions: email/password login, public registration, JSON JWT pairs,
fixed-duration per-login sessions, no existing user model or framework conventions.
Email verification, password reset, MFA, OAuth providers, global logout, refresh
replay family detection and admin management are outside this change.
Schedule deletion of expired/revoked sessions and expired login buckets in
production; no background scheduler is included. Back up PostgreSQL and provide
monitoring, TLS termination and secret management before public deployment.

## Вход в игру через GameZavod

Для публикации используйте `GAME_AUTH_MODE=gamezavod` (значение по умолчанию).
Примените `uv run alembic upgrade head` до запуска API. В Docker Compose это
делает сервис `migrate`. Обновите клиент и API вместе. Прокси должен передавать
`/ostrov/game/*` в `/game/*` с заголовком `Authorization` и скрывать его в логах.
Серверу нужен доступ к `https://gamezavod.com/api/auth/me` по HTTPS.

Игровой клиент использует вход на сайте. При открытии `POST /game/session`
с телом `{}` создаёт или возвращает остров подтверждённого аккаунта.
Для локального демо с отдельной БД укажите `GAME_AUTH_MODE=guest` в локальном
`.env` и перезапустите API. [Контракт сохранений](docs/world-and-saves.md).

## Match-3 shifts

The endpoints under `/game/match3` manage server-owned 8×8 boards,
resource goals, cascades, hints, lightning and excavation progress. Apply migration
`004_match3`. Inventory, active runs and retry receipts are persisted together
with world updates. Existing prototype defaults are preserved; no new dependencies
or frontend changes are included. Request/response examples, idempotency,
concurrency and concept/prototype boundaries: [docs/match3-api.md](docs/match3-api.md).

## Offline island flooding

Migration `005_island_flooding` adds server-owned visit times and protected starter
coordinates. Each full 24 hours of inactivity floods one random revealed land hex
without a building. Game and match-3 requests resume and persist the world under
the existing row lock; stale writes receive the flooded snapshot in a 409 response.
Apply `uv run alembic upgrade head` before starting the API. Timing, legacy saves
and client restoration rules: [docs/world-and-saves.md](docs/world-and-saves.md#затопление-во-время-отсутствия).
