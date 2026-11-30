# Rollback and removal

Nothing here touches Grafana, the Grafana Emailer, Elasticsearch, Prometheus, nginx or AWS.

## A. Roll back to the previous release (after an upgrade)

```bash
sudo bash /opt/modern-algos-heartbeat-platform/current/deploy/scripts/rollback.sh
```

The script does the following:

1. Stops `ma-heartbeat-*`.
2. Points `current` back to the previous release, as recorded by `install.sh` in `previous-release`. You can pass a release directory instead.
3. Re-installs that release's unit files.
4. Starts the services and runs the health check.

The database is kept. If the newer release changed the database schema, restore the `pre-upgrade` backup that `install.sh` took, in the same step:

```bash
sudo bash .../rollback.sh --with-db /opt/modern-algos-heartbeat-platform/backups/<time>-pre-upgrade
```

Release 2.0.0 has a single schema revision (`0001`), so there is nothing to downgrade between 2.0.0 builds.

## B. Stop the platform, keep everything

```bash
sudo systemctl disable --now ma-heartbeat-api ma-heartbeat-worker
```

This frees port 8090 immediately. No other service is affected.

## C. Complete removal (back to the state before installation)

```bash
sudo systemctl disable --now ma-heartbeat-api ma-heartbeat-worker
sudo bash /opt/modern-algos-heartbeat-platform/current/deploy/scripts/backup.sh final      # optional, keeps a copy
sudo cp -a /opt/modern-algos-heartbeat-platform/backups /root/ma-heartbeat-backups-$(date +%F)  # optional
sudo rm /etc/systemd/system/ma-heartbeat-api.service /etc/systemd/system/ma-heartbeat-worker.service
sudo systemctl daemon-reload
sudo rm -rf /opt/modern-algos-heartbeat-platform
sudo userdel ma-heartbeat; sudo groupdel ma-heartbeat 2>/dev/null || true
```

If the installer archived a pre-existing directory, you can put it back:

```bash
sudo tar -C /opt -xzf /opt/modern-algos-heartbeat-platform.preinstall-<time>.tar.gz
```

If you enabled the optional nginx site, removing it is a separate authorised change:

1. Remove `/etc/nginx/sites-enabled/heartbeat-platform.conf` and `/etc/nginx/ma-heartbeat-proxy-params.conf`.
2. Run `nginx -t`.
3. Reload nginx.

## Rehearsal evidence

In the sandbox the following sequence was run:

1. `install.sh` was run twice; the second run took the upgrade path and a `pre-upgrade` backup.
2. `rollback.sh` switched `current` back to the first release.
3. The services were started from the rolled-back release and the health check passed (12/12).

The `systemctl` calls were recorded by a stand-in. They were limited to `daemon-reload` and `stop`/`start`/`restart` of `ma-heartbeat-api` and `ma-heartbeat-worker`, plus read-only `is-active` / `list-units` queries.
