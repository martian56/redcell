---
name: Web application reconnaissance
description: Map a web target's surface and discover hidden content before testing it.
kinds: [network, general]
keywords: [recon, reconnaissance, content discovery, enumerate, map the site, directory, hidden endpoints, fingerprint, web app, attack surface]
tools: [nmap_scan, web_discover, nuclei_scan, browser_open, browser_read, browser_network, record_host, record_finding]
---

Use this when you are handed a web host or URL and need to understand what it exposes before testing any single bug. Stay in scope and prefer read-only requests.

### When to use
At the start of a web engagement, or when a new host or vhost appears on the attack surface.

### Approach
1. Confirm which ports and services are live with `nmap_scan` (set `service_detection: true`). Record each host with `record_host`.
2. Fingerprint the stack. A quick `curl -sI https://target` shows server, framework and redirect headers. `whatweb https://target` adds technology detection.
3. Enumerate content with `web_discover` in dir mode against each live web root. Note status codes: 200, 401, 403 and 301 all matter.
4. For virtual hosts, run `web_discover` in vhost mode when the host serves multiple names.
5. Open interesting pages in a real browser with `browser_open` then `browser_read` to see JS-rendered content, forms and links that raw HTTP misses. `browser_open` also returns the status, redirect chain and security headers. Then run `browser_network` with only_xhr set to list the API endpoints the app calls, which raw crawling rarely finds.
6. Run `nuclei_scan` with `severity: critical,high,medium` for quick known-exposure and misconfiguration checks.

### Evidence to capture
Save the service list, the discovered paths with status codes, detected technologies and any exposed admin, backup, config or API endpoints.

### When to stop
Stop once you have a map of live services, the tech stack and a prioritized list of endpoints worth testing. Do not brute force credentials or submit payloads during recon.

### What to record
Record notable exposures (directory listing, exposed `.git`, backup files, admin panels reachable without auth) with `record_finding`, severity by impact, and cite CWE-200 for information exposure. Hand the endpoint list to the next objective.
