---
name: Secrets and credentials in source code
description: Review a source tree for hard-coded secrets and leaked credentials.
kinds: [code, general]
keywords: [secrets, source code, code review, hardcoded, credentials, api key, private key, token, password, git history, leaked]
tools: [scan_secrets, run_command, record_finding, record_loot]
---

Use this on a code-review engagement where source is cloned or mounted at /src. The goal is to find credentials and secrets committed into the code. This is read-only analysis.

### When to use
Any code-review session, especially when the attack surface includes a repository, container image layers, or exported configuration.

### Approach
1. Run `scan_secrets` with `path: /src` first. It flags API keys, private keys, tokens and assigned passwords and records each hit, so start from its output.
2. Triage every hit: confirm it is a real secret, not a placeholder, example or test fixture. A value that is clearly a sample or an empty default is not a finding.
3. Widen the review by hand where the scanner is quiet: configuration files, environment and deployment manifests, CI definitions, and inline connection strings.
4. Check version control history when it is available, since a secret removed from the current tree may still live in an earlier commit.
5. For each confirmed secret, note where it is used and whether it reaches a live system, which drives severity.

### Evidence to capture
Save the file path and line, a redacted snippet showing the secret in context, and what the secret unlocks.

### When to stop
Stop once the tree is reviewed and confirmed secrets are recorded. Do not use recovered credentials against production unless the objective and scope authorize it.

### What to record
Record each confirmed secret with `record_finding` and cite CWE-798 (use of hard-coded credentials); for a private key cite CWE-321 where it fits. Store the secret value with `record_loot` so later objectives can reference it.
