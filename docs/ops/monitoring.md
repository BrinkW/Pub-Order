# Health, logs, smoke tests and monitoring

How to tell whether Pub-Order is up, find out what went wrong, and show it for the report. The deploy, promote and rollback steps are in [release-setup.md](release-setup.md).

| Piece | Where | Item |
|---|---|---|
| `GET /api/health` (also `HEAD`) | [backend/app/health.py](../../backend/app/health.py) | EN-11 |
| Structured JSON logs with request IDs | [backend/app/logs.py](../../backend/app/logs.py) | EN-12 |
| Staging smoke tests (health, login, order) | [.github/scripts/staging_smoke.py](../../.github/scripts/staging_smoke.py), `staging-smoke` job in [tests.yml](../../.github/workflows/tests.yml) | EN-10 |
| Hourly production monitor with alert issues | [.github/workflows/monitor.yml](../../.github/workflows/monitor.yml), [.github/scripts/monitor_health.py](../../.github/scripts/monitor_health.py) | EN-13 |

## Health endpoint

`GET /api/health` returns the build and whether the database answers:

```json
{"status": "ok", "version": "1.0.0", "commit": "<40-char SHA>", "database": "reachable"}
```

- **200** when Supabase answers a one-row read of the public menu. **503** with `"status": "degraded"` and `"database": "unreachable"` when it doesn't (paused project, wrong key, network error). The response is never cached.
- `version` comes from the `VERSION` file and `commit` from the commit SHA, both baked into the image by CI. That's how the deploy jobs know which build is answering.
- A failed check writes a WARNING log line with the reason (for example `Supabase answered HTTP 401` or `ConnectError calling Supabase`).
- It is called by Render's health check, `wait-for-health.sh` after each deploy, the staging smoke tests and the Monitor workflow.

## Logs

The app writes one JSON object per line to stdout, which Render keeps under the service's **Logs** tab. For example, one failed health check:

```json
{"time": "2026-12-07T21:54:37.152+00:00", "level": "WARNING", "logger": "pub_order.health", "request_id": "monitor-12345-1", "message": "health check: database unreachable", "event": "health_degraded", "reason": "ConnectError calling Supabase"}
{"time": "2026-12-07T21:54:37.153+00:00", "level": "ERROR", "logger": "pub_order.request", "request_id": "monitor-12345-1", "message": "GET /api/health 503", "method": "GET", "path": "/api/health", "status": 503, "duration_ms": 40.9}
```

- **Request IDs.** Every API request gets one, returned in the `X-Request-ID` response header and put on every line logged while it runs. A caller can send its own: the smoke tests send `smoke-<run id>-<check>` and the monitor sends `monitor-<run id>-<attempt>`, so a failed check in GitHub can be matched to its log lines. An unexpected error returns a 500 whose body includes the request ID, so a user's report can be traced too.
- **Loggers.** `pub_order.request` writes one access line per request. `pub_order.security` logs refused requests (401/403, SEC-04). `pub_order.health` logs failed database checks. `pub_order.error` logs unhandled exceptions, with the traceback.
- **Levels.** The access line is INFO for success, WARNING for 4xx and ERROR for 5xx. A passing health check is DEBUG, because Render checks it every few seconds.
- **Settings.** `LOG_LEVEL` sets the level: `DEBUG`, `INFO` (default), `WARNING` or `ERROR`. Set it in the Render service's Environment tab; DEBUG also shows passing health checks. `LOG_FORMAT=text` prints readable lines for local development.
- **Never logged:** query strings, headers, request or response bodies, so tokens and passwords can't reach the logs, and no personal data: not client IP addresses, emails or names.
- **Finding a request in Render:** open the service → **Logs**, and type the request ID into the search box. To see only problems, search for `"level": "ERROR"` or `"level": "WARNING"`.

## Staging smoke tests

After every merge to `main`, `deploy-staging` deploys the commit's image to staging, and then `staging-smoke` runs `staging_smoke.py` against it. The checks run in order and stop at the first failure:

1. **health:** `/api/health` is 200, reports this commit and the `VERSION`, says the database is reachable, and sends an `X-Request-ID` header.
2. **site:** the page loads, and `/config.js` gives the browser a Supabase URL and public key.
3. **login:** the smoke student (`SMOKE_EMAIL`/`SMOKE_PASSWORD`, recreated by `seed_staging.py` on each deploy) signs in through Supabase Auth with that public key. `/api/me` returns the account as a student, and `/api/me` without a token is refused with 401.
4. **order:** places a one-swipe order (the first available entrée and drink), reads it back by id and in the order history, then cancels it so the kitchen board stays clean.

The results table appears on the run's **Summary** page. That makes a good screenshot of a successful staging deploy for the report. The order goes straight through the API, so no order email is sent.

### Demonstrating a blocked promotion

`release.yml`'s **verify** job refuses to promote a commit unless its `staging-smoke` job **succeeded**. A job that is still running, failed or was skipped all block. The easiest real demonstration uses the release itself, and needs an admin, who can push `v*` tags:

1. Merge the pull request that sets `VERSION` to the release version.
2. **Right away**, before that commit's `staging-smoke` has finished (deploying takes 8–15 minutes), tag the merge commit and push the tag:
   `git fetch origin && git tag v1.0.0 origin/main && git push origin v1.0.0`
3. **Actions → Release** for that tag: **verify** fails at *Staging smoke tests passed for this commit*, with `staging-smoke = not run` and *Promotion is blocked until staging is green*. **promote** never starts, so nothing reached production. Screenshot this (Figure A3).
4. When `staging-smoke` has passed, open the failed Release run and click **Re-run failed jobs**. **verify** passes, **promote** waits for approval, and a teammate approves (Figure A2).

To demonstrate a *failing* smoke test as well, break staging on purpose before a merge, using the steps in [Capturing an alert](#capturing-an-alert-for-the-report). The deploy's health wait then fails, `staging-smoke` is skipped, and a tag on that commit is blocked the same way. Restore staging afterwards and merge again.

## Monitoring

The **Monitor** workflow checks production's `/api/health` every hour, at about minute 23 (GitHub may start scheduled runs a few minutes late). Once health passes, it also checks the crowd meter, `/api/crowd`, which must answer the way the page expects: one of the four crowd levels and an `updatedAt` that is a timestamp or `null`. The staging smoke tests cover the critical path (health, sign-in, ordering) and block a release; the Monitor also covers a feature they don't. A broken feature can leave `/api/health` green, so Render's own health check would keep serving it.

- **Three tries, 30 seconds apart.** A free Render instance that is asleep can take about a minute to answer, so one failure is not an outage.
- **When production is down:**
  - It opens an issue titled *Alert: production is down*, labelled `alert:production`. If one is already open, it adds a *Still down* comment instead.
  - The issue lists the time, the result, the request ID to search for in the Render logs, and a link to the run.
  - The run fails. GitHub emails the person who last changed the workflow's schedule, and the repository's **Actions** tab shows it in red.
- **When it recovers:** the next passing check comments with the recovery time and closes the issue. The open-to-close time is the outage's duration.
- **Side effect:** the hourly request keeps the production Supabase project from pausing after a week without traffic (see ADR-002). It wakes the free Render instance for a few minutes each hour, which stays well within the free plan's monthly hours.
- **Run it by hand:** **Actions → Monitor → Run workflow**, then choose `production` or `staging`.

### One-time setup

1. Nothing is required if the URLs in the README are right. If a Render URL is different, add the repository variable `MONITOR_PROD_URL` (and optionally `MONITOR_STAGING_URL`): **Settings → Secrets and variables → Actions → Variables**. These are repository variables because `PROD_URL` belongs to the `production` environment, whose approval gate would hold up every check.
2. Everyone on the team should **Watch** the repository with at least **Issues** selected, so new alert issues reach everyone.
3. *(Optional)* For checks more often than hourly, add a free [UptimeRobot](https://uptimerobot.com) HTTP monitor on `<production URL>/api/health`, every 5 minutes, alerting the team's emails. `/api/health` also answers `HEAD`, which UptimeRobot sends by default. It returns 503 when the database is down, so an outage shows as down. Checking every 5 minutes keeps the free instance awake around the clock, which uses most of Render's free monthly hours. Use it around demos, not all month.

### Capturing an alert for the report

This makes a real alert on **staging**, so production is never touched. It takes about 10 minutes.

1. In Render, open `pub-order-staging` → **Environment**. Note the current `SUPABASE_KEY`, change it to `broken-on-purpose`, and save. Render restarts the service.
2. Open `<staging URL>/api/health`. It now returns 503 with `"database": "unreachable"`.
3. **Actions → Monitor → Run workflow → target: staging.** After three tries (about a minute):
   - the run fails;
   - an issue *Alert: staging is down* is opened;
   - GitHub emails the person who started the run.

   Screenshot the failed run's summary and the issue (Figure A5).
4. In the staging service's **Logs**, search for the request ID from the issue (for example `monitor-…-3`). You'll see the WARNING line `health check: database unreachable` with `"reason": "Supabase answered HTTP 401"`, followed by the ERROR access line. Screenshot it.
5. Set `SUPABASE_KEY` back to the value from step 1 and save. When `/api/health` shows `"database": "reachable"` again, run the Monitor on `staging` once more. The issue gets a *Recovered* comment and closes. Screenshot the closed issue.

## When an alert fires

1. Open the alert issue and `<URL>/api/health` in a browser.
2. Work out the cause from the health response and the logs (search the request ID in the issue):

| What you see | Likely cause | What to do |
|---|---|---|
| No answer for minutes, Render shows the service failed or "Deploy failed" | The new image doesn't start | Roll back: **Actions → Release → Run workflow** with the last good tag ([release-setup.md](release-setup.md#roll-back)) |
| 503 `database: unreachable`, reason a connect error or an unexpected Supabase status, and the Supabase dashboard shows the project paused | The Supabase project is paused (free projects pause after a week idle) | Supabase dashboard → the project → **Restore project** (a few minutes) |
| 503, reason `Supabase answered HTTP 401` | A wrong `SUPABASE_KEY` in Render | Fix the service's environment variable |
| 200, but users report errors | One feature is failing, not the whole site | Search the logs for `"level": "ERROR"`. A user's 500 shows a request ID to search for |
| A new version broke a feature | A bad release | Roll back to the last good tag, then fix forward ([release-setup.md](release-setup.md#roll-back)) |

3. After the fix, run **Monitor** by hand to confirm. A passing run closes the issue. Note the cause in a comment on the issue before it closes, or reopen it to add the note.
