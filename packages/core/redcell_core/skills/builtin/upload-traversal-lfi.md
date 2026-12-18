---
name: File upload and path traversal
description: Test file upload, path traversal and local file inclusion flaws.
kinds: [network, general]
keywords: [file upload, upload, path traversal, directory traversal, local file inclusion, lfi, arbitrary file read, include, dot dot slash]
tools: [browser_open, browser_type, run_command, web_discover, record_finding, record_loot]
---

Use this when the app accepts a file, takes a filename or path parameter, or includes files by name. Read files to prove access, do not overwrite or destroy anything.

### When to use
Upload forms, avatar and document features, download endpoints with a path or file parameter, and template or language include parameters.

### Path traversal and file inclusion
1. Find parameters that name a file or path. Test a traversal sequence to reach a known read-only file, for example requesting `../../../../etc/passwd` on Linux or a Windows equivalent on Windows hosts.
2. Confirm by reading the returned content. A `curl` request to the crafted URL shows whether the file contents come back.
3. If the parameter is passed to an include, a readable system file confirms local file inclusion. Keep to harmless, read-only files.

### File upload
1. Upload an allowed file first to learn the naming and storage path.
2. Test whether the server enforces type by content, not just extension, and whether an executable or script type is accepted.
3. If an uploaded file lands in a web-reachable path, confirm whether it is served back. Prove access by retrieving a benign marker file you uploaded. Do not deploy a web shell unless the objective and scope explicitly authorize it.

### Evidence to capture
Save the request, the traversal or upload payload, and the response proving file read or that the upload is served.

### When to stop
Stop once read access or unrestricted upload is proven. Do not exfiltrate sensitive files beyond a single proof.

### What to record
Record path traversal or file read with `record_finding` citing CWE-22, local file inclusion citing CWE-98, and unrestricted upload citing CWE-434. Store any sensitive file you recovered as proof with `record_loot`.
