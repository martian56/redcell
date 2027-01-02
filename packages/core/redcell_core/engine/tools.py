"""Tool schemas exposed to the models (OpenAI function-calling shape; LiteLLM
passes them through to every provider)."""

from __future__ import annotations

ORCHESTRATOR_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "delegate",
            "description": "Assign an objective to a specialised executor agent (recon, web-exploit, auth-tester, idor-hunter, etc.). Returns immediately: the executor runs in the background and its report arrives as a later '[Executor ... finished]' message. You may delegate several at once (up to the concurrency limit) and keep planning meanwhile.",
            "parameters": {
                "type": "object",
                "properties": {
                    "agent": {"type": "string", "description": "Executor name, e.g. 'web-exploit'."},
                    "objective": {"type": "string", "description": "What the executor should achieve."},
                    "task_id": {"type": "string", "description": "Id of the plan task this objective works on, when there is one."},
                    "max_steps": {"type": "integer", "description": "Tool-call budget for this executor (4 to 30, default 10). Give long tasks like full enumeration or an exploitation chain more room, and quick checks less."},
                    "skills": {"type": "array", "items": {"type": "string"}, "description": "Optional names of technique playbooks (from list_skills) to load into this executor's context. Unknown names are ignored. Matching playbooks are also attached automatically from the objective."},
                },
                "required": ["agent", "objective"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_skills",
            "description": "List the technique playbooks available for this engagement (name, description, kinds), filtered to the session kind. Use it to choose playbook names to pass in delegate's 'skills' argument.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "set_phase",
            "description": "Update the engagement phase shown on the operator's console. Phases only move forward (Reconnaissance -> Exploitation -> Post-Exploitation -> Reporting); call it as the engagement progresses, e.g. mark Exploitation once you start attacking a confirmed weakness.",
            "parameters": {
                "type": "object",
                "properties": {
                    "phase": {"type": "string",
                              "enum": ["Reconnaissance", "Exploitation", "Post-Exploitation", "Reporting"]},
                },
                "required": ["phase"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "await_executors",
            "description": "Block until every running executor has finished and return their reports. Use when you have nothing to do until results come back.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "record_finding",
            "description": ("Record a confirmed or candidate vulnerability. One finding per weakness on an asset: "
                            "an impact or a second symptom of the same flaw belongs in that finding, and summary "
                            "findings that repeat others are refused. A new finding that matches one already on "
                            "record (same asset or endpoint and the same weakness) is merged into it and the "
                            "result gives its id. To add evidence to or correct an existing finding, pass its id."),
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "Id of a finding already recorded (e.g. RC-1a2b3c4d) to update instead of recording a new one."},
                    "title": {"type": "string"},
                    "severity": {"type": "string", "enum": ["critical", "high", "medium", "low", "info"], "description": "When a cvss score or vector is given, the stored severity follows the CVSS v3 bands (0.1-3.9 low, 4.0-6.9 medium, 7.0-8.9 high, 9.0-10 critical) and the result says if it was adjusted."},
                    "cvss": {"type": "number", "description": "CVSS 3.1 base score 0-10 (e.g. 9.8 for an unauthenticated RCE/SQLi, 6.1 reflected XSS). Set it so the operator sees a real score."},
                    "cvss_vector": {"type": "string", "description": "CVSS 3.1 vector behind the score (e.g. CVSS:3.1/AV:N/AC:L/PR:N/UI:N/S:U/C:H/I:H/A:H). When given, its base score replaces cvss."},
                    "location": {"type": "string"},
                    "cwe": {"type": "string"},
                    "references": {"type": "array", "items": {"type": "string"}, "description": "Up to 10 URLs backing the finding (advisory, CVE entry, vendor docs)."},
                    "status": {"type": "string", "enum": ["candidate", "verified"]},
                    "remediation": {"type": "string"},
                    "evidence": {"type": "string", "description": "Short proof: the request and the response or output that shows the issue."},
                },
                "required": ["title", "severity", "location"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "record_loot",
            "description": "Record collected loot: a credential, hash, token/key, or a file the agents obtained. Populates the Loot & Creds panel.",
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {"type": "string", "enum": ["credential", "hash", "token", "key", "file", "other"]},
                    "label": {"type": "string", "description": "What it is, e.g. 'admin@juice-sh.op' or 'JWT (admin)'."},
                    "value": {"type": "string", "description": "The value, or a short description for files."},
                    "source": {"type": "string", "description": "Where it came from, e.g. an endpoint or dump."},
                },
                "required": ["kind", "label"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "record_target_artifact",
            "description": (
                "Track something this engagement put on or changed on a target, so it gets cleaned up: an "
                "uploaded file or web shell, a dropped script or binary, a created account, a scheduled task or "
                "service, a changed config. Call it as soon as you create it, with a cleanup command REDCELL can "
                "run from the execution container to undo it (for example a request to your web shell that "
                "deletes the shell, or an SSH or SMB command), and a check_url when the item is reachable over "
                "HTTP. When you remove it yourself, call again with its id and status removed. When the run ends "
                "REDCELL runs the cleanup command for anything still present and tells the operator what is "
                "left. Things earlier runs left are listed in your context; they are not findings."),
            "parameters": {
                "type": "object",
                "properties": {
                    "id": {"type": "string", "description": "Id of an item already tracked, to update it or mark it removed."},
                    "kind": {"type": "string", "enum": ["file", "account", "service", "config", "other"]},
                    "host": {"type": "string", "description": "Target host or IP the change is on."},
                    "location": {"type": "string", "description": "Where it is: the path on the target, the URL, or the account name."},
                    "description": {"type": "string", "description": "What it is and why it was created."},
                    "cleanup": {"type": "string", "description": "Shell command, run from the execution container, that removes it."},
                    "check_url": {"type": "string", "description": "URL that answers 2xx while the item is still there."},
                    "status": {"type": "string", "enum": ["present", "removed"]},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "save_file",
            "description": (
                "Persist a file from the execution container to durable storage so it survives the "
                "container being torn down (the container's disk is ephemeral; only saved files outlast "
                "the run). Use for anything crucial you want to keep: exfiltrated data, a working PoC or "
                "exploit script, a credential dump, a large tool output, or evidence for a finding. Saved "
                "files are session-scoped, auto-restored into /root/artifacts/ at the start of future "
                "runs, and shown in the operator's Files panel. When the name is already used in this session, "
                "the new file gets a numbered name, which the result tells you. Optionally bind the file to a finding so "
                "it travels with that finding as evidence."),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Absolute path of the file inside the container, e.g. /root/loot/dump.sql or /tmp/poc.py."},
                    "label": {"type": "string", "description": "Optional short description of what the file is."},
                    "findingId": {"type": "string", "description": "Optional finding id (e.g. RC-001) to attach this file to as evidence."},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "load_file",
            "description": (
                "Restore a previously saved file back into the execution container. Checks the container "
                "disk first: if the file is already present at the destination it is left as-is and not "
                "re-downloaded. Otherwise it is fetched from durable storage and written to the "
                "destination. Use when you need an artifact saved earlier (this run or a previous run in "
                "this session) and it is not on disk. Auto-restored artifacts already live in "
                "/root/artifacts/."),
            "parameters": {
                "type": "object",
                "properties": {
                    "name": {"type": "string", "description": "Filename of the saved artifact to restore (as shown when it was saved / in the Files panel)."},
                    "dest": {"type": "string", "description": "Absolute destination path in the container. Defaults to /root/artifacts/<name>."},
                },
                "required": ["name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "record_host",
            "description": "Record a discovered host/service in the attack surface (subdomains, IPs, endpoints, open ports, detected tech).",
            "parameters": {
                "type": "object",
                "properties": {
                    "host": {"type": "string"},
                    "ip": {"type": "string"},
                    "ports": {"type": "array", "items": {
                        "type": "object",
                        "properties": {"port": {"type": "integer"}, "service": {"type": "string"}, "version": {"type": "string"}},
                    }},
                    "tech": {"type": "array", "items": {"type": "string"}},
                    "source": {"type": "string"},
                },
                "required": ["host"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "record_entity",
            "description": (
                "Record an OSINT intel entity and its relationships. Use for subjects that are not hosts: "
                "a person, email, username, org, social profile, phone, or a breach/paste the subject "
                "appears in. Set 'type' (person|email|username|org|profile|breach|phone|domain|other), "
                "'value' (the identifier, e.g. the email address or handle), an optional human 'label', and "
                "'source' (where it came from). To link entities, set 'relatedTo' to the value of an "
                "already-recorded entity and 'relation' to how they relate (e.g. 'owns', 'member of', "
                "'exposed in'), so the Intel panel shows the graph."),
            "parameters": {
                "type": "object",
                "properties": {
                    "type": {"type": "string", "enum": [
                        "person", "email", "username", "org", "profile", "breach", "phone", "domain", "other"]},
                    "value": {"type": "string"},
                    "label": {"type": "string"},
                    "source": {"type": "string"},
                    "relatedTo": {"type": "string", "description": "value of an existing entity to link to"},
                    "relation": {"type": "string", "description": "how they relate, e.g. owns / member of / exposed in"},
                },
                "required": ["type", "value"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "start_listener",
            "description": "Start a TCP listener on the operator host to catch a reverse shell. Returns the address the payload must call back to. Call this BEFORE triggering a reverse-shell payload. When an ngrok token is configured the callback is a public ngrok address, so targets can reach it with no open ports on the server.",
            "parameters": {
                "type": "object",
                "properties": {
                    "port": {"type": "integer", "description": "Port to listen on. Must be in the configured reachable callback range unless a remote VPS execution host is in use."},
                    "method": {"type": "string", "enum": ["auto", "ngrok", "direct"], "description": "How the target reaches the listener. 'auto' (default) uses ngrok when a token is configured, else a direct port. 'ngrok' forces a tunnel; 'direct' forces the server port."},
                },
                "required": ["port"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "shell_exec",
            "description": "Run a shell command on a caught reverse shell (the compromised foothold) and return its output. Use this for post-exploitation: enumerate the box (id, uname -a, sudo -l, SUID binaries, /etc/passwd), read files, hunt for credentials and keys, and set up deeper access. Pass the reverse shell's id. After you deliver a payload the id of any shell that lands is added to that tool's result; you can also call list_shells to see every live shell.",
            "parameters": {
                "type": "object",
                "properties": {
                    "shellId": {"type": "string", "description": "Id of the caught reverse shell to run the command on."},
                    "command": {"type": "string", "description": "The shell command to run on the foothold."},
                    "timeout": {"type": "integer", "description": "Seconds to wait for output (default 30, max 300)."},
                },
                "required": ["shellId", "command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_shells",
            "description": "List the live reverse shells caught in this session, with the id and remote address of each. Call this after you deliver a reverse-shell payload to find the id of the shell that landed, then drive it with shell_exec. Returns only shells that are still usable.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "open_pivot",
            "description": "Route tool traffic through a caught reverse shell so hosts only reachable from the compromised machine become scannable. Pass the reverse shell's id (from the Terminals panel / the caught-shell event). After this succeeds, delegate executors to scan or reach the internal network; record discovered internal hosts with record_host (source 'pivot').",
            "parameters": {
                "type": "object",
                "properties": {
                    "shellId": {"type": "string", "description": "Id of the caught reverse shell to pivot through."},
                },
                "required": ["shellId"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "close_pivot",
            "description": "Tear down the active network pivot and route tool traffic directly again.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "update_plan",
            "description": "Replace your task plan with the full list you send (like a todo list). Write it before your first delegation and send it again whenever a task starts, finishes, appears, or stops making sense. The operator sees it and the next run in this session starts from it. Several tasks may be in_progress at once since executors run in parallel.",
            "parameters": {
                "type": "object",
                "properties": {
                    "tasks": {
                        "type": "array",
                        "description": "Every task in the plan, in order. At most 30.",
                        "items": {
                            "type": "object",
                            "properties": {
                                "id": {"type": "string", "description": "Keep the id of an existing task; leave empty for a new one (ids like t1, t2 are assigned)."},
                                "title": {"type": "string", "description": "What the task is, in a short line."},
                                "status": {"type": "string", "enum": ["pending", "in_progress", "done", "dropped"]},
                                "note": {"type": "string", "description": "Optional short note: the outcome, or why it was dropped."},
                            },
                            "required": ["title", "status"],
                        },
                    },
                },
                "required": ["tasks"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "message_operator",
            "description": "Send a short message to the operator in the chat without waiting for a reply. Use it to answer the operator's messages and to report meaningful progress. It is non-blocking, unlike ask_operator.",
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "The message to send to the operator."},
                },
                "required": ["text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "show_to_operator",
            "description": (
                "Show files to the operator in the chat, with a short caption. Images appear as pictures, "
                "other files as rows they can download. Use it when a picture or a file says more than "
                "words: a screenshot of a login page or an error, an image or document found on the "
                "target, a dump or PoC you saved. Each item can be the artifact key a browser_screenshot "
                "or device screencap returned, the id or name of a saved file, or an absolute path in "
                "the container (the file is saved first). Up to 8 items. A file already shown in this run is "
                "not posted again; an executor that showed something says so in its report so the "
                "orchestrator does not repeat it."),
            "parameters": {
                "type": "object",
                "properties": {
                    "items": {"type": "array", "items": {"type": "string"},
                              "description": "Artifact keys, saved file ids or names, or container paths."},
                    "caption": {"type": "string", "description": "One or two plain sentences on what the operator is looking at."},
                },
                "required": ["items"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "ask_operator",
            "description": "Pause and ask the human operator a question before a sensitive or scope-affecting action.",
            "parameters": {
                "type": "object",
                "properties": {
                    "question": {"type": "string"},
                    "options": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["question"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_facts",
            "description": "Return REDCELL's own record for this run: the engagement mode in effect, reverse shells caught (count and when), listeners open, executors still running, findings recorded by severity, and actions blocked by the engagement mode. Call it before you tell the operator whether something did or did not happen, and answer from it rather than from memory.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "request_mode_change",
            "description": "Ask the operator to raise this run's engagement mode (read_only, then no_exploit, then full) when a blocked action is truly needed. It asks the operator in chat and waits; the mode changes only if the operator approves. Give the mode you need and a concrete reason.",
            "parameters": {
                "type": "object",
                "properties": {
                    "mode": {"type": "string", "enum": ["no_exploit", "full"], "description": "The mode you need."},
                    "reason": {"type": "string", "description": "What you need to do and why it is worth crossing the current limit."},
                },
                "required": ["mode", "reason"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "finish",
            "description": "Conclude the run with a short summary of what was achieved. The summary is posted to the operator's chat as your closing message.",
            "parameters": {
                "type": "object",
                "properties": {"summary": {"type": "string"}},
                "required": ["summary"],
            },
        },
    },
]

EXECUTOR_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "run_command",
            "description": "Run a shell command in the engagement's execution environment (Kali container or ops VPS). Output over 4,000 characters comes back as its start and end with a count of what was left out, and the full text is saved to a file you can grep.",
            "parameters": {
                "type": "object",
                "properties": {
                    "command": {"type": "string"},
                    "rationale": {"type": "string", "description": "One line: why run this."},
                },
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "shell_exec",
            "description": "Run a shell command ON a caught reverse shell (the compromised foothold), not in your own Kali container. Use for post-exploitation on the box you compromised: enumerate (id, uname -a, sudo -l, SUID, /etc/passwd), read files, hunt credentials/keys, escalate. Pass the reverse shell's id. Output over 4,000 characters comes back as its start and end, with the full text saved to a file in the execution environment.",
            "parameters": {
                "type": "object",
                "properties": {
                    "shellId": {"type": "string", "description": "Id of the caught reverse shell to run the command on."},
                    "command": {"type": "string", "description": "The shell command to run on the foothold."},
                    "timeout": {"type": "integer", "description": "Seconds to wait for output (default 30, max 300)."},
                },
                "required": ["shellId", "command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "mobile",
            "description": (
                "Drive the running Android device for DYNAMIC analysis via ADB and Frida. Only works in a "
                "mobile session with a device host attached (otherwise the review is static-only). Actions: "
                "'install' (install the session's uploaded APK from /root/assessment), 'packages' (list "
                "installed third-party apps), 'launch' (start an app by package), 'shell' (run an adb shell "
                "command given in 'command', e.g. 'run-as pkg cat databases/x'), 'screencap' (capture the "
                "screen and store it as evidence), 'input' (UI input via 'command', e.g. 'tap 200 400', "
                "'text hello', 'key KEYCODE_HOME'), 'pull' (base64 a device file at 'command'), 'frida_setup' "
                "(push and start a matching frida-server, required once before frida), 'frida_ps' (list device "
                "processes), 'frida_run' (run the Frida JS in 'script' against 'package'), 'ssl_unpin' (disable "
                "TLS certificate pinning for 'package' so you can observe its traffic)."),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": [
                        "install", "packages", "launch", "shell", "screencap", "input", "pull",
                        "frida_setup", "frida_ps", "frida_run", "ssl_unpin"]},
                    "package": {"type": "string", "description": "Target app package name (for launch/frida_run/ssl_unpin)."},
                    "command": {"type": "string", "description": "For shell/input/pull: the adb shell command, input args, or device file path."},
                    "script": {"type": "string", "description": "For frida_run: the Frida JavaScript hook to run."},
                    "timeout": {"type": "integer", "description": "Seconds to wait (default 30, max 300)."},
                },
                "required": ["action"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "report",
            "description": "Report the executor's result back to the orchestrator, optionally with a finding.",
            "parameters": {
                "type": "object",
                "properties": {
                    "summary": {"type": "string"},
                    "finding": {
                        "type": "object",
                        "properties": {
                            "title": {"type": "string"},
                            "severity": {"type": "string", "enum": ["critical", "high", "medium", "low", "info"]},
                            "cvss": {"type": "number", "description": "CVSS 3.1 base score 0-10."},
                            "location": {"type": "string"},
                            "cwe": {"type": "string"},
                            "evidence": {"type": "string", "description": "Short proof: the output, or for code the source lines with their numbers, that shows the issue."},
                        },
                    },
                },
                "required": ["summary"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_open",
            "description": "Open a URL in a real browser. Use the browser (not curl) for JS-rendered apps and SPAs, login and multi-step flows, and client-side bugs where raw HTTP cannot see the page. Returns the final url, title, HTTP status, the redirect chain, the security-relevant response headers (CSP, HSTS, X-Frame-Options, CORS, server and so on), the cookies the response set with their flags (values omitted), and which common security headers are missing. browser_click and browser_type return the same fields when they cause a page navigation.",
            "parameters": {
                "type": "object",
                "properties": {"url": {"type": "string"}},
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_click",
            "description": "Click the first element matching a CSS selector in the open browser page.",
            "parameters": {
                "type": "object",
                "properties": {"selector": {"type": "string", "description": "CSS selector."}},
                "required": ["selector"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_type",
            "description": "Type text into the element matching a CSS selector. Set submit to press Enter after (useful for search boxes and logins).",
            "parameters": {
                "type": "object",
                "properties": {
                    "selector": {"type": "string", "description": "CSS selector."},
                    "text": {"type": "string"},
                    "submit": {"type": "boolean"},
                },
                "required": ["selector", "text"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_read",
            "description": "Read the current page: visible text plus notable links and input fields. Use it to see what rendered after navigation or a click.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_screenshot",
            "description": "Capture a screenshot of the current page as evidence.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_cookies",
            "description": "List the browser's cookies for the current page: name, domain, path, expiry (or session), HttpOnly, Secure, SameSite, the first 12 characters of the value and its length. Use it after a login to check session cookie flags, and before and after login or logout to see whether the session id rotates. Full values are never returned.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_storage",
            "description": "List localStorage and sessionStorage keys for the current page's origin with values truncated to 200 characters and their full lengths. Keys whose name or value looks like a token (JWT shape, token, secret, key, auth) are flagged. Use it to find tokens a SPA keeps in script-readable storage, which any XSS can steal.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_eval",
            "description": "Evaluate a JavaScript expression in the current page and return its JSON-serialised result (capped at 4000 characters, 5 second timeout; a returned promise is awaited). Only runs when the current page is in the session scope. Use it to confirm a DOM XSS sink, inspect client-side state or config objects, or check what a script can read, not to browse; prefer browser_read for page content.",
            "parameters": {
                "type": "object",
                "properties": {
                    "expression": {"type": "string", "description": "JavaScript to evaluate, for example document.querySelectorAll('script[src]').length or window.__APP_CONFIG__. The value of the last expression is returned."},
                    "rationale": {"type": "string", "description": "One line: what this proves."},
                },
                "required": ["expression"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "browser_network",
            "description": "Show the network requests the current page made since its last navigation: method, url, status, resource type, request content-type and whether a body was sent, response content-type and size (latest 100). Use it after browser_open, a click or a form submit to discover the API endpoints and XHR calls a JS app uses, then test those endpoints directly.",
            "parameters": {
                "type": "object",
                "properties": {
                    "method": {"type": "string", "description": "Only this HTTP method, for example POST."},
                    "url_contains": {"type": "string", "description": "Only URLs containing this text, for example /api/."},
                    "status_min": {"type": "integer", "description": "Only responses with at least this status, for example 400 for errors."},
                    "only_xhr": {"type": "boolean", "description": "Only XHR and fetch calls, hiding documents, scripts, images and styles."},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "nmap_scan",
            "description": "Port/service scan with nmap. Results are parsed and recorded onto the Attack Surface automatically; you get a concise summary, not raw text. Prefer this over running nmap via run_command.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "Host, IP, hostname, or CIDR."},
                    "ports": {"type": "string", "description": "Port spec, e.g. '80,443,8080' or '1-1000'. Optional."},
                    "service_detection": {"type": "boolean", "description": "Detect service versions (-sV)."},
                    "scripts": {"type": "boolean", "description": "Run default NSE scripts (-sC). Their output is returned with each port and host."},
                },
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "nuclei_scan",
            "description": "Run nuclei templates against a URL. Matches are recorded as findings (with CVSS where nuclei provides it). Returns a summary.",
            "parameters": {
                "type": "object",
                "properties": {
                    "target": {"type": "string", "description": "URL to scan, e.g. https://app.example.com."},
                    "severity": {"type": "string", "description": "Optional severity filter, e.g. 'critical,high,medium'."},
                    "tags": {"type": "string", "description": "Optional template tag selection, e.g. 'cve,sqli,rce' or 'exposures,misconfiguration'. Picks which nuclei template sets run."},
                },
                "required": ["target"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_discover",
            "description": "Directory or vhost discovery with ffuf. Returns the discovered paths (or vhosts) with status codes, structured. Record notable exposures with report/record_finding yourself.",
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "Base URL, e.g. https://app.example.com."},
                    "mode": {"type": "string", "enum": ["dir", "vhost"], "description": "Directory brute force or virtual-host discovery. Default dir."},
                    "wordlist": {"type": "string", "description": "Optional wordlist path in the container."},
                },
                "required": ["url"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "msf_search",
            "description": "Search Metasploit modules by keyword. Returns matching module paths.",
            "parameters": {
                "type": "object",
                "properties": {"query": {"type": "string", "description": "e.g. 'apache struts' or a CVE id."}},
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "msf_run",
            "description": "Run a Metasploit module with options and return its output. Use msf_search first to find the exact module path. Set RHOSTS and other options via options. For an exploit that should yield access, hand the session to REDCELL instead of letting it die when msfconsole exits: set use_listener true (and listener_port to an open listener's port). The tool then sets a reverse-shell PAYLOAD with LHOST/LPORT pointing at that REDCELL listener and DisablePayloadHandler, so the callback becomes a normal shell you drive with shell_exec. Sequence: the orchestrator opens the listener with start_listener (executors cannot) and passes the port in the objective; you run msf_run with use_listener and that port. Meterpreter is out of scope: pass a plain reverse shell payload (default cmd/unix/reverse_bash, or generic/shell_reverse_tcp for Windows) or set payload explicitly. The result reports whether a shell arrived and its shellId.",
            "parameters": {
                "type": "object",
                "properties": {
                    "module": {"type": "string", "description": "Full module path, e.g. auxiliary/scanner/http/http_version."},
                    "options": {"type": "object", "description": "Module options, e.g. {\"RHOSTS\": \"10.0.0.5\", \"RPORT\": \"8080\"}."},
                    "use_listener": {"type": "boolean", "description": "Wire the module's payload to an open REDCELL listener so a caught shell survives msfconsole exiting."},
                    "listener_port": {"type": "integer", "description": "Port of the open REDCELL listener to call back to (from start_listener). Setting it implies use_listener."},
                    "payload": {"type": "string", "description": "Reverse-shell payload for listener mode, e.g. cmd/unix/reverse_bash, generic/shell_reverse_tcp, windows/shell_reverse_tcp. Bind and meterpreter payloads are rejected. Defaults to a generic reverse shell for the module's platform."},
                },
                "required": ["module"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "msf_payload",
            "description": "Generate a reverse-shell payload file with msfvenom, wired to an open REDCELL listener (LHOST/LPORT set to its callback). The orchestrator opens the listener with start_listener (executors cannot) and passes the port; you build the payload and deliver it to the target so the callback lands as a shell you drive with shell_exec. Only reverse shell payload families are allowed (linux/windows/php/python/java/cmd); bind and meterpreter payloads are rejected. Returns the in-container path, size, sha256, and the exact LHOST/LPORT used.",
            "parameters": {
                "type": "object",
                "properties": {
                    "payload": {"type": "string", "description": "msfvenom reverse-shell payload, e.g. linux/x64/shell_reverse_tcp, windows/shell_reverse_tcp, php/reverse_php, python/shell_reverse_tcp, java/jsp_shell_reverse_tcp, cmd/unix/reverse_bash."},
                    "format": {"type": "string", "description": "Output format: elf, exe, raw, php, war, jsp, asp, aspx, py, sh, ps1, dll, macho, jar, vbs."},
                    "encoder": {"type": "string", "description": "Optional msfvenom encoder, e.g. x86/shikata_ga_nai."},
                    "arch": {"type": "string", "description": "Optional architecture, e.g. x86, x64."},
                    "listener_port": {"type": "integer", "description": "Port of the open REDCELL listener to point the payload at (from start_listener). Defaults to the only open listener."},
                },
                "required": ["payload", "format"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "osint_subdomains",
            "description": "Passive subdomain enumeration with subfinder. Parses discovered subdomains and records up to the first 100 as hosts on the attack surface. When more are found, the result reports how many were recorded and how many were not. Returns a structured sample of up to 40. Use on OSINT and recon engagements.",
            "parameters": {
                "type": "object",
                "properties": {
                    "domain": {"type": "string", "description": "Root domain, e.g. example.com."},
                },
                "required": ["domain"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "scan_secrets",
            "description": "Scan the source tree for hard-coded secrets (API keys, private keys, tokens, assigned passwords). Records up to 30 hits as findings (CWE-798), returns a structured sample, and lists the file and line of any hit it left out. Use this on code-review engagements; the cloned or mounted source is at /src.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Directory to scan. Defaults to /src."},
                },
            },
        },
    },
]

_EXECUTOR_RECORD = ("record_finding", "record_loot", "record_host", "record_entity",
                    "save_file", "load_file", "record_target_artifact")
_EXECUTOR_SHARED = (*_EXECUTOR_RECORD, "list_shells", "show_to_operator")
EXECUTOR_TOOLS += [t for t in ORCHESTRATOR_TOOLS if t["function"]["name"] in _EXECUTOR_SHARED]

READ_PLAYBOOK_TOOL = {
    "type": "function",
    "function": {
        "name": "read_playbook",
        "description": "Read more of a playbook that is attached to you but too long to show in full. Name a section from the list under the playbook to get that section, including its subsections. Leave section out to read the text from an offset and get the full list of sections. Up to 6,000 characters come back at a time; when next_offset is present, call again with it to go on.",
        "parameters": {
            "type": "object",
            "properties": {
                "playbook": {"type": "string", "description": "Name of the attached playbook."},
                "section": {"type": "string", "description": "Section heading, or its number from the list."},
                "offset": {"type": "integer", "description": "Character to start from within the section or text (default 0)."},
            },
            "required": ["playbook"],
        },
    },
}
