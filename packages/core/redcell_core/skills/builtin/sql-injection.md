---
name: SQL injection testing
description: Test request parameters and forms for SQL injection, conservatively and in scope.
kinds: [network, general]
keywords: [sql injection, sqli, injection, database, union select, sql, login form, query parameter, blind injection]
tools: [run_command, browser_open, browser_type, nuclei_scan, record_finding, record_loot]
---

Use this when an endpoint takes input that may reach a database: search boxes, login forms, id parameters, filters. Confirm a real flaw before you report it, and never run destructive queries.

### When to use
Any parameter, header or form field whose value plausibly feeds a SQL query.

### Approach
1. Enumerate candidate inputs first. List every parameter and form field from recon or `browser_read`.
2. Probe manually before tooling. Send a single quote and observe: database errors, 500 responses or changed output signal injection. A pair like `id=1 AND 1=1` versus `id=1 AND 1=2` showing different results suggests boolean-based injection.
3. For login forms, try classic auth bypass inputs in the username field via `browser_type`, and watch for a logged-in state.
4. When manual signs are present, confirm with `sqlmap` using a captured request. Keep it read-only: let it enumerate the DBMS, current user and database names. Do not use write, file-write or OS-shell options unless the objective and scope explicitly allow it.
5. Prefer the least data needed to prove the bug. Dump one row or the schema, not whole tables.

### Evidence to capture
Save the exact request and parameter, the differing responses or error text, and the DBMS banner or a single proof value such as the database name.

### When to stop
Stop once injection is confirmed and the DBMS type is known. Do not exfiltrate customer data or modify records.

### What to record
Record the finding with `record_finding`, severity high to critical, and cite CWE-89. Put the vulnerable parameter and method in the location. If you recovered credentials or hashes, store them with `record_loot`.
