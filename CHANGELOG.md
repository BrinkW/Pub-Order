# Changelog

User-visible changes for Pub-Order are recorded here.

## [Unreleased]

### Added

- Vanderbilt student sign-in, menu browsing, meal customization, cart review, and order placement.
- Order history, pickup status tracking, cancellation while an order is Received, and reordering from completed orders.
- In-app and opt-in browser notifications when an order moves to Preparing or Ready.
- Dietary markers and a staff-managed crowd level on the menu.
- Kitchen tools for updating order status and item availability.
- Local Docker Compose setup and separate hosted staging and production environments.

### Known limitations

- Local Docker Compose uses polling for order status updates.
- Hosted services on Render's free tier can take time to respond after sitting idle.
