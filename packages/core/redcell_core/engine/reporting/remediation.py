"""What to print as the fix for a finding that has none of its own."""

from __future__ import annotations

from ...finding_match import cwe_family, title_families

NO_FIX = "No fix was recorded for this finding. Agree on one with the team that owns the affected component."

FIXES = {
    "sqli": "Use parameterized queries for every database call and give the database account only the rights it needs.",
    "xss": "Encode output for the place it is shown in, and add a content security policy as a second layer.",
    "cmdi": "Do not pass user input to a shell. Call the program directly with a fixed argument list, and accept only "
            "expected values.",
    "traversal": "Do not build file paths from user input. Map requests to a fixed list of files, and check that the "
                 "resolved path stays inside the allowed folder.",
    "upload": "Accept only the file types that are needed, store uploads outside the web root under generated names, "
              "and never execute them.",
    "ssrf": "Allow outgoing requests only to a fixed list of hosts, and block internal and metadata addresses after "
            "the name is resolved.",
    "xxe": "Turn off external entities and document type definitions in the XML parser.",
    "ssti": "Do not build templates from user input. Pass input to a fixed template as data.",
    "deserialization": "Do not deserialize untrusted data into objects. Use a plain data format such as JSON and "
                       "check its structure.",
    "idor": "Check on the server, for every request, that the signed in user may access the requested record.",
    "redirect": "Redirect only to a fixed list of destinations or to paths on the same site.",
    "jwt": "Accept only the expected signing algorithm, verify every token on the server, and use a long random key.",
    "session": "Issue a new session id at sign in, set the HttpOnly, Secure and SameSite cookie attributes, and end "
               "sessions on sign out and after inactivity.",
    "csrf": "Require an anti-CSRF token on every request that changes state, and set the SameSite cookie attribute.",
    "bruteforce": "Limit attempts per account and per address, slow down repeated failures, and offer a second factor.",
    "cors": "Allow only the origins that need access, and never combine a reflected origin with credentials.",
    "headers": "Set the missing security headers at the web server or proxy so that they cover every response.",
    "dirlisting": "Turn off directory listing in the web server and remove files that should not be public.",
}


def remediation_for(finding) -> str:
    if (finding.remediation or "").strip():
        return finding.remediation
    family = cwe_family(finding.cwe)
    if family is None:
        named = title_families(finding.title)
        family = next(iter(named)) if len(named) == 1 else None
    return FIXES.get(family, NO_FIX)
