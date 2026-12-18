---
name: SMB and Windows service enumeration
description: Enumerate SMB shares, sessions and Windows services for exposure.
kinds: [network, general]
keywords: [smb, windows, shares, share enumeration, netbios, rpc, null session, active directory, domain, ldap, 445]
tools: [nmap_scan, run_command, record_finding, record_loot, record_host]
---

Use this when a host exposes SMB (445), NetBIOS (139), RPC or LDAP. Enumerate read-only first and record what is reachable without credentials.

### When to use
Windows or Samba hosts on an internal network, or any host where `nmap_scan` shows 139, 445, 135 or 389 open.

### Approach
1. Scan the host with `nmap_scan` (`service_detection: true`, `scripts: true`) to confirm SMB, the dialect and the OS guess. Record the host with `record_host`.
2. List shares without credentials. `smbmap -H target` and `smbclient -L //target -N` show whether a null session is allowed and which shares are listable.
3. Enumerate users, groups and shares with `enum4linux target` when null or guest access is permitted.
4. If you have credentials, validate and enumerate with `netexec smb target -u user -p pass --shares`. Note any share that is readable or writable.
5. For LDAP on 389, try an anonymous bind with `ldapsearch` to read the directory naming context.
6. Browse readable shares for configs, scripts and credentials, staying read-only.

### Evidence to capture
Save the share list with access rights, the null-session result, any readable files of interest and the OS and domain details.

### When to stop
Stop once you have mapped reachable shares and sessions. Do not write to shares or change objects unless scope allows.

### What to record
Record anonymous or guest share access with `record_finding` citing CWE-306 (missing authentication) when a share is reachable without credentials, or CWE-284 for weak access control. Store recovered credentials or files with `record_loot`.
