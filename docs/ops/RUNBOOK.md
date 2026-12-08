# Pub-Order operations runbook

How to deploy, promote and roll back Pub-Order, where to look when something goes wrong, and the failures we know about. One-time setup (accounts, secrets, Render services) is in [release setup](release-setup.md); health, logs and monitoring details are in [monitoring](monitoring.md).

## System overview

| | Staging | Production |
|---|---|---|
| Site | [pub-order-staging.onrender.com](https://pub-order-staging.onrender.com) | [pub-order-prod.onrender.com](https://pub-order-prod.onrender.com) |
| Health | [staging /api/health](https://pub-order-staging.onrender.com/api/health) | [production /api/health](https://pub-order-prod.onrender.com/api/health) |
| Host | Render web service `pub-order-staging` (free plan, image-backed, auto-deploy off) | Render web service `pub-order-prod` (same setup) |
| Image | `ghcr.io/brinkw/pub-order:<commit SHA>`, built once per merge | The same image, retagged `ghcr.io/brinkw/pub-order:vX.Y.Z` (never rebuilt) |
| Database and auth | Supabase project for staging, filled by [seed_staging.py](../../.github/scripts/seed_staging.py) | A separate Supabase project; its only accounts are the grader accounts in the README |
| Deployed by | [tests.yml](../../.github/workflows/tests.yml) on every merge to `main` | [release.yml](../../.github/workflows/release.yml) on a `v*` tag, or a manual run to roll back |

The registry is GitHub Container Registry (the `pub-order` package is public, so Render pulls it without credentials). Secrets live in the GitHub Environments `staging` and `production` and in each Render service's environment, never in the repository.

**Who has access** (names, not passwords):

- **GitHub repository:** BrinkW (admin; the only person who can push `v*` tags), hamayunrz, ibrahimboudaoud and LukeA25 (write), plus a course staff account.
- **Production approvals:** BrinkW, hamayunrz, ibrahimboudaoud and LukeA25. Whoever triggers a deployment can't approve it.
- **Render and Supabase:** BrinkW (account owner for both Render services and both Supabase projects).

## Deploy to staging

- **Trigger:** every merge to `main`. Nobody deploys from a laptop.
- **What happens:** the **Tests** workflow builds and tests the commit, pushes its image to GHCR, then `deploy-staging` runs `supabase db push` on the staging database, runs the seed script (smoke account, demo kitchen account, every item back to 10 in stock), calls the Render deploy hook with that commit's image, and waits until staging's `/api/health` reports the commit. `staging-smoke` then checks health, the page, sign-in and placing an order.
- **Where to watch:** **Actions → Tests** → the run for the merge commit. The `staging-smoke` job's summary has a table of the four checks.
- **How long:** about 5–6 minutes from merge to green smoke tests (about 8 if Render is asleep).
- **Check afterwards:** staging `/api/health` shows the expected `version` and `commit` and `"database": "reachable"`.

If staging fails, open the failed step and the Render logs for `pub-order-staging`. A commit without a passing `staging-smoke` run can't be promoted.

## Promote to production

1. Merge a release PR that sets `VERSION` (for example `1.0.0`) and adds a matching `## [1.0.0]` section to [CHANGELOG.md](../../CHANGELOG.md). Wait for that merge's `staging-smoke` to pass.
2. A repository admin tags that merge commit and pushes the tag:

   ```sh
   git fetch origin
   git tag v1.0.0 <merge commit SHA>
   git push origin v1.0.0
   ```

3. **Actions → Release** starts. `verify` checks that the commit is on `main`, `VERSION` matches the tag, the image exists, and `staging-smoke` passed for that commit. If any check fails, nothing is deployed.
4. `promote` waits for approval: a teammate other than the tagger opens the run, chooses **Review deployments**, ticks **production** and approves. It then retags the image, runs `supabase db push` on production, deploys through the production deploy hook, waits for `/api/health`, and publishes the GitHub Release from the CHANGELOG section (versions with a `-` suffix, such as `-rc1`, become pre-releases).
5. **How long:** about 3–5 minutes after approval.
6. **Check afterwards:** production `/api/health` shows the new version and the **same commit as staging**; sign in with a grader account and place an order; the Releases page shows the new release.

To retry a release that failed partway, open its tag-push run and use **Re-run failed jobs**. Don't start a manual run for a new version: a manual run only redeploys a version that already has a GitHub Release.

## Roll back

1. Note when the problem was detected, what is broken, and the last good release (Releases page, or the previous version in production's health history).
2. **Actions → Release → Run workflow**, branch `main`, tag = the last good release (for example `v1.0.0`).
3. A teammate approves. The workflow redeploys that release's image, already in GHCR, without rebuilding it and without running migrations.
4. Check that production `/api/health` shows the old version and commit, and repeat the check that found the problem (for a Monitor alert, run **Actions → Monitor → Run workflow** with `production`; it closes the alert issue when it passes).
5. Fix the problem in a PR. Production stays on the old release until a new version is promoted.

**If a migration already ran:** a rollback doesn't undo schema changes, so migrations must stay compatible with the previous release. If the schema itself is wrong, write a forward migration that repairs it and release it normally. If data was lost, follow [the database recovery steps](release-setup.md#if-a-migration-fails-or-was-wrong). If `supabase db push` fails during a deploy, the deploy stops before the new image goes live: open the failed step, check the Supabase project's logs, fix the migration in a PR and release again.

### Rollback drill, 8 December 2026

We released a deliberately broken version and rolled it back by following the steps above.

| Time (UTC) | What happened |
|---|---|
| 08:22–08:30 | **v1.0.1** promoted after approval. It made `GET /api/crowd` fail with 500, so the menu showed "Crowd level is temporarily unavailable". `/api/health` stayed green and the staging smoke tests passed, because neither calls the crowd meter. |
| 08:32 | **Detected.** The Monitor (run [48020358663](https://github.com/BrinkW/Pub-Order/actions/runs/48020358663)) failed three tries and opened issue [#60](https://github.com/BrinkW/Pub-Order/issues/60), "Alert: production is down", with request ID `monitor-crowd-48020358663-3`. |
| 08:33–08:35 | **Rolled back.** Release run [48020681665](https://github.com/BrinkW/Pub-Order/actions/runs/48020681665), manual run with `v1.0.0`, approved by LukeA25. Production health showed `1.0.0` again. |
| 08:35 | **Recovered.** The Monitor passed (run [48021068978](https://github.com/BrinkW/Pub-Order/actions/runs/48021068978)) and closed #60. |

**Time from detection to recovery: 3 minutes 26 seconds** (#60 opened 08:32:25, closed 08:35:51). The drill code was then reverted on `main` (#61), and the CHANGELOG keeps 1.0.1 marked as withdrawn.

## Where to look

- **Pipeline status:** [GitHub Actions](https://github.com/BrinkW/Pub-Order/actions): **Tests** (pull requests and staging), **Release** (production), **Monitor** (hourly production check).
- **Alerts:** the Monitor checks production's `/api/health` and then `/api/crowd` every hour. When either fails three tries in a row, it opens an issue titled "Alert: production is down" and closes it after a later check passes. See [when an alert fires](monitoring.md#when-an-alert-fires).
- **Application logs:** [Render dashboard](https://dashboard.render.com/) → the service → **Logs**. Each line is JSON with a level, a logger (`pub_order.request`, `pub_order.security`, `pub_order.health`, `pub_order.error`) and a `request_id`. Every response carries the same ID in its `X-Request-ID` header, and error responses include it as `requestId`, so search the logs for that ID. See [logs](monitoring.md#logs).
- **Host dashboard:** Render → the service → **Events** (deploys, health check failures, restarts).
- **Database and sign-in:** [Supabase dashboard](https://supabase.com/dashboard) → the staging or production project → **Logs** and **Database → Migrations**.

## Known failure modes

| Failure | What you see | What to do |
|---|---|---|
| **Cold start.** Free Render services sleep after about 15 minutes without traffic. | The first request takes up to a minute; the site looks down for a moment. | Wait, or open `/api/health` a minute before a demo. The deploy and Monitor checks already wait and retry. |
| **Supabase project paused.** Free projects pause after a week without traffic. | `/api/health` answers 503 with `"database": "unreachable"`; sign-in fails. | Restore the project in the Supabase dashboard. The hourly Monitor's traffic normally keeps production awake. |
| **Free-tier limits.** Render's free plan has a monthly budget of instance hours across services; Supabase's free plan limits database size and has no point-in-time backups. | Services stop answering near the end of the month, or Supabase warns about usage. | Check usage in each dashboard. Don't run a 5-minute uptime monitor all month. Take a manual export of production before risky migrations. |
| **Expired or changed secrets.** A regenerated Render deploy hook, a changed database password or rotated Supabase keys. | `deploy-staging` or `promote` fails at the deploy-hook or `supabase db push` step, or the app answers 503 for everything that touches Supabase. | Update the GitHub Environment secret (`RENDER_DEPLOY_HOOK`, `STAGING_DB_URL`, `PROD_DB_URL`, `STAGING_SERVICE_KEY`) or the Render service's `SUPABASE_URL`/`SUPABASE_KEY`, then use **Re-run failed jobs**. |
| **Image can't be pulled.** The GHCR package became private. | The Render deploy fails and keeps the old version. | Make the `pub-order` package public again (GitHub → Packages → `pub-order` → Package settings). |
| **Smoke account blocked.** The staging smoke student hits the order limits, or an item is out of stock. | `staging-smoke` fails at the **order** check. | The seed script clears the smoke account's orders and restocks every item on each deploy. Re-run the Tests workflow, or run the seed step again. |
