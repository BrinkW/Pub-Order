# Release setup and procedures

How staging and production are wired, the one-time setup, and the exact steps to release and roll back. The decision behind it is [ADR-002](../adr/adr-002-hosting-and-release.md). The runbook (`docs/ops/RUNBOOK.md`) links here for the deploy, promote and rollback steps.

## What runs where

| | Staging | Production |
|---|---|---|
| Render service | `pub-order-staging` | `pub-order-prod` |
| URL (GitHub variable) | `STAGING_URL` | `PROD_URL` |
| Supabase project | staging (seed data, smoke-test account) | production (grader accounts only) |
| Deployed by | `deploy-staging` job in [tests.yml](../../.github/workflows/tests.yml), every merge to `main` | [release.yml](../../.github/workflows/release.yml), a `v*` tag plus approval |
| Image | `ghcr.io/brinkw/pub-order:<commit SHA>` | the same image, also tagged `:v<version>` |
| Health check | `/api/health` | `/api/health` |

## One-time setup

### 1. Supabase (two projects)
1. The existing hosted project becomes **staging**. Create a second free project for **production** in the same region.
2. In each project, open **Authentication → URL Configuration**:
   - Set **Site URL** to that environment's Render URL, and add it to **Redirect URLs**.
   - Keep `http://localhost:5173` on staging only.
3. In **Authentication → Sign In / Providers → Email**, turn on **Confirm email**, so a new account must prove it owns its `@vanderbilt.edu` address (SEC-02).
4. For each project, copy:
   - the **session pooler** connection string (Connect → Session pooler). GitHub's runners have no IPv6, so the direct connection string doesn't work from Actions.
   - the project URL and anon key, for Render.
   - for staging only, the service-role key.
5. **Staging only, once:** its migrations were applied by hand before the pipeline existed, so mark them as applied. Then `supabase db push` will only run new ones:
   ```sh
   supabase migration repair --db-url "<staging pooler URL>" --status applied \
     202610120001 202610180001 202610200001 202610210001 202610210002 202611010001 \
     202611110001 202611110002 202611110003 202611120001 202611120002 202611120003 \
     202611120004 202611120005
   ```
   This changes only the migration history table, not the schema. Production starts empty, so its first `db push` applies everything.
6. **Production grader accounts.** In the production project's **Authentication → Users → Add user**, create the grader student and kitchen accounts with **Auto Confirm**. Then grant the kitchen role in the SQL editor:
   `update public.profiles set role = 'kitchen' where user_id = (select id from auth.users where email = '<kitchen grader email>');`
   List these accounts in the README and the release notes. No other accounts go in production.

### 2. GitHub Container Registry
After the first merge pushes an image, open the `pub-order` package (profile → Packages) and set **Package settings → Change visibility → Public**. That lets Render pull without credentials. Under **Manage Actions access**, check that this repository has write access.

### 3. Render
Create both services by hand, after the GHCR package is public. They must exist before the first staging deploy, because that deploy needs the staging hook. [render.yaml](../../render.yaml) records the same settings.
1. **New → Web Service → Existing Image**, image `ghcr.io/brinkw/pub-order:main` (no credentials). Name `pub-order-staging` or `pub-order-prod`, region Ohio, Free instance, **Health Check Path** `/api/health`, auto-deploy off.
2. In each service's **Environment** tab, set `SUPABASE_URL` and `SUPABASE_KEY` (that project's anon key). You can also set `RESEND_API_KEY` and `NOTIFICATION_FROM_EMAIL`.
3. In each service's **Settings → Deploy Hook**, copy the hook URL.
4. Production's first deploy fails its health check because its database is still empty. The first release runs the migrations before deploying, which fixes it.
5. If the Sprint 4 `pub-order` service came from a Blueprint, turn off that Blueprint's auto-sync or delete it (keeping the service), so Render doesn't create duplicate services from the new `render.yaml`. Once staging deploys from the pipeline, suspend or delete the old service (it builds from source).

### 4. GitHub Environments (Settings → Environments)
- **staging**:
  - Secrets:
    - `STAGING_DB_URL` (pooler URL);
    - `STAGING_SERVICE_KEY`;
    - `RENDER_DEPLOY_HOOK` (staging hook);
    - `SMOKE_EMAIL` and `SMOKE_PASSWORD` (a `@vanderbilt.edu` address used only by smoke tests);
    - optionally `DEMO_KITCHEN_EMAIL` and `DEMO_KITCHEN_PASSWORD`.
  - Variables: `STAGING_URL` (Render URL) and `STAGING_SUPABASE_URL` (staging project URL).
  - Deployment branches: `main` only.
- **production**:
  - Secrets: `PROD_DB_URL` (pooler URL) and `RENDER_DEPLOY_HOOK` (production hook).
  - Variable: `PROD_URL`.
  - **Required reviewers:** the teammates other than the person releasing. Turn on **Prevent self-review**.
  - Deployment branches and tags: `main` (for manual rollbacks) and tags matching `v*`.

Secret names never start with `SUPABASE_`, because Vite sends every `SUPABASE_*` variable to the browser.

### 5. Tag protection (Settings → Rules → Rulesets → New tag ruleset)
Target tags matching `v*`. Restrict creations, updates and deletions, with only repository admins able to bypass. Together with the "commit is on main" check in `release.yml`, this means only a commit already on `main` can be released.

### 6. Monitoring
The Monitor workflow needs no secrets. If a Render URL differs from the one in the README, set the repository variables `MONITOR_PROD_URL` and `MONITOR_STAGING_URL`. Everyone on the team should watch the repository's issues, where alerts appear. See [monitoring.md](monitoring.md#one-time-setup).

## Deploy to staging
This happens automatically when a pull request merges into `main`. Watch it under **Actions → Tests → the merge commit**:
1. `image` pushes `:<sha>`.
2. `deploy-staging` migrates, seeds and deploys, then waits for `/api/health` to show the SHA.
3. `staging-smoke` checks health, login and an order against staging ([monitoring.md](monitoring.md#staging-smoke-tests)); the results table is on the run's Summary page.

It takes about 8–15 minutes in total; a cold Render start is most of it.

## Promote to production
1. Open a pull request that sets `VERSION` to the new version (for example `1.0.0`) and adds its `CHANGELOG.md` section. Merge it after approval.
2. Wait for that merge commit's `staging-smoke` to pass.
3. Tag the merge commit and push the tag (admins only):
   ```sh
   git fetch origin && git tag v1.0.0 origin/main && git push origin v1.0.0
   ```
4. **Actions → Release:** `verify` runs, then `promote` waits. A required reviewer opens the run and clicks **Review deployments → Approve**.
5. `promote` then:
   - retags the image;
   - runs the production migrations;
   - deploys, and waits for production's `/api/health` to show the SHA;
   - publishes the GitHub Release. Tags with a suffix such as `-rc1` are published as pre-releases.
6. Afterwards: open the production URL, sign in with a grader account, and check `/api/health` shows the new version.

If `verify` fails, nothing has been deployed. The message says why: not on main, VERSION mismatch, missing image, or no passing staging smoke run. To retry after fixing the cause (for example, the tag was pushed before staging-smoke finished), open that tag's failed Release run and click **Re-run failed jobs**. Don't start a manual run: it is only for rollbacks, and it skips migrations and the GitHub Release.

## Roll back
1. **Actions → Release → Run workflow.** Enter the last good tag (for example `v1.0.0`) and run it from `main`. Only a tag that already has a GitHub Release is accepted.
2. `verify` checks that the tag was released before, its commit is on main, `VERSION` matches, and it passed staging. `promote` waits for approval, then redeploys that tag's image, which is still in GHCR. It **doesn't** run migrations.
3. Watch `/api/health` report the old version. Record the time from detection to recovery.
4. Fix forward on `main` (revert the bad change in a pull request), then release a new patch version.

### If a migration fails or was wrong
- **The migration step failed:** the deploy stops before the new image goes out, and the old version keeps running.
  1. Fix the SQL in a new pull request: add a new migration, and never edit one that has already run.
  2. Merge it, then release again.
- **A migration ran but broke something:**
  1. Write a forward migration that repairs it.
  2. Merge it and release a new patch version.
  3. Rolling back the image alone doesn't undo schema changes. That's why migrations must stay compatible with the previous release.
- **Data was lost:** restore from Supabase's backups or a dashboard export. On the free tier, take a manual export (Database → Backups or `pg_dump` with the pooler URL) before a release that changes data.
