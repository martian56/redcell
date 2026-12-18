---
name: Cross-site scripting testing
description: Find reflected, stored and DOM based XSS in a web application.
kinds: [network, general]
keywords: [xss, cross-site scripting, reflected, stored xss, dom xss, script injection, html injection, output encoding]
tools: [browser_open, browser_type, browser_read, browser_eval, browser_storage, browser_screenshot, run_command, nuclei_scan, record_finding]
---

Use this when user input is echoed back into a page, a document or a response. Use a harmless marker to prove execution, never a payload that damages data or targets real users.

### When to use
Search fields, profile and comment fields, error pages, URL parameters reflected into HTML, and any input that later renders in another user's view.

### Approach
1. Map every input that appears in a response. Send a unique harmless marker string and find where it lands with `browser_read` or by reading the raw response.
2. Inspect the reflection context: inside HTML text, an attribute, a script block or a URL. The context decides whether encoding is missing. The headers that `browser_open` returns show whether a Content-Security-Policy would block inline script.
3. Test a minimal proof such as a benign alert-style marker only to confirm execution. Prefer confirming in a real browser with `browser_open` and `browser_type` so client-side rendering is exercised.
4. For stored XSS, submit the marker, then load the page that displays it to a viewer and confirm it executes there.
5. For DOM based issues, read the page scripts and trace input from a source such as `location.hash` to a sink such as `innerHTML`. Use `browser_eval` to check the live DOM, for example whether your marker landed as an element rather than text, and `browser_storage` to show which tokens an executing script could read.
6. `nuclei_scan` with xss-related tags can flag obvious reflected cases, but confirm manually.

### Evidence to capture
Save the input, the reflecting endpoint, the response snippet showing the unencoded marker, and a screenshot with `browser_screenshot` when it executes.

### When to stop
Stop once execution is proven in one context. Do not weaponize against real sessions or users.

### What to record
Record the finding with `record_finding` and cite CWE-79. Note the type (reflected, stored, DOM) and the exact parameter and page in the location.
