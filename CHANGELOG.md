# Changelog

User-visible changes for Pub-Order are recorded here.

## [1.0.1] - 2026-12-08

**Withdrawn.** Rollback drill: production was rolled back to 1.0.0 the same day, and the change was reverted on `main`.

Rollback drill release. This version deliberately breaks the crowd meter on the menu page (it shows "Crowd level is temporarily unavailable"), so the team can practice detecting a bad release in production and rolling back to 1.0.0. Everything else is unchanged from 1.0.0.

## [1.0.0] - 2026-12-08

### First Production Release

Pub-Order lets Vanderbilt students order from The Pub at Overcup Oak and track their meal through pickup. Kitchen staff can manage incoming orders and keep students informed about wait times and availability.

#### Student ordering and pickup

- Browse the menu and its dietary and allergen markers, customize a meal, and place the order with a Vanderbilt account.
- Check the staff-reported crowd level, the number of orders in progress, and an estimated wait before ordering.
- Order for pickup as soon as possible or schedule a meal 15 minutes to 7 days ahead.
- Track pickup status in **My orders**, cancel an order while it's **Received**, or reorder a completed meal. Get in-app and optional browser alerts when an order moves to **Preparing** or **Ready**.

#### Kitchen

- View incoming and scheduled orders, update pickup status and the crowd level, and email students at each new order stage when email is configured.
- Track stock as orders are placed. Items sell out automatically at zero, and staff can restock them to 10. Concurrent orders and stock updates are coordinated to prevent overselling.

#### Deployment and operations

- Run the app and its local database with Docker Compose. Hosted staging and production use separate databases.
- Deploy to staging automatically and check health, sign-in, and order placement. Promote the same tested image to production after approval, with rollback to a previously released image available from GitHub Actions.
- Check the deployed version, commit, and database reachability from the health endpoint. Structured logs include request IDs, and an hourly production check opens a GitHub issue when the site or its crowd meter stops working.
- Use the [README user guide](https://github.com/BrinkW/Pub-Order#user-guide) and the [operations runbook](https://github.com/BrinkW/Pub-Order/blob/main/docs/ops/RUNBOOK.md) to get started and recover a deployment.

#### Test accounts for graders

Sign in at https://pub-order-prod.onrender.com. These are demo accounts on production, which holds no real data.

| Role | Email | Password |
|---|---|---|
| Student | `pub-grader-student@vanderbilt.edu` | `pubgraderdemo` |
| Kitchen | `pub-grader-kitchen@vanderbilt.edu` | `pubgraderdemo` |

#### Known issues

- Local Docker Compose uses polling for order status updates.
- Hosted services on Render's free tier can take time to respond after sitting idle.

## [1.0.0-rc1] - 2026-12-08

Release candidate for 1.0.0 at feature freeze. It contains every feature listed under 1.0.0 above. It was deployed to staging and promoted to production as a pre-release to rehearse the release. After the freeze, only bug fixes, tests and documentation are merged.
