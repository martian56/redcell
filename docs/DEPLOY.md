# Deploying REDCELL

REDCELL self-hosts with Docker Compose behind a Caddy reverse proxy. One command brings the whole stack up, with or without a domain.

The short version lives in the [README](../README.md#deploy-self-host); this guide covers every mode and the things that go wrong.

## Architecture

Caddy is the only service that publishes ports (80 and 443). It serves the web app and proxies `/api/*` to the API on the same origin, so there is no CORS to configure.

Postgres, Redis, SeaweedFS, the API, and the web app stay on the internal Docker network and are never exposed to the internet.

Stored files (reports, loot, uploads) are streamed through the API, so SeaweedFS never needs a public route.

## What gets deployed

- **postgres** - application database (named volume `redcell_pg`).
- **redis** - job queue and pub/sub for live updates.
- **seaweedfs** - S3-compatible object storage (named volume `redcell_seaweed`).
- **init-secrets** - generates the secret key, JWT secret, object storage keys, database and Redis passwords, and first admin password on first run.
- **postgres-password** - sets the database role's password to the one in the `redcell_secrets` volume, then exits. It runs on every `docker compose up`, before anything connects to the database.
- **migrate** - applies database migrations and seeds the provider catalog, then exits.
- **api** - the FastAPI backend.
- **worker** - the arq worker that runs engagements and generates reports.
- **web** - the built React console served by nginx.
- **caddy** - the reverse proxy and TLS terminator (named volumes `caddy_data`, `caddy_config`).

## Prerequisites

- A Linux server (amd64 or arm64) you can SSH into as root (or a sudo user), with enough disk and memory:

  | | Minimum | Recommended |
  | --- | --- | --- |
  | Free disk | 20 GB | 40 GB or more |
  | RAM | 2 GB | 4 GB or more |

- Docker Engine with the Compose plugin. `deploy.sh` installs both if they are missing.
- Ports 80 and 443 free on the host (nothing else bound to them).

### Disk space

The stack needs about 3.5 GB for its images. The Kali image is a 2.8 GB download and takes about 8 GB once unpacked. It is not part of the install: the first run downloads it, so a small disk can pass the install and fail on the first run. Mobile sessions download a second image of 2.1 GB, which is also larger once unpacked. The database, uploaded files and reports come on top.

`deploy.sh` checks the free space before it starts. It warns below 20 GB, or below 5 GB when the Kali image is already there, and asks whether to continue when it runs with questions. If a run cannot download an image because the disk is full, the run stops and says so. Remove old images with `docker image prune -a`, which deletes every image that no container uses, including the Kali image when no run is active.

### Small servers

2 GB of RAM is enough for the stack to start. Each run adds a Kali container with tools such as Chromium and Metasploit, so plan for 4 GB or more if you use REDCELL regularly.

Knowledge search uses a small embedding model that is part of the api and worker images and runs on the CPU, with no API key and no download. It adds about 80 to 110 MB to each of the two processes while it is loaded and is dropped after five minutes without use. When less than 200 MB of memory is free it is not loaded: the log has one warning, entries are matched by keywords instead, and everything else works as before. To take the work off the server, choose a provider model in **Settings > Providers & keys > Embedding model**. [Knowledge base](KNOWLEDGE.md#the-embedding-model) has the details and the environment variables.

## Quick start

```bash
curl -fsSL https://raw.githubusercontent.com/martian56/redcell/main/install.sh | bash
```

`install.sh` downloads the repository into `~/redcell` (set `REDCELL_DIR` to change that), installs git if needed and runs `deploy.sh`. `deploy.sh` installs Docker if needed, asks how REDCELL will be reached, writes `.env`, pulls the images, starts the stack, and prints the address and the generated admin password. You can also clone the repository and run `./deploy.sh` yourself.

You do not need to copy `.env.example` first. It is meant for development. `deploy.sh` stops if `REDCELL_ADMIN_PASSWORD` is `admin`, because that password only works in development.

To run it without questions, set the answers in the environment: `REDCELL_DEPLOY_MODE` (`ip`, `domain` or `proxy`), `REDCELL_DOMAIN` for the two domain modes, `REDCELL_ACCEPT_HTTP=1` to accept plain HTTP in `ip` mode, and `REDCELL_INSTALL_DOCKER=1` to install Docker without asking.

To install a certain release and stay on it, add `REDCELL_REF=vX.Y.Z`. See [Staying on a version](UPDATING.md#staying-on-a-version).

## Deployment modes

`deploy.sh` offers three ways to reach REDCELL. Each writes a matching set of values to `.env`; nothing else needs editing.

| Mode | SITE_ADDRESS | CADDYFILE | Cookie secure |
| --- | --- | --- | --- |
| 1. Direct, no domain | `:80` | `Caddyfile` | false |
| 2. Domain, direct | `your-domain` | `Caddyfile` | true |
| 3. Domain, behind a proxy | `your-domain` | `Caddyfile.proxy` | true |

### 1. This server directly, no domain

Serves plain HTTP on the server IP. Good for a quick trial or a trusted private network.

Credentials travel unencrypted, so `deploy.sh` asks you to confirm. Do not use this over the public internet for anything real.

You reach it at `http://SERVER_IP`.

### 2. A domain pointed straight at this server

Caddy obtains a Let's Encrypt certificate automatically and serves `https://your-domain`. This is the simplest way to get real HTTPS.

Point an `A` record (and `AAAA` if you use IPv6) for the domain at the server before you run it. Caddy needs the domain to resolve to this host to pass the ACME challenge.

Ports 80 and 443 must be reachable from the internet; Let's Encrypt validates over them.

### 3. A domain behind Cloudflare, Coolify, or another proxy

A proxy or CDN in front holds the public certificate and forwards traffic to this server. Caddy here serves both plain HTTP on :80 and its own self-signed HTTPS on :443, so it answers whichever way the proxy connects.

Use this when the domain does not resolve directly to the server, for example when it is proxied through Cloudflare or fronted by Coolify. In that case Caddy cannot complete a Let's Encrypt challenge itself, so it uses an internal certificate instead.

This mode mounts `docker/caddy/Caddyfile.proxy` by setting `CADDYFILE=Caddyfile.proxy` in `.env`.

Every request now reaches this server from the proxy, so the proxy has to say who the visitor is. Caddy reads the visitor's address from the proxy's `X-Forwarded-For` header, but only when the connection comes from an address listed in `TRUSTED_PROXIES`. The default, `private_ranges`, covers a proxy on the same host or private network, such as Coolify, Traefik or nginx. For a CDN that connects from public addresses, list its ranges in `.env`, space separated, and restart Caddy with `docker compose up -d caddy`. Cloudflare publishes its ranges at https://www.cloudflare.com/ips/:

```bash
TRUSTED_PROXIES=173.245.48.0/20 103.21.244.0/22 2400:cb00::/32
```

Without it the server still works, but every visitor appears to come from the CDN's address, so they all share one login limit: ten failed sign-ins in a minute from anyone lock the sign-in page for everyone, you included, until the minute passes. Do not list addresses you do not control or trust: anything on that list can claim to be any visitor. That includes the default: if people sign in from the same private network the proxy sits on, set `TRUSTED_PROXIES` to the proxy's own address instead, for example `TRUSTED_PROXIES=10.0.0.2`.

## Behind Cloudflare

When a domain's DNS record is proxied (the orange cloud), it resolves to Cloudflare, not your server. Choose mode 3.

Set the Cloudflare SSL/TLS mode to **Full**. Cloudflare then connects to the origin over HTTPS and accepts the self-signed certificate Caddy serves. Note that **Full** encrypts the origin hop but does not authenticate it (the self-signed certificate is not validated). If you need the origin authenticated, install a Cloudflare Origin Certificate and use **Full (strict)**.

**Flexible** also works: Cloudflare connects to the origin over plain HTTP on :80, which the proxy config serves too.

**Full (strict)** rejects the self-signed origin certificate. To use it, install a Cloudflare Origin Certificate on the server, or switch the record to DNS-only and use mode 2.

A Cloudflare **521** means the origin refused the connection on the port Cloudflare tried. Usually the deploy is still in IP mode (:80 only) while Cloudflare is set to Full and reaching for :443. Re-run `deploy.sh` and choose mode 3.

To skip Cloudflare's proxy entirely, set the DNS record to DNS-only (grey cloud) pointing at the server and use mode 2 for a direct Let's Encrypt certificate.

## Behind Coolify or another reverse proxy

If Coolify, Traefik, nginx, or a cloud load balancer terminates TLS and forwards to this host, use mode 3. Point the proxy's upstream at the server on port 80 (HTTP) or 443 (HTTPS, self-signed).

For a port 443 upstream, the proxy must trust Caddy's internal CA or skip upstream certificate verification, otherwise it will fail the TLS handshake and return 502. If you cannot configure that, use the port 80 upstream instead.

The app marks its login cookie `Secure` based on `REDCELL_COOKIE_SECURE`, not the request scheme, so cookies work even though the proxy reaches the origin over HTTP. Mode 3 sets this to `true` for you.

## DNS

For a direct domain (mode 2), create an `A` record for the domain pointing at the server's IPv4 address.

Add an `AAAA` record too if the server has a public IPv6 address; otherwise an IPv6-only client cannot reach it.

Let DNS propagate before the first request so the certificate can be issued. `getent hosts your-domain` on the server should return the server's own IP.

## Ports and firewall

Only Caddy publishes ports: 80 and 443 (plus 443/udp for HTTP/3). Open both in any cloud firewall or security group.

Everything else (5432, 6379, 8333) stays on the internal network and should not be opened.

## Catching reverse shells

REDCELL can catch a reverse shell from a compromised target in two ways.

**Over ngrok (no inbound ports).** Add an ngrok auth token in Settings. When a listener is armed, REDCELL opens an on-demand ngrok TCP tunnel and hands the target the tunnel address. Nothing needs to be opened on the server, so this works behind Cloudflare, NAT, or a firewall, and works on a free ngrok account. This is the recommended path.

**Direct to the server (open ports).** If the target can reach the server's public IP and you are willing to open ports, the listener can bind a port on the host directly:

1. Set `REDCELL_CALLBACK_HOST` in `.env` to the server's public IP or hostname, so the payload calls back to a reachable address (the default `host.docker.internal` only resolves inside Docker).
2. Publish the callback port range on the worker by adding the override file to `COMPOSE_FILE` in `.env`:

   ```bash
   COMPOSE_FILE=docker-compose.yml:docker-compose.catch.yml
   ```

   Then recreate the worker:

   ```bash
   docker compose up -d worker
   ```

   Compose reads `COMPOSE_FILE` on every command, so the ports stay published after an update or another run of `deploy.sh`. With `-f` they last only until the next plain `docker compose up -d`.

   The range defaults to `4444-4464` and is configurable with `REDCELL_CALLBACK_PORT_MIN` / `REDCELL_CALLBACK_PORT_MAX` (keep these in sync with the firewall and with the ports the agent binds).
3. Open that same range in the cloud firewall or security group.

The direct path is opt-in on purpose: the default stack publishes only 80 and 443, and Docker's published ports bypass host firewalls such as `ufw`, so the range is exposed only when you add the override file. To close it again, remove `docker-compose.catch.yml` from `COMPOSE_FILE` in `.env` and run `docker compose up -d worker`. If no other override is listed, you can remove the whole line. If you are behind Cloudflare, prefer the ngrok path; opening a callback range on the origin widens what is reachable past the proxy.

## Lab VPNs (HackTheBox, TryHackMe)

CTF platforms such as HackTheBox and TryHackMe put their machines on a private network that you reach over a VPN. REDCELL connects that VPN inside the session's own Kali container, so only that session's traffic uses it and the host network is left alone.

1. Download the connection file from the platform: on HackTheBox, the `.ovpn` file from the Connect to HTB menu; on TryHackMe, the `.ovpn` file from the Access page. WireGuard `.conf` files work the same way.
2. In REDCELL, open **VPN** under Infrastructure, choose **Add VPN**, and upload the file or paste its text. Add a username and password only if the file asks for them (it has an `auth-user-pass` line); HackTheBox and TryHackMe files use certificates and need none.
3. Open the profile and press **Test connection**. REDCELL starts a short lived Kali container, brings the tunnel up, and shows the tunnel address and the routes the platform pushed.
4. Start a new session and tell the planner the target. It picks the VPN profile for lab addresses, or set it yourself under **VPN** in the settings card or the Session settings panel. A session uses a VPN or an egress proxy, never both, so picking one turns the other off.

When a run starts, the tunnel comes up before any tool runs. If it cannot connect, the run stops and the chat says why, with the client's last log line. The session header shows the VPN state and the tunnel address, and has a **Reconnect** button.

How it behaves:

- **Routes.** Only what the VPN config routes goes through the tunnel. Lab files push the lab ranges, so the agent reaches the targets through the VPN and everything else as before. Model calls run in the worker, not in the container, so they never use the lab VPN.
- **Reverse shells.** Listeners for a VPN session run inside the container, and the callback address handed to payloads is the tunnel address, so shells from lab machines come straight back through the VPN without ngrok or open ports.
- **Drops.** REDCELL checks the tunnel every 15 seconds. If it drops, tool commands wait while it reconnects, and traffic for the VPN's ranges is blocked rather than sent out the normal route. If it cannot reconnect, the chat says so and commands stay blocked until you press Reconnect or stop the run.
- **After the run.** When the run ends with no shell or listener open on the tunnel, the container and the tunnel are closed, so a platform that allows one connection at a time is free again. When a caught shell or a listener is still open, the container and the tunnel stay up with the same checks, so you can keep working in the shell from Terminals, and the next run or Resume reuses them. They close when the last shell or listener closes, when you press **Disconnect** next to the VPN status, or when the session is archived or deleted. The operator terminal of a VPN session opens inside that container while the tunnel is up, so it reaches the lab too. When no tunnel is up, a new terminal says so and does not open. During a reconnect it can open, and traffic for the VPN's ranges stays blocked until the tunnel is back.
- **What is removed from the file.** Scripts never run: `up`, `down`, `route-up` and the other hook directives, and WireGuard `PreUp`, `PostUp`, `PreDown` and `PostDown`, are removed when the file is saved, and the profile page lists what was removed. Files that load plugins or engines, include other files, or point at certificates outside the file are refused; embed the certificates inline, the way platform downloads already do.
- **Secrets.** The config, private keys and password are encrypted at rest with the same key as provider keys and are never shown again. They are written only inside the session container, with 0600 permissions, and deleted as soon as the tunnel is up.
- **Remote servers.** A session on a remote execution server runs its VPN in the Kali container on that server. The server needs a tun device (`/dev/net/tun`); **Test** on the Servers page reports whether it has one, and the session settings warn when the chosen server does not.
- **Container access.** A VPN session's container gets the `NET_ADMIN` capability and `/dev/net/tun`, and its own network namespace instead of the host network, so the tunnel cannot change the host's routes. `NET_ADMIN` lets code in that container change its own interfaces and routes, which is what a VPN client needs; sessions without a VPN do not get it.
- **Mobile sessions** cannot use a VPN.
- The Kali image includes OpenVPN, WireGuard tools and wireguard-go from version 1.3.0. On an older image the run stops with a message asking you to update it.

## Dynamic mobile device host

A mobile session can run the app *live* (install it, drive it, instrument it with Frida) instead of only reviewing it statically. This needs an Android device, which REDCELL provides with [redroid](https://github.com/remote-android/redroid-doc) (Android in a container). redroid needs a **Linux host with the `binder` kernel module** - it cannot run on macOS or Windows.

**REDCELL knows where it is running.** Settings → Execution shows a "This deployment can" panel; the *Dynamic mobile (Android)* row says whether this host can run apps live. There are two ways to get a device:

**A. On the deployment host itself (no extra server).** If REDCELL is deployed on a Linux host with the `binder` module, a mobile session runs the app live right there - nothing to attach. Load binder on the host and confirm it:

```bash
sudo modprobe binder_linux devices=binder,hwbinder,vndbinder
ls /dev/binder    # should exist
```

To make it persist across reboots, add `binder_linux` to `/etc/modules-load.d/` and the `devices=` option to `/etc/modprobe.d/`. That is all - create a mobile session and it uses the local device automatically.

**B. On a separate Linux host (optional).** If REDCELL runs where redroid can't (Windows/macOS/Docker Desktop), or you want to offload the device to another box, stand up a Linux host (binder loaded as above, Docker installed, reachable over SSH), add it under **Servers**, and on a **mobile** session attach it as an **Additional host** with the role **Mobile device**.

Either way REDCELL starts a redroid Android container (published on `127.0.0.1:5555`), waits for it to boot, and connects `adb` from the mobile-tools container; you pre-install nothing else. If the host can't run a device and none is attached, the mobile review stays static-only (the session settings tell you which case you are in).

Notes:

- No KVM is required; redroid boots on a plain VPS as long as the binder module is present.
- The default image is `redroid/redroid:13.0.0_64only-latest` (x86_64) at 720×1280; both are configurable in Settings (`redroidImage`, `redroidScreen`). On an ARM host, use an ARM/`arm64` redroid tag; on x86 hosts wanting to run ARM-only apps, use a redroid image with `libndk`/`libhoudini` ARM translation.
- **iOS dynamic analysis is not supported** - it needs a jailbroken device or Corellium, which is out of scope. iOS sessions stay static (IPA review).

## Cookies and HTTPS

`REDCELL_COOKIE_SECURE=true` marks the session cookie `Secure`, so the browser only sends it over HTTPS. Modes 2 and 3 set it to `true`; mode 1 (plain HTTP) uses `false`.

Browsers treat `http://localhost` as a secure context, so a local `docker compose up` still logs in even with a secure cookie. A plain-HTTP deploy on a public IP does not, which is why mode 1 uses `false`.

## First login

If you set `REDCELL_ADMIN_USERNAME` or `REDCELL_ADMIN_PASSWORD` in `.env` before the first deploy, sign in with those. They are used when the account is first created, so changing the password there later does not change the login.

Otherwise the first run generates an admin password. Read it with:

```bash
docker compose exec api cat /run/redcell/admin_password
```

This reads it from the `redcell_secrets` volume, so it keeps working after an update. The log of `init-secrets` shows the password only until that container is created again.

Sign in as `admin` with that password, then change it in Settings. The password persists in the `redcell_secrets` volume across redeploys.

## Database password

`init-secrets` generates the database password on the first start and keeps it in the `redcell_secrets` volume. Postgres, the API, the worker and `migrate` read it from there. A database created by an older version, with the old default password, gets the generated one on the next `docker compose up -d`; the data is not touched.

To choose the password yourself, set `POSTGRES_PASSWORD` in `.env` and run `docker compose up -d`. Use letters, digits, `-` and `_`, because the value becomes part of a URL. It can be changed later the same way. An install that already sets its own `POSTGRES_PASSWORD` keeps it. The value `redcell` counts as not set, and a generated password is used instead.

If you remove `POSTGRES_PASSWORD` from `.env` later, the last value stays in use. To read the current password:

```bash
docker compose exec api cat /run/redcell/postgres_password
```

## Redis password

`init-secrets` generates a Redis password too. Redis reads it from the `redcell_secrets` volume when it starts, and so do the API and the worker. An existing install gets one on the next `docker compose up -d`, with nothing to migrate. To run a Redis command by hand:

```bash
docker compose exec redis sh -c 'REDISCLI_AUTH="$(cat /run/redcell/redis_password)" redis-cli info clients'
```

## Updating

```bash
cd redcell
git pull
docker compose pull
docker compose up -d
```

Because the deploy mode lives entirely in `.env`, a `git pull` never conflicts with local changes. Your mode is preserved across updates.

You can also update from the console: see [UPDATING.md](UPDATING.md) for the in-app Update button.

## Changing how it is reached

Re-run `./deploy.sh` and pick a different option, or edit `SITE_ADDRESS`, `CADDYFILE`, `REDCELL_COOKIE_SECURE`, and `REDCELL_CORS_ORIGINS` in `.env` and run `docker compose up -d`.

## Settings in .env

`docker-compose.yml` passes only the settings it lists to the API and the worker. Put the ones you want to change in `.env` and run `docker compose up -d`. Leave the others out to keep the defaults.

| Setting | Default | What it does |
| --- | --- | --- |
| `REDCELL_WORKER_MAX_JOBS` | `10` | Jobs the worker runs at the same time: runs, reports and open terminals |
| `REDCELL_SKILLS_DIR` | not set | Folder on the server with your own playbooks. See [Skills](SKILLS.md#adding-your-own) |
| `REDCELL_JWT_TTL_HOURS` | `168` | Hours until a login expires |
| `REDCELL_RATE_LIMIT_ENABLED` | `true` | Limits repeated requests, such as login attempts. Keep it on |
| `REDCELL_LLM_NUM_RETRIES` | `2` | Retries after a failed model call |
| `REDCELL_LLM_TIMEOUT_SECONDS` | `120` | Time limit for one model call |
| `REDCELL_PLANNING_FOOTPRINT_CALLS` | `20` | Most footprint commands in one planning chat |
| `REDCELL_PLANNING_COST_CAP_USD` | `0.5` | Model spend at which a planning chat stops running commands |
| `REDCELL_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR` |
| `REDCELL_LOG_FORMAT` | `text` | `text`, or `json` for one JSON object per line |

`.env.example` describes these and the rest. The database, Redis and storage addresses are fixed in `docker-compose.yml`.

## Backups

State lives in named volumes: `redcell_pg` (database), `redcell_seaweed` (files), and `redcell_secrets` (keys, database and Redis passwords, and first admin password). Back these up. If `redcell_secrets` is lost, new database and Redis passwords are generated and applied on the next start, but credentials stored encrypted in the database can't be read without the old secret key.

Database dump:

```bash
docker compose exec -T postgres pg_dump -U redcell redcell > redcell.sql
```

## Verifying the deployment

Check every container is up and the infra ones are healthy:

```bash
docker compose ps
```

The web app should return 200 and the API should return 401 (auth required) on the same origin. Use your deployment's base URL: `https://your-domain` for modes 2 and 3, or `http://SERVER_IP` for mode 1.

```bash
BASE_URL=https://your-domain   # mode 1: http://SERVER_IP
curl -sI "$BASE_URL/"
curl -so /dev/null -w '%{http_code}\n' "$BASE_URL/api/v1/sessions"
```

## Troubleshooting

**Port 80 or 443 already in use.** Another service is bound to it. Stop it, or free the port before deploying. Caddy needs both.

**Certificate never issues (mode 2).** The domain must resolve to this server and ports 80/443 must be reachable from the internet. If the domain is proxied by a CDN, use mode 3 instead.

**Cloudflare 521.** The origin is not listening on the port Cloudflare uses. Use mode 3 so Caddy serves :443, and set Cloudflare SSL to Full.

**Cloudflare 526.** Full (strict) rejected the self-signed origin certificate. Switch Cloudflare to Full, install a Cloudflare Origin Certificate, or use DNS-only plus mode 2.

**Login does not stick.** Over plain HTTP on an IP the secure cookie is dropped. Use a domain, or accept mode 1 which sets the cookie insecure.

**CORS errors.** All traffic should go through Caddy on one origin. Reach REDCELL at its `SITE_ADDRESS`, not the API port directly.

**The API, worker or migrate stops with "requires real values (not the dev defaults) for: REDCELL_DATABASE_URL" or "REDCELL_REDIS_URL".** The new images run with an older `docker-compose.yml`, or `redcell_secrets` can't be read. Run `git pull` and `docker compose up -d` in the checkout.

**`postgres-password` failed.** Read `docker compose logs postgres-password`. It connects over Postgres's local socket, which the Postgres image trusts by default. If you changed `pg_hba.conf`, allow `local` connections for the database user again.

**Something is failing.** Read the logs of a service, for example `docker compose logs api` or `docker compose logs caddy`.

## Security notes

Secrets are generated per deployment and stored in the `redcell_secrets` volume, including the database and Redis passwords. There are no usable default credentials outside dev: the API and the worker refuse to start with one.

In proxy mode the origin serves plain HTTP on :80, so a client reaching the server IP directly would bypass the proxy's TLS. Restrict the origin to the proxy: firewall ports 80 and 443 to the proxy's source ranges (for Cloudflare, its published IP ranges, ideally with Authenticated Origin Pulls), or bind the server to a private network the proxy reaches.

REDCELL runs offensive tooling. Only point it at systems you are authorized to test. See [HARDENING.md](HARDENING.md).

## Removing it

`docker compose down` stops the stack and keeps your data. Add `-v` to delete the volumes and wipe everything.

## FAQ

**Can I run it locally to try it?** Yes: `docker compose up` serves it at `http://localhost`. Secure cookies work because browsers trust localhost.

**Can I use a subdomain?** Yes, `redcell.example.com` works exactly like a bare domain in modes 2 and 3.

**Sim vs live?** Set `REDCELL_RUN_MODE=sim` in `.env` to replay canned output and run no real tools; `live` (default) runs tools in the Kali container.

**Where do the images come from?** Multi-arch images (`linux/amd64` and `linux/arm64`) are published to GHCR from tagged releases; `docker compose pull` fetches the image for your host architecture.

**How do I move to a new domain?** Re-run `./deploy.sh`, choose the mode, and enter the new domain. The stack restarts with the new certificate.

## More

- [Architecture](ARCHITECTURE.md) - how the components fit together.
- [Hardening](HARDENING.md) - secrets, scope, and data retention.
