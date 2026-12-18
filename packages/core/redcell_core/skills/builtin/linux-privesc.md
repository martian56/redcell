---
name: Linux privilege escalation
description: Enumerate a Linux foothold for local privilege escalation paths.
kinds: [network, general]
keywords: [privilege escalation, privesc, linux, foothold, root, sudo, suid, post-exploitation, escalate, kernel]
tools: [shell_exec, record_finding, record_loot]
---

Use this after you have a shell on a Linux host and need to raise privileges. Enumerate thoroughly and read-only before attempting any change, and stay on the in-scope host.

### When to use
Once a reverse shell or session on a Linux target is caught. Run commands through `shell_exec` with the shell id.

### Approach
1. Establish context: run `id`, `uname -a`, `hostname` and `sudo -l`. A sudo rule that needs no password or allows a known abusable binary is often the fastest path.
2. Look for SUID and SGID binaries with a find for the SUID bit, and compare against known abusable binaries before acting.
3. Check for writable files that run as root: cron jobs, systemd units, and scripts in writable directories.
4. Review credentials on disk: config files, history files, environment files and readable key material. Collect anything useful.
5. Check group membership (for example docker or lxd) that grants an escalation path.
6. Note the kernel version for known local exploits, but prefer a misconfiguration path over a kernel exploit, which can crash the host.

### Evidence to capture
Save the output proving the path (the sudo rule, the writable unit, the SUID binary) and the command that demonstrates raised privileges.

### When to stop
Stop once you can act as root or have proven a reliable escalation path. Do not install persistence or run disruptive kernel exploits unless scope allows.

### What to record
Record the escalation with `record_finding`, severity high, and cite CWE-250 (execution with unnecessary privileges), CWE-269 (improper privilege management) or CWE-732 (incorrect permission assignment) as fits. Store recovered keys or credentials with `record_loot`.
