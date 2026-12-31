---
name: Passive OSINT and subdomain enumeration
description: Map an organization's external footprint passively before active testing.
kinds: [osint, network, general]
keywords: [osint, subdomain, subdomains, passive, passively, footprint, dns, subdomain enumeration, enumerate subdomains, external, attack surface, recon domain]
public_targets_only: true
tools: [osint_subdomains, run_command, nmap_scan, record_host, record_finding]
---

Use this when the objective names a domain or organization and you need its external footprint. Keep it passive first so you do not touch assets before they are confirmed in scope.

### When to use
At the start of an external engagement or OSINT objective, given a root domain.

### Approach
1. Enumerate subdomains passively with `osint_subdomains` for the root domain. It records up to the first 100 discovered hosts on the attack surface automatically.
2. Review the results and separate in-scope hosts from third-party or shared infrastructure you are not authorized to test.
3. Resolve and sort the live hosts. A `curl -sI` against each web host shows which respond and how.
4. Only after confirming scope, do light active checks: `nmap_scan` the confirmed hosts for live services, and note anything that looks forgotten such as staging, dev or old hostnames.
5. Keep volume low and avoid aggressive scanning during the passive phase.

### Evidence to capture
Save the list of discovered subdomains, which resolved and responded, and which are in scope versus excluded.

### When to stop
Stop once the external footprint is mapped and scope is clear. Do not test authentication or submit payloads during this phase; hand the live, in-scope hosts to the next objective.

### What to record
Record live hosts with `record_host`. If you find an exposed staging environment, a forgotten service or a sensitive host that should not be public, record it with `record_finding` and cite CWE-200 for information exposure.
