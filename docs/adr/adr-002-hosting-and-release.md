# ADR-002: Host on Render from GHCR images, with a Supabase project per environment

- **Status:** Accepted (Sprint 5, December 2026)
- **Related:** [ADR-001](../security/adr-001.md) (security rules live in the database), [deployment diagram](../diagrams/07-deployment.png), [pipeline diagram](../diagrams/05-ci-pipeline.png), [release setup](../ops/release-setup.md)

## Context

Release 1.0 needs two environments: staging, deployed on every merge to `main`, and production, deployed only by promoting a build that already passed on staging. Both must use free tiers.

The app is already one process: `backend/serve.py` serves the React build at `/` and FastAPI at `/api`, and hands the browser its public Supabase settings at runtime through `/config.js`. So one Docker image can run in any environment, and the frontend never needs rebuilding per environment. Auth and data are in Supabase. All authorization rules are in Postgres (ADR-001), so each environment's database has to be migrated, not just its code deployed.

In Sprint 4, staging ran on Render, which built the Dockerfile itself from `main`. That doesn't meet "deploy the same image that passed staging": production would be a second build.

## Options considered

| Option | For | Against |
|---|---|---|
| **Render, image-backed services pulling from GHCR** (chosen) | Free web services with HTTPS and health checks. Already used for staging in Sprint 4. A deploy hook can name an exact image (`imgURL`), so GitHub Actions decides what runs. | Free instances sleep after 15 minutes idle (about a minute to wake). One free instance per service. |
| Render building from the repository (Sprint 4 setup) | Least setup. | Each environment rebuilds, so production isn't the image staging tested. Deploys come from Render, not from our pipeline's approval gate. |
| Fly.io | Runs images directly, fast cold starts, regions. | Needs a payment card even for the free allowance. Deploys use `flyctl` and its own token, more to learn this late. |
| Railway | Simple image deploys. | The free trial credit runs out. Not suitable for a URL graders open after the semester. |
| Vercel (frontend) + a container host (API) | Fast static frontend. | Two deploys per release, CORS between origins, and `/config.js` would need replacing. Our one-process image already works. |

For the database, we compared one Supabase project with separate schemas against **one Supabase project per environment** (chosen). The free tier allows two projects. Separate projects keep production's accounts, data and keys apart from staging's seed data and smoke-test account. Auth settings (site URL, redirect URLs) can also differ, which schemas can't do.

## Decision

- **One image per commit.** The `image` job in `tests.yml` builds the Dockerfile on every pull request. On every merge it pushes `ghcr.io/brinkw/pub-order:<commit SHA>`, with `VERSION` and the SHA baked in for `/api/health`.
- **Staging** (`pub-order-staging` on Render, staging Supabase project):
  - On every merge, `deploy-staging` runs `supabase db push` against the staging database and runs the seed script.
  - It then calls Render's deploy hook with that commit's image and waits until `/api/health` reports the SHA.
  - `staging-smoke` then runs against the staging URL.
- **Production** (`pub-order-prod` on Render, production Supabase project): `release.yml`, started by a `v*` tag.
  - **verify** checks that:
    - the commit is on `main`;
    - `VERSION` matches the tag;
    - the image exists;
    - that commit's `staging-smoke` job passed.
  - **promote** waits for a teammate's approval in the `production` GitHub Environment.
  - It then retags the same image as `v*` (no rebuild), migrates the production database, deploys, waits for `/api/health`, and publishes the GitHub Release.
- **Rollback** is the same workflow run by hand with an earlier tag, so it redeploys an image that is still in GHCR. Migrations only move forward. A bad migration is fixed with a new migration, not undone.
- **Secrets per environment:**
  - Render holds each service's runtime settings (its own `SUPABASE_URL`, anon key, and optional Resend key).
  - The `staging` and `production` GitHub Environments hold:
    - the database URL;
    - the deploy hook;
    - for staging only, the service key and the smoke-test account.
  - Nothing is in the repository.
- **Local:** `docker compose up` runs the same image with Postgres, Auth, PostgREST, a migration runner and an nginx gateway. It uses Supabase's public local-demo keys, so no setup is needed.

**Deploy only from main.** The repository is public, so GitHub Environment approvals and tag rulesets are free.
- Only admins can create `v*` tags (tag ruleset).
- The `production` environment only accepts `main` and `v*`.
- **verify** refuses any commit that isn't on `main`.
- Render's services have auto-deploy off, and only the pipeline holds their deploy hooks.

## Cost

$0 in total:
- Render: two free web services.
- Supabase: two free projects.
- GHCR: free for a public package.
- GitHub Actions: free for a public repository.

## Trade-offs and consequences

- **Cold starts.** Free Render services sleep after 15 minutes idle; the first request then takes about a minute. The staging deploy job and smoke tests allow for that (15-minute health wait). Open production a minute before a demo.
- **Supabase pausing.** A free project pauses after a week without activity. Every merge touches staging; production must be opened or restored before the final presentation. `/api/health` returns 503 with `database: unreachable` while it is paused, so monitoring and smoke tests see it.
- **Data location.** Both Render services are in Ohio (US East). The Supabase projects are in a US region. No data leaves the US.
- **Free-tier limits.** Each service has one instance with 512 MB RAM and no horizontal scaling. That's fine for a class demo, not for real Pub traffic. Supabase's built-in email sender is rate-limited, so confirmation emails beyond a few per hour need custom SMTP.
- **Migrations aren't reversible.** A rollback restores the previous image but leaves the database at the newer schema. Migrations must stay backward compatible for one release; the release setup doc covers what to do when one fails.
- **No Realtime locally.** The compose stack omits Supabase Realtime. Order updates fall back to the app's 15-second polling. Staging and production use hosted Realtime.
- **One image for all environments.** Because the browser reads its Supabase settings from `/config.js` at runtime, the same image works everywhere. A setting baked into the frontend at build time would break build once, deploy many.
