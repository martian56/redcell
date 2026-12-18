---
name: Authentication and session testing
description: Test login flows, default credentials and session handling for weaknesses.
kinds: [network, general]
keywords: [authentication, login, default credentials, default password, session, cookie, brute force, password, credential, logout, session fixation]
tools: [browser_open, browser_type, browser_read, browser_cookies, browser_storage, run_command, record_finding, record_loot]
---

Use this when a target has a login, a session cookie or any access-control boundary. Prefer a few targeted guesses over noisy brute forcing, and keep attempts within scope and rate limits.

### When to use
Any authenticated application, admin panel, API with tokens, or device with a web login.

### Approach
1. Try documented default credentials first for the detected product (for example admin and admin on a fresh appliance). Use `browser_open` and `browser_type` to submit.
2. Check the session cookie. After login, read it and look for missing `HttpOnly`, missing `Secure`, or a predictable or non-rotating value. `browser_cookies` lists every cookie's flags with a value prefix and length, and the set_cookies field that `browser_open` and a submitting `browser_type` return shows the flags exactly as the server sent them. `curl -sI` also shows `Set-Cookie` attributes. SPAs often keep the session in script-readable storage instead, so run `browser_storage` and treat a flagged token there as stealable by any XSS.
3. Test session lifecycle: confirm the session id changes on login (no fixation) and is invalidated on logout. Compare the `browser_cookies` value prefix and length before and after each step.
4. Check for user enumeration: a different message or timing for a valid versus invalid username.
5. If the objective allows credential guessing and there is no lockout, run a small, scoped `hydra` attempt against a known-weak account list. Stop at the first hit and respect any lockout policy.

### Evidence to capture
Save the request and response showing the bypass or weak attribute, the cookie flags, and any valid credential pair recovered.

### When to stop
Stop as soon as you prove one issue. Do not lock out real accounts or run large password lists.

### What to record
Record default or weak credentials and cite CWE-1392 (use of default credentials) or CWE-287 (improper authentication). For missing cookie flags cite CWE-614 or CWE-1004. For session fixation cite CWE-384. Store recovered credentials with `record_loot`.
