# Broker onboarding

Normally there is nothing to do. Brokers and their applications are detected automatically:

1. **Broker.** Taken from a broker field in the logs (for example `fields.Broker = ZERODHA`). If the logs have none, which is the case on the current cluster, the index name prefix is used: `kedia-2026.11.13` → **KEDIA**, `univest-*` → **UNIVEST**. Infrastructure indices (metricbeat-\*, filebeat-\* …) never become brokers.
2. **Applications.** Every application in that broker's indices is monitored (from `fields.Application`). One that logged `HeartBeat : OK` within the timeout is UP; one with no recent heartbeat, or that has never sent one, is DOWN.
3. **Isolation.** Each broker reads only its own indices, so the same application name under two brokers is two separate cards.

## After a new broker appears

* **Settings → Broker display names:** give it a friendly name (the code stays the same).
* **Users & Access:** tick the new broker for the people who should see it. Admins see every broker automatically.

## Checklist for a new broker

- [ ] Its logs reach Elasticsearch in their own index family (`<broker>-YYYY.MM.DD`) or carry a broker field.
- [ ] Its applications log the exact heartbeat text `HeartBeat : OK` (configurable via the `heartbeat.default_message` setting).
- [ ] Within a minute of the first heartbeat (or of the next discovery run, at most 5 minutes later) the broker appears in the sidebar.
- [ ] Stopping one application turns its card red after the timeout without refreshing the page, and green again when it resumes.

## Switching automatic detection off

Through the API, as an admin: `PUT /api/v1/settings/discovery.broker_from_index_name` with `{"value": false}` (brokers only from a broker field) or `discovery.auto_approve` `false` (nothing is monitored without a person). There is no screen for this, by design.
