# Auto-sync, webhooks & health

[English](README.md) · [Français](../fr/automation.md)

← [Documentation](README.md)

## Auto-sync (Config → Planning)

Kavita has no outgoing HTTP webhooks for library updates. Auto-sync is the background path that fills new or pending series.

A **master switch** turns the whole card off (no timer, no scan hub). When it is on, pick **one** trigger:

* **Every X minutes** — same idea as before: series missing from the cache or still `PENDING`. Minutes are no longer the off switch (`0` used to mean off).
* **When a Kavita library scan finishes** — Meta listens on Kavita’s message hub (the same channel the Kavita UI uses). After a short quiet period — about fifteen seconds, long enough for the scan to truly settle — it compares the catalogue to a snapshot and enqueues **new** series only. Expect roughly twenty seconds between the end of the scan and the first series reaching the queue. An hours-long **safety net** (default 24, `0` = off) covers a scan that finished while Meta or the socket was down; its last run is now remembered in the database, so restarting the container no longer replays a full pass every time.

**Mode** applies to Auto-sync jobs only (not the dashboard batch, a row click, or Companion):

* **Auto** — writes, and can fill empty targeted fields. Optional force update.
* **Review** / **Super** — park for Manual Review (hidden if that sidebar category is off).

`DISABLED_LIBRARIES` is still a denylist of Kavita library IDs for **auto-sync only**. Dashboard, manual batch, and webhook see every library.

**Stop** on the dashboard also clears waiting Auto-sync jobs. A scrape already running finishes. Webhook and row-click jobs stay in the queue.

When an Auto-sync wave finishes, a teal button appears next to Manual Review (series count, completed, errors, titles). Closing the modal marks the report read. This is not the dashboard batch. Closed waves also feed a chapter on `/stats` (lifetime, from this version on — no backfill). The dashboard filter **Latest wave** keeps only the series from that report.

Older configs with only `AUTO_SYNC_INTERVAL`: `0` stays off; a positive value stays on with the minutes trigger. Scan is never turned on by itself.

## Webhook

`POST http://<your-metakavita-ip>:5010/webhook`

Prefer the header — a token in the query string ends up in reverse-proxy access logs, browser history and `Referer`:

```
X-Webhook-Token: <YOUR_WEBHOOK_TOKEN>
```

The historical query form still works (**legacy / deprecated**):

`POST http://<your-metakavita-ip>:5010/webhook?token=<YOUR_WEBHOOK_TOKEN>`

If both are supplied, the header wins.

In **Config → Planning** you get the base `/webhook` URL (no token in the query), a copyable token field, and a regenerate button.

```json
{
  "seriesId": 6827,
  "force": true
}
```

`seriesId` is enough. Optional legacy `"name"` is still accepted. `"force": true` forces a re-scrape.

Companion flags:

```json
{ "seriesId": 6827, "force": true, "auto": true }
{ "seriesId": 6827, "force": true, "super_review": true }
```

* `auto: true` — write even if Manual Review is on (**Auto** button).
* `super_review: true` — one-shot Super Review (wins over `auto`).

See [Companion](companion.md).

## Health endpoint

`GET /healthz` → `{"status": "ok", "version": "<current>", "commit": "<build sha>"}`

Unauthenticated liveness probe (Docker `HEALTHCHECK`, Kubernetes, Portainer, Uptime Kuma). It does not read config, open the database, or contact Kavita — a Kavita outage must not restart a healthy MetaKavita container.

`commit` tells you **what your container is actually running**, where `version` only tells you what the changelog announced: that heading is written when a cycle opens, so an image built between two releases already carries the next number. If your server has been up for a while, compare this commit with the release's. The same identifier appears, shortened, in the About window. Outside a container the field stays empty.

## Waiting for Kavita scans (Kavita 0.9.2+)

While Kavita scans a library, batch, auto-sync and webhook do not write: they wait for the scan to end, 10 minutes at most, then carry on. The log says when the wait starts and ends. A series you ask for by hand is not held back on purpose, but it queues behind a batch that is waiting. Turn it off in Config (`WAIT_FOR_KAVITA_SCAN`). On an older Kavita nothing waits.
