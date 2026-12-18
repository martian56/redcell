---
name: Metasploit session handoff
description: Use Metasploit to land a reverse shell that REDCELL keeps after msfconsole exits.
kinds: [network, general]
keywords: [metasploit, msfconsole, msfvenom, payload, reverse shell, listener, handoff, exploit, session, foothold]
tools: [msf_search, msf_run, msf_payload, shell_exec, record_loot, record_finding]
---

Use this when a Metasploit exploit should give you access and you want the shell to stay usable. A plain module run opens the session inside msfconsole and loses it the moment msfconsole exits, so always hand the callback to a REDCELL listener instead.

### When to use
After you have found an exploitable service and the orchestrator has opened a listener. The orchestrator uses start_listener (an executor cannot) and passes the listener port in the objective. If no port is given, say in your report that you need one, and stop.

### Approach
1. Find the exact module with `msf_search`, then confirm the target is in scope.
2. For an exploit that yields access, run `msf_run` with use_listener set and listener_port set to the open listener's port. The tool points a reverse shell payload at the listener callback and disables Metasploit's own handler, so the caught shell becomes a normal REDCELL shell. Pass a plain reverse shell payload when the default does not fit the target platform. Meterpreter is out of scope.
3. When a module cannot carry the payload, build a standalone artifact with `msf_payload` for the same listener (choose the format the target will run, for example elf, exe, php, war, py or ps1), then deliver it through the vulnerability so the target runs it.
4. Read the result: it reports whether a shell arrived and its shell id. If one arrived, continue on it with `shell_exec`. If none did, the exploit may not have fired or the callback is still in flight, so check and retry.

### Evidence to capture
Keep the module and options used, the payload, and the first `shell_exec` output that proves code execution on the target (for example the output of id and hostname).

### What to record
Record the remote code execution with `record_finding` (severity high or critical, with a realistic CVSS), and store any credentials, keys or tokens you recover through the shell with `record_loot`.
