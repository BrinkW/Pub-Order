# Pub-Order operations runbook

| Environment | Application | Health check |
|---|---|---|
| Staging | [Staging site](https://pub-order-staging.onrender.com) | [Staging health](https://pub-order-staging.onrender.com/api/health) |
| Production | [Production site](https://pub-order-prod.onrender.com) | [Production health](https://pub-order-prod.onrender.com/api/health) |

Use [GitHub Actions](https://github.com/BrinkW/Pub-Order/actions) for workflow status, [Render](https://dashboard.render.com/) for service events and application logs, and [Supabase](https://supabase.com/dashboard) for each environment's database and authentication logs. The app image is stored in GitHub Container Registry. See [release setup](release-setup.md) for access and configuration.

## Verify staging

1. In **Actions → Tests**, open the run for the merge commit. Check the image, staging deploy, and staging smoke jobs.
2. Open the staging health URL and verify that the database is reachable and the response identifies the expected version and commit.
3. Before releasing, confirm the deployed smoke run covered health, login, and an order that can be read back. Save the run link, commit SHA, and output for the sprint report.

If staging fails, inspect the failed Actions step and Render logs. A missing passing smoke run for the tagged commit stops the Release workflow at verification.

## Promote to production

1. Prepare a release PR with the target version in `VERSION` and a matching version heading in [CHANGELOG.md](../../CHANGELOG.md).
2. After merge, wait for staging smoke tests to pass on that exact commit. Follow the [promotion procedure](release-setup.md#promote-to-production) to tag it.
3. A teammate approves the production deployment in **Actions → Release**. Verify the expected version and commit at the production health URL, then sign in with a grader account and confirm the core ordering flow.
4. Save the approval, deployment run, production health response, and GitHub Release URL.

## Recover a bad release

1. Record when the issue was detected, the affected behavior, and the last good published tag.
2. In **Actions → Release → Run workflow**, run from `main` with the last good tag. Once a teammate approves, the workflow redeploys the corresponding image.
3. Verify the old version and commit at the production health URL. Repeat the check that detected the issue. Record the recovery time and save the workflow link.
4. Fix the regression through a new PR. The image rollback leaves the database schema in place. If the migration failed or already changed the schema, follow the [database recovery steps](release-setup.md#if-a-migration-fails-or-was-wrong).

For the sprint drill, choose a harmless regression in a noncritical feature and keep the database schema compatible with both versions. Capture the bad behavior, rollback run, restored behavior, and elapsed time from detection to recovery.
