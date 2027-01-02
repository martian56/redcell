# Updating REDCELL

Two ways to update a self-hosted REDCELL: the in-app updater on the Updates page, or pulling and restarting from the shell.

## In-app update

The sidebar header shows the running version, and an admin sees an Update badge when a newer release exists. Clicking the badge opens the Updates page.

The Updates page shows the running version and, when available, the latest release to update to.

## Updates page

`/updates` (sidebar, Infrastructure group; the Update badge opens it) shows:

- The installed and latest versions, when GitHub was last checked, and a Check now button.
- Release notes for every release newer than the installed one, with earlier releases collapsed and paged.
- Pre-update checks: runs in progress, free disk space, and whether the target release adds database migrations (from GitHub's compare API; it says so when this can't be known).
- The update itself with live steps: refresh the install files, download the new images, apply database changes, restart. The updater writes its steps to `updates/<id>/steps` in the `redcell_data` volume, so the page picks the result up again after the API restarts. If the API cannot find a named data volume, the steps are written inside the updater container instead and the page shows no progress. In that case, check the update on the server itself.
- Update history, stored in the `system_updates` table: when, from and to which version, who started it, the result and the error.
- The Kali and mobile images in use next to the versions this release expects (`docker/kali/VERSION` and `docker/mobile/VERSION`, shipped in the api image). Only the images on this server are checked, not the ones on an attached device host.

When the install can't update itself (no `REDCELL_COMPOSE_DIR`, no Docker, or a dev build), the page shows the shell commands below instead of the button.

A notification is sent once per new release, under the New releases setting in Settings, Notifications.

## How the version is known

The running version is baked into the api and worker images at build time as `REDCELL_VERSION`, set from the release tag.

The latest version comes from the GitHub Releases API for the repository, cached briefly to avoid rate limits.

An update is offered when the latest release compares greater than the running version. A `dev` build never shows an update.

## What the button does

It calls an admin-only endpoint that launches a one-shot updater container on the host.

The updater runs these steps in the checkout:

1. `git pull --ff-only`, so changes to `docker-compose.yml` and the other install files arrive with the release.
2. `docker compose pull` for every service in the compose file.
3. The one-shot `migrate` service, which applies the database migrations of the new version.
4. `docker compose up -d`, which recreates every service whose image or definition changed. The others keep running.

The file refresh never stops an update. It is skipped when the directory is not a git checkout, when local changes are in the way of the new files, when the checkout is not on a branch, or when the remote can't be reached. The page then shows the step as Skipped and the update uses the files already on the server. The reason is in `updates/<id>/files.log` in the `redcell_data` volume.

The script that runs an update belongs to the version being replaced. On 0.22.1 or older, the next update still uses the old script, and the steps above apply from the update after it. To get compose changes from the next release, run this once by hand in the checkout after updating:

```bash
git pull && docker compose up -d
```

## Updating to a release that generates the database and Redis passwords

Releases after 0.22.2 generate the database and Redis passwords. The first start with the new `docker-compose.yml` gives an existing database its new password and starts Redis with one, so there is nothing to set by hand and no data to migrate. A message sent to a run that is paused or busy during this update may have to be sent again.

- **From 0.22.2 with the button:** the update refreshes the install files and does the rest. Between "Apply database changes" and "Restart REDCELL" the old containers can't reach the database, so expect errors in the console for that time. If "Apply database changes" fails, run `docker compose up -d` in the checkout after fixing the cause.
- **From 0.22.1 or older with the button:** the old updater does not refresh `docker-compose.yml`, so "Apply database changes" fails with a message that names `REDCELL_DATABASE_URL` and `REDCELL_REDIS_URL`, and the running version stays up. Run `git pull && docker compose up -d` in the checkout to finish the update. The same applies when "Refresh the install files" is skipped: fix the cause first, then run the command.
- **From the shell, or with `install.sh`:** the usual commands are enough. Do not skip `git pull`: with the old compose file the new images refuse to start.

If `.env` sets its own `POSTGRES_PASSWORD`, it stays in use. See [Database password](DEPLOY.md#database-password).

## Why a one-shot container

The api container cannot cleanly recreate itself: `up -d` would kill the process mid-update. A separate one-shot container is not part of the recreate, so it survives and finishes the job.

## Downtime

There is a short gap while the containers restart. It is longer when a release also changes the database, storage or proxy service. The UI reconnects on its own; the Updates page then shows the new version.

## Requirements for the button

- `REDCELL_COMPOSE_DIR` must be the absolute path of the checkout on the host, so the updater can find the compose file. `deploy.sh` sets it; leave it blank to disable the button.

- The api container needs the docker socket (it already mounts it to run tools).

- The updater image (`REDCELL_UPDATER_IMAGE`, default `docker:cli`) needs the docker compose plugin. It also needs `git` to refresh the install files; without it that step is skipped.

- Compose tracks `:latest` unless `.env` sets `REDCELL_VERSION`, so a pull fetches the new build. With a version set, the button can't move to a newer release. See [Staying on a version](#staying-on-a-version).

## Security

The docker socket is root-equivalent on the host. The update endpoint is a real privilege boundary.

Only an admin can trigger an update, and only when `REDCELL_COMPOSE_DIR` is set. If you do not want in-app updates, leave it unset.

Updates pull `:latest` from the project's registry. Trust that registry, or [stay on a version](#staying-on-a-version) you have reviewed.

## Updating from the shell

```bash
cd redcell
git pull
docker compose pull
docker compose up -d
```

## Override files

If you start the stack with an extra compose file, such as `docker-compose.catch.yml` for [direct reverse shells](DEPLOY.md#catching-reverse-shells), name the files in `.env`:

```bash
COMPOSE_FILE=docker-compose.yml:docker-compose.catch.yml
```

The commands above, `deploy.sh` and the button then all use them. A file passed only with `-f` is dropped by a plain `docker compose up -d`: the worker is recreated without the callback ports, so listeners start but no shell arrives.

Without `COMPOSE_FILE` in `.env`, the button uses the files the worker was last started with, as long as they are in the checkout.

## Rolling back

Check the database first, then change the images.

### Database migrations

An older image does not know a database revision added after it. If any release after the one you are going back to added a migration, `migrate` fails and the API waits for it. Before you switch images, do one of these:

- Restore the database dump and `redcell_secrets` backup you took before the update. Run `docker compose stop api worker` first, so nothing writes during the restore, and leave them stopped until the older images are in place. See [Backups](DEPLOY.md#backups). After restoring `redcell_secrets`, run `docker compose up -d --force-recreate redis seaweedfs`. Both read their passwords only when they start, and the app can't start while they still use the old ones.
- Downgrade the schema while the newer images are still in place. Data held only in the newer columns and tables is lost, so take a dump first.

If you are going back to 0.22.2 or older, save the database password before you restore or downgrade anything. See [0.23.0 and older](#0230-and-older).

To downgrade, ask the older image for its revision, stop the app, and downgrade to that revision. Replace `0.24.0` with the version you are going back to:

```bash
docker run --rm -w /app/packages/core ghcr.io/martian56/redcell-api:0.24.0 alembic heads
docker compose stop api worker
docker compose run --rm migrate rc db downgrade <revision>
```

### Staying on a version

Run the installer with the release tag:

```bash
curl -fsSL https://raw.githubusercontent.com/martian56/redcell/main/install.sh | REDCELL_REF=v0.24.0 bash
```

It checks out that tag, so `docker-compose.yml` matches the images, and writes `REDCELL_VERSION=0.24.0` to `.env`, which sets the api, worker and web images. It then runs `deploy.sh`, which asks how REDCELL is reached, as on the first install. Running the installer again without `REDCELL_REF` stays on that version.

To follow new releases again, run it with `REDCELL_REF=main`. That goes back to `main` and clears the version.

This works for releases after 0.23.0. A full commit hash works too, but only the install files stay at that commit: the images are the newest ones.

To do the same by hand, check out the tag:

```bash
git fetch origin tag v0.24.0
git checkout v0.24.0
```

Open `.env` and add this line, or change it if it is there. The version has no `v`:

```
REDCELL_VERSION=0.24.0
```

Then restart:

```bash
docker compose pull
docker compose up -d
```

Do not set `REDCELL_VERSION` while the checkout stays on `main`. `git pull` and the update button would still move `docker-compose.yml` and the other install files forward while the images stay old, and the old images may not start with the newer files.

While a version is set, the update button downloads that same version again, restarts what changed, and reports that the update failed because REDCELL is still on it. On a tag, "Refresh the install files" shows Skipped, and the install files stay as they are.

### 0.23.0 and older

The compose files of these releases always use `:latest`. To run one of them with its own compose file, check out its tag and write the version into that file. Replace `0.23.0` with the version you are going back to in all three places:

```bash
git fetch origin tag v0.23.0
git checkout v0.23.0
sed -i -E 's/(redcell-(api|worker|web)):latest/\1:0.23.0/' docker-compose.yml
docker compose pull
docker compose up -d
```

Run `git checkout docker-compose.yml` before you move the checkout again.

Versions up to 0.22.2 can't use a Redis password, so they need their own compose file. They also read the database password only from `.env`. Before going back to one of them, save the generated password there. Run this before the steps above. It reads the password from the `postgres` container, so it also works when `api` is stopped, and it leaves `.env` alone if there is no password to read:

```bash
password=$(docker compose exec -T postgres cat /run/redcell/postgres_password)
if [ -n "$password" ]; then echo "POSTGRES_PASSWORD=$password" >> .env; else echo "No password was read"; fi
```

Going back past 0.12.16 also changes where files are kept. That release moved uploads, evidence and reports from MinIO to SeaweedFS, so an older release reads the `redcell_minio` volume and cannot see anything stored in `redcell_seaweed` since then. The database rows for those files stay, but the files will be missing. Back up the `redcell_seaweed` volume before such a rollback, and stay on 0.12.16 or newer if those files have to remain available. There is no supported way to copy them back into MinIO.

## Verifying an update

After the restart, the Updates page shows the new version and reads Up to date.

The version endpoint returns the running and latest versions. It needs a signed-in session, so sign in first and pass the session cookie with the request:

```bash
(
  cookies=$(mktemp)
  trap 'rm -f "$cookies"' EXIT
  IFS= read -rp "Username: " username
  IFS= read -rsp "Password: " password; echo
  printf '{"username":"%s","password":"%s"}' "$username" "$password" |
    curl -fsS -o /dev/null -c "$cookies" -H 'Content-Type: application/json' -d @- https://your-domain/api/v1/auth/login &&
    curl -fsS -b "$cookies" https://your-domain/api/v1/system/version
)
```

The password is read from the prompt, so it does not end up in the shell history. The session cookie is deleted when the commands finish or you press Ctrl+C. If your username or password contains a `"` or a `\`, type a `\` before that character. If the sign-in fails, `curl` prints the error and the version is not requested: 401 means the username or password is wrong.

`docker compose ps` should show the app containers recently recreated.

## Troubleshooting

**No Update badge.** Either you are already up to date or the build is `dev`. The badge only depends on a newer release existing. `REDCELL_COMPOSE_DIR` does not affect the badge; it decides whether the in-app updater can run once you open the Updates page.

**"Updating from the app is not set up on this server."** `REDCELL_COMPOSE_DIR` is not set. `deploy.sh` sets it; add it to `.env` and `docker compose up -d`.

**Updater cannot run compose.** The updater image lacks the compose plugin. Set `REDCELL_UPDATER_IMAGE` to an image that includes it.

**Update did not apply.** If `.env` sets `REDCELL_VERSION`, the button stays on that version. See [Staying on a version](#staying-on-a-version) to follow new releases again. Otherwise confirm that the new images were published. Check `docker compose logs` for the pull.

**Refresh the install files shows Skipped.** Run `git status` and `git pull` in the checkout to see why, fix it, then run `docker compose up -d`.

**The download fails on an image you built yourself.** The updater pulls every service. Set `pull_policy: never` on that service in your override file.

**Version still old after update.** The images may not carry a baked `REDCELL_VERSION` yet. Only releases built after this feature include it.

**Reverse shells stop arriving after an update.** The worker was recreated without `docker-compose.catch.yml`. Set `COMPOSE_FILE` as described in [Override files](#override-files) and run `docker compose up -d worker`.

**Permission denied on the socket.** The api container must have access to `/var/run/docker.sock`. The compose file mounts it by default.

**Stuck updating.** The pull may be slow on a large image. Give it time, then check `docker compose ps` and logs.

## API

- `GET /api/v1/system/version` returns `{ current, latest, updateAvailable }`.

- `POST /api/v1/system/update` (admin) starts the update and returns `{ started, detail, id }`.

- `GET /api/v1/system/releases` and `POST /api/v1/system/releases/check` return the cached release list; the POST skips the cache.

- `GET /api/v1/system/update/checks`, `/system/update/status`, `/system/update/history`, `/system/kali` and `/system/mobile` back the Updates page.

Both require a valid session; update additionally requires the admin role.

## Configuration

- `REDCELL_COMPOSE_DIR` - host path of the checkout; enables the button.

- `REDCELL_UPDATER_IMAGE` - image for the one-shot updater (default `docker:cli`).

- `REDCELL_VERSION` - in `.env`, the image version compose runs (default `latest`). The images also have it baked in as the running version.

## End to end

1. The Updates page polls the version endpoint and compares against the latest release.
2. An admin clicks Update.
3. The api launches a detached updater container with the socket and the checkout mounted.
4. The updater refreshes the checkout, pulls new images, applies migrations and runs `up -d`.
5. The app restarts; the Updates page shows the new version.

## What updates

The api, worker, and web images update to the new release. Postgres, Redis, SeaweedFS and Caddy stay on the image tags in `docker-compose.yml`. They are recreated only when their definition changes or a newer build of the same tag is published.

Your data in the named volumes is preserved across the update.

## FAQ

**Is the update safe to run during work?** It restarts the stack, so avoid it mid-engagement. Data is preserved, but active connections drop briefly.

**Should I back up first?** Backing up the database and volumes before an update is good practice. See DEPLOY.md.

**Does it need internet?** Yes, to check the latest release and to pull new images.

**How do I disable it?** Leave `REDCELL_COMPOSE_DIR` unset. The endpoint then refuses and the Updates page shows the shell commands instead.

**Why not Watchtower?** Watchtower recreates containers but does not re-run the compose one-shots, so migrations would be skipped. Running compose keeps migrations in the loop.

**Can it auto-update on a schedule?** Not yet; updates are on demand from the Updates page.

## Best practices

- Update in a quiet window, not during a live run.

- Take a database dump first for anything important.

- Verify the new version on the Updates page after the restart.

- Pin a version if you need change control rather than always tracking latest.

## Notes

Running the update when already current is harmless: the pull finds nothing new and `up -d` is a no-op.

This feature ships in a release; a deployment must be updated once (by shell) to pick it up before the button exists.

## References

- `apps/api/app/routers/system.py` - the version and update endpoints.
- `apps/web/src/app/pages/UpdatesPage.tsx` - the Updates page.
- `apps/web/src/app/DashboardShell.tsx` - the sidebar version and Update badge.
- Issue #66 - the request this implements.

## See also

- [DEPLOY.md](DEPLOY.md) - deploying and the update commands in context.
- [COST.md](COST.md) - unrelated, but another operator reference.

## Tip

To watch an update happen, keep the Updates page open: it shows live steps and flips to the new version once the stack comes back.

## Summary

Baked version in, latest release out, an admin button that runs compose in a side container. Data is kept; migrations run; the app restarts.

## Reconnecting

If the page shows a connection error during the restart, wait a few seconds; it reconnects automatically once the api is back.

## Single operator

REDCELL has one operator account, which is the admin, so the admin gate means the signed-in operator.

## Watching the updater

The updater runs as its own container; `docker ps` shows it briefly, and its logs show the pull and recreate.

## Latest is cached

The latest-release lookup is cached for a few minutes, so a brand-new release can take a moment to appear on the Updates page.

## Manual trigger

You can trigger the same update from the shell with the compose commands above; the button is a convenience, not the only path.

## Where the version comes from

The Updates page's current version is whatever `REDCELL_VERSION` the running image was built with; a locally built image without the build-arg reports `dev`.


## Update progress

The Updates page shows live steps while an update runs: refreshing the install files, downloading the new images, applying database changes, and restarting. The updater writes its steps to `updates/<id>/steps` in the `redcell_data` volume, so the page picks the progress up again after the api restarts.

The update runs server-side, so closing or navigating away does not stop it. Reopen `/updates` to see its status, and use the update history for later reference.

If the page shows a connection error during the restart, wait a few seconds; it reconnects automatically once the api is back.

## For contributors

The Updates page is `apps/web/src/app/pages/UpdatesPage.tsx`; the sidebar version and Update badge live in `apps/web/src/app/DashboardShell.tsx`.

## See also

- [DEPLOY.md](DEPLOY.md) - deploying and the update commands in context.
- [APP-SHELL.md](APP-SHELL.md) - the sidebar version indicator.
- [COST.md](COST.md) - unrelated, but another operator reference.
