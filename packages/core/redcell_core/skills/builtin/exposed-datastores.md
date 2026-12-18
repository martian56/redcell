---
name: Exposed data stores and caches
description: Find databases, caches and key-value stores reachable without authentication.
kinds: [network, general]
keywords: [redis, database, data store, cache, mongodb, elasticsearch, memcached, unauthenticated, exposed database, no auth, 6379]
tools: [nmap_scan, run_command, record_finding, record_loot, record_host]
---

Use this when a scan shows a database, cache or key-value service listening on the network. Confirm whether it accepts commands without credentials, read only enough to prove it, and change nothing.

### When to use
Open ports for common stores: Redis 6379, MongoDB 27017, Elasticsearch 9200, Memcached 11211, MySQL 3306, Postgres 5432, or any service `nmap_scan` labels as a database.

### Approach
1. Confirm the service and version with `nmap_scan` (`service_detection: true`). Record the host with `record_host`.
2. Test unauthenticated access with the native client, read-only. For Redis, `redis-cli -h target ping` then `redis-cli -h target info` shows whether commands run without auth.
3. For an HTTP-fronted store such as Elasticsearch, a `curl` to the cluster or indices endpoint shows whether data is listable without a key.
4. Read a small sample only: list keys or indices and read one record to prove access. Do not dump entire datasets.
5. Note whether the service is bound to a public interface rather than localhost, which is the root cause.

### Evidence to capture
Save the client output proving unauthenticated access, the version, and a single sample record or key list that shows real data is reachable.

### When to stop
Stop once unauthenticated access is proven. Do not delete keys, flush data or modify records.

### What to record
Record the finding with `record_finding`, severity high to critical by data sensitivity, and cite CWE-306 (missing authentication for a critical function). Store any sample credentials or sensitive values with `record_loot`.
