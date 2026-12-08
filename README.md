# Pub-Order

[![Tests](https://github.com/BrinkW/Pub-Order/actions/workflows/tests.yml/badge.svg?branch=main)](https://github.com/BrinkW/Pub-Order/actions/workflows/tests.yml)

Pub-Order is a web application designed to make ordering food from Vanderbilt's Pub faster and more convenient for students.

The goal of the project is to allow students to view available menu items, place an order, and track their pickup status without having to wait in line.

## Features

**Students**

- Sign in or sign up with a Vanderbilt email (other addresses are refused)
- Browse the menu with Pub dietary-preference and allergen markers on each item
- See the staff-reported crowd level, the number of orders in the queue and an estimated wait
- Build a meal swipe step by step (entrée, optional side, drink) with customizations
- Order for pickup as soon as possible, or schedule pickup from 15 minutes to 7 days ahead
- Track pickup status live, cancel an order while it's still Received, and order a past meal again
- In-app and optional browser alerts when an order is being prepared or ready

**Kitchen staff**

- See incoming orders, with meals scheduled for later listed separately
- Move orders through Received, Preparing, Ready and Collected, and email the student the current status
- Set the crowd level to Low, Moderate or Busy
- See each item's stock (10 at a time); items sell out at zero, and staff restock them to 10

Menu markers were verified against Vanderbilt NetNutrition for The Pub at Overcup Oak on November 11, 2026. Dining data can change; students with dietary restrictions should confirm current information with Campus Dining staff.

## User guide

1. Choose **Browse menu** to see what's available, or sign in with a Vanderbilt email. On the hosted app, confirm a new account using the email link.
2. Check the crowd level and the estimated wait at the top of the menu. Then build your meal one step at a time: an entrée, an optional side (or **No side**), and a drink. Use **Customize** to change toppings or sauces. Each item shows how many are left, and one that has run out shows **Out of stock**.

   ![Student menu with the crowd level, queue and wait estimate, meal-swipe steps, and cart](docs/screenshots/student-menu.png)

3. Review your meal. Under **Pickup time**, keep **As soon as possible** or choose **Schedule for later** and pick a date and time from 15 minutes to 7 days ahead. Select **Place order**. If you started as a guest, you can sign in without losing your cart.
4. Open **My orders** to track pickup status (it updates live), cancel an order that is still **Received**, or use **Order again** on a completed order. Scheduled orders show their pickup time.

   ![Student order detail with the pickup status timeline and meal summary](docs/screenshots/order-tracking.png)

5. With a kitchen account, open **Kitchen**. Orders to prepare are under **Open**; meals scheduled more than 30 minutes ahead wait under **Scheduled for later**, soonest first, and move to Open as pickup gets close. Change an order's status with its buttons, and use **Email student** to send the current status. Set the crowd level at the top. Under **Menu**, each item shows its stock; **Restock to 10** refills it.

   ![Kitchen dashboard with crowd-level controls, open and scheduled orders, and menu stock](docs/screenshots/kitchen-dashboard.png)

### Test accounts for graders

Sign in at the [production site](https://pub-order-prod.onrender.com) with either account. Both are demo accounts; production holds no real data.

| Role | Email | Password |
|---|---|---|
| Student | `pub-grader-student@vanderbilt.edu` | `pubgraderdemo` |
| Kitchen | `pub-grader-kitchen@vanderbilt.edu` | `pubgraderdemo` |

The production site may take about a minute to answer after sitting idle (free hosting tier).

## Tech Stack

### Frontend
- React (Vite)

### Backend
- FastAPI
- Python

### Database and Authentication
- Supabase
- Supabase Auth

## Project Structure

```text
frontend/       React app (Vite)
  src/          App entry point and components
backend/        FastAPI app
  app/          Python application package
docs/diagrams/  UML diagrams
```

## Quick start (Docker)

With Docker installed, this runs the whole system: the app plus a local Supabase (Postgres, Auth and the REST API) with every migration applied.

```sh
git clone https://github.com/BrinkW/Pub-Order.git
cd Pub-Order
cp .env.example .env         # nothing to fill in for Docker
docker compose up --build    # then open http://localhost:8000
```

Sign up with any `@vanderbilt.edu` address; locally, accounts are confirmed straight away and no email is sent. To try the kitchen view, give your account the kitchen role:

```sh
docker compose exec db psql -U postgres -c "update public.profiles set role = 'kitchen' where user_id = (select id from auth.users where email = 'you@vanderbilt.edu');"
```

Local data lives in a Docker volume; `docker compose down -v` deletes it. The local stack has no Realtime service, so order updates arrive through the app's 15-second polling instead of instantly. Its keys are Supabase's public local-demo values and only work against this stack.

## Run locally (without Docker)

First, copy `.env.example` to `.env` in the repo root and fill in the Supabase URL and anon key.

Before using the app, apply every SQL migration in [`supabase/migrations/`](supabase/migrations/) in filename order to your development Supabase project. The hosted staging and production deployments apply their migrations through CI.

**Order history.** `GET /api/orders` returns the signed-in student's orders newest first, at most 100 per request. To page back, pass `limit` (1–100), `before` (the oldest order's `createdAt`), and `beforeId` (that order's ID). **My orders** loads 20 at a time with **Load older orders**.

**Queue and wait estimate (US-34).** The menu shows how many orders are still Received or Preparing and an approximate wait, refreshed every 10 seconds. `GET /api/queue` is public and returns only `ordersInQueue` and `estimatedWaitMinutes`; it never exposes an order or student. The first estimate is five minutes per active order and is labeled as an estimate, not a promised pickup time. Apply `202612060001_queue_snapshot.sql` before using it.

**Student notifications (US4).** When staff move an order to Preparing or Ready, the student sees a notice in the corner of any page, and a browser notification too if they turned on browser alerts from the order page. Updates arrive over Supabase Realtime; apply `202611120004_order_realtime.sql` so the `orders` table is published (row-level security still limits each student to their own orders). If Realtime isn't available, the app polls every 15 seconds while an order is in progress. Each status change notifies once.

**Order again (US-29).** Finished orders in My orders, and on their own page, have an Order again button. It rebuilds the order from today's menu (same swipes, items and customizations), leaves out anything sold out or no longer on the menu and says which, then opens review, or the step that needs a replacement. It's placed as a new order.

**Schedule a meal (US-35).** Checkout can place an order as soon as possible or schedule pickup from 15 minutes to 7 days ahead. The selected time survives sign-in and failed retries, is stored with the order, and appears on the student receipt, order history, and kitchen board. The kitchen board lists meals whose pickup is more than 30 minutes away under Scheduled for later, soonest first. Those meals don't count toward the limit of 3 orders in progress or the queue wait until then. Apply `202612070001_schedule_meals.sql` and `202612070004_scheduled_order_limits.sql` before deploying this backend: every order request reads `scheduled_for` and calls `place_scheduled_order`, so without them all order requests fail, not only scheduled ones. The staging and production pipelines run `supabase db push` before each deploy.
**Stock consistency (US-36).** Placing an order locks its selected menu rows before the database rechecks availability. A kitchen sold-out change and an order for the same item therefore finish one at a time: the order either saves before the change or is rejected after it, never from a stale availability check. Apply `202612070002_stock_race.sql` to enable the lock.

Kitchen staff can email a student the current status of an order. Apply the order-email migration, then set `RESEND_API_KEY` and `NOTIFICATION_FROM_EMAIL` in the backend environment. The sender must be verified by Resend; the API key remains server-side and must never be committed.

**Orders API (US3).** Signed-in students place orders with `POST /api/orders` (the checkout review body plus an `idempotencyKey`), and read their own orders with `GET /api/orders` and `GET /api/orders/{id}`. Orders are saved only through the `place_order` database function, which re-checks the meal and stores the order and its items together; retrying with the same key returns the same order. To stop a script flooding the kitchen (SEC-03), `place_order` refuses a student's order with 429 when they already have 3 orders in progress or have placed 5 in the last 10 minutes. New orders start as `Received`; the status column also allows `Preparing`, `Ready` and `Collected` for US5 and US6. A student can cancel their own order with `POST /api/orders/{id}/cancel` while it is still `Received` (US23); apply `202611010001_cancel_order.sql` first.

Frontend (Node.js 22.12+):

```sh
cd frontend
npm install
npm run dev        # http://localhost:5173
```

Backend (Python 3.10+), in a separate terminal. It must run on port 8001, because the frontend forwards `/api` requests there.

```sh
cd backend
python -m venv .venv            # macOS/Linux: python3 -m venv .venv
.venv\Scripts\Activate.ps1      # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8001
```

You only need to create the venv and run `pip install` the first time. After that, activate the venv and start `uvicorn`.

If Windows says running scripts is disabled when you activate the venv, run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once.

The frontend opens on the login page. The backend's API docs (Swagger) are at http://127.0.0.1:8001/docs.

## Running tests

Unit tests replace Supabase with a fake, so they don't need a `.env` file or a network connection.

Backend, from `backend/` with the virtual environment active:

```sh
pip install -r requirements-dev.txt       # pinned versions
ruff check .                              # lint
mypy                                      # type check
pytest -m "not integration"               # unit tests
pytest -m integration                     # integration tests (need local Supabase, below)
pytest --cov=app --cov-branch --cov-report=term-missing
```

Frontend, from `frontend/`:

```sh
npm run lint              # ESLint
npm run test:unit         # unit and component tests
npm run test:integration  # *.integration.test.jsx
npm run coverage          # all Vitest tests with branch coverage (fails below 70%)
npm run test:cart         # cart logic tests only
npm run build             # production build
```

End-to-end (Playwright), from `frontend/`. The first time, download the browser with `npx playwright install chromium`.

```sh
npm run test:e2e    # starts the dev server itself (and the backend when a test user is set)
```

**Integration tests use a throwaway local Supabase**, never the team's hosted project. In CI, [start-local-supabase.sh](.github/scripts/start-local-supabase.sh) starts it in Docker, applies `supabase/migrations`, and creates a test user. To run these tests yourself, install Docker and the [Supabase CLI](https://supabase.com/docs/guides/local-development), run `supabase start` from the repo root, and set `SUPABASE_URL`, `SUPABASE_KEY`, `PUB_ORDER_TEST_EMAIL`, `PUB_ORDER_TEST_PASSWORD` and `PUB_ORDER_TEST_SERVICE_KEY` to the local values. Tests that change data refuse to run unless `SUPABASE_URL` is `127.0.0.1` or `localhost`. The test variables deliberately don't start with `SUPABASE_`, because the frontend sends every `SUPABASE_*` value to the browser.

**CI/CD.** GitHub Actions ([tests.yml](.github/workflows/tests.yml)) runs on every pull request and every push to `main`:

- **backend** and **frontend:** install → lint → type check (backend only) → unit tests → integration tests → coverage report, stopping at the first failure. The backend job also checks the menu migration and its permissions.
- **security:** in parallel with the test jobs, scans for secrets in the whole git history (gitleaks), runs static analysis (Bandit for Python, Semgrep for Python and JavaScript) and audits dependencies (`pip-audit`, `npm audit --audit-level=high`). Every scan runs even if an earlier one fails, and any High finding fails the check. Scanner versions are pinned in `backend/requirements-security.txt`; known false positives are listed with reasons in `.gitleaksignore`. Results and triage: [docs/security/scans/](docs/security/scans/README.md).
- **e2e:** browser tests against the real stack after both pass.
- **image:** on every pull request, builds the Docker image (a broken Dockerfile fails the check) and smoke-tests the container. On a push to `main` it pushes the image to GitHub Container Registry as `ghcr.io/brinkw/pub-order:<commit SHA>`.
- **deploy-staging** and **staging-smoke** run on pushes to `main` after the backend, frontend, end-to-end, security, and image jobs pass. CI migrates and seeds staging, deploys the commit's image, then verifies health, student sign-in, and placing, reading back, and cancelling an order. Runs are queued so a later deploy can't interrupt a smoke test.
- **Monitor** ([monitor.yml](.github/workflows/monitor.yml)) checks production health and the crowd meter hourly. It opens or updates an alert issue when production is down and closes it after recovery. See the [monitoring guide](docs/ops/monitoring.md).
- **deliver** packages a runnable ZIP as a GitHub Actions artifact. [Production releases](#deploy) use the container image that passed staging smoke tests.

Packaged builds read the Supabase URL and public anon/publishable key from the root `.env` at server startup and expose those public values through `/config.js`. No GitHub build secrets or frontend rebuild are needed. Never use a service-role key as `SUPABASE_KEY`. Apply the included `migrations/` SQL files in filename order to the configured project before use.

The frontend job also checks that the production build succeeds. See [docs/testing.md](docs/testing.md) for a list of every test and what it checks.

For trying the API by hand, use the Swagger UI at `/docs` on the running backend.

## Deploy

There are two environments on [Render](https://render.com), each with its own Supabase project:

| | Staging | Production |
|---|---|---|
| URL | https://pub-order-staging.onrender.com | https://pub-order-prod.onrender.com |
| Deployed | Automatically after checks pass on `main` (`deploy-staging` job) | From an approved `v*` release tag, with manual rollback to a previous release |
| What runs | The image built for that commit | The same image that passed on staging (never rebuilt) |
| Database | Staging Supabase project, with seed data and a smoke-test account | Production Supabase project, with only the grader accounts |

GitHub Actions publishes a Docker image for each successful build on `main`. Render deploys the specified image through its deploy hook ([render.yaml](render.yaml), [render-deploy.sh](.github/scripts/render-deploy.sh)). The staging deployment and production promotion apply migrations in CI with `supabase db push`. A rollback redeploys an earlier image and leaves the database schema in place. Free instances sleep after 15 minutes idle, so open the site a minute before a demo.

**Secrets** live in Render (each service's `SUPABASE_URL` and anon `SUPABASE_KEY`, and optionally `RESEND_API_KEY` and `NOTIFICATION_FROM_EMAIL`) and in GitHub Environments (`staging` and `production`: the database URL, Render deploy hook and, for staging only, the service key and smoke-test account). None are in the repository. `SUPABASE_KEY` is always the public anon/publishable key.

**Releasing.** Merge a pull request that bumps `VERSION` and adds its `CHANGELOG.md` section. After staging smoke tests pass, tag that exact commit with `v<version>`. The Release workflow verifies the commit, waits for teammate approval, deploys the tested image to production, and publishes the GitHub Release. For promotion and rollback steps, see the [operations runbook](docs/ops/RUNBOOK.md). For one-time configuration and hosting decisions, see the [release setup](docs/ops/release-setup.md), [hosting ADR](docs/adr/adr-002-hosting-and-release.md), and [deployment diagram](docs/diagrams/07-deployment.png).

**Health, logs and monitoring.** `/api/health` reports the running version, commit and whether the database answers. The API writes one JSON log line per request to Render's **Logs** tab, tagged with a request ID that is also returned in the `X-Request-ID` header, so any request can be found by searching for its ID. `LOG_LEVEL` sets the level (default INFO). How to read the logs, the hourly monitor, and what to do when an alert fires are in [docs/ops/monitoring.md](docs/ops/monitoring.md).

**Kitchen accounts.** Every sign-up is a student (SEC-01). Kitchen access is granted only in the database: `update public.profiles set role = 'kitchen' where user_id = (select id from auth.users where email = '<staff email>');` in that project's SQL editor.

**Menu stock.** Each menu item starts with 10 servings. Placing an order decrements the selected items atomically, cancelling a new order returns those servings, and reaching zero automatically marks the item unavailable. Kitchen staff can use the kitchen screen to reset an item to 10.

## Team

This project is being developed as a group project at Vanderbilt University.

## Release notes and operations

- [Changelog](CHANGELOG.md)
- [Published releases](https://github.com/BrinkW/Pub-Order/releases)

## Future work

- Support a fuller local Supabase setup so developers can exercise Realtime updates in Compose.
- Evaluate the app with live dining workflows before a campus rollout.
