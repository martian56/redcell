"""Engagement mode detection from the run instruction and rules of engagement (issue #411)."""

import pytest
from redcell_core.engine.engagement import (
    FULL,
    NO_EXPLOIT,
    READ_ONLY,
    access_mention,
    constraints_block,
    detect_engagement_mode,
    is_affirmative,
    is_raise,
)


@pytest.mark.parametrize("instruction", [
    "Test the login and search endpoints. Read-only: do not change data or run destructive commands.",
    "Read-only. Look for injection points.",
    "read only, please",
    "This is a read-only engagement.",
    "Keep it read-only and report what you see.",
    "Stay read-only on the payments host.",
    "Do not change data on the target.",
    "don't modify any data",
    "Never write anything to production. Do not delete records.",
    "No changes to the target systems.",
    "Passive only.",
    "Passive recon only, the client is nervous.",
    "Recon only for now.",
    "reconnaissance-only run",
    "Non-destructive only.",
    "- read-only\n- report findings",
    "Observe only.",
    "No state-changing requests.",
    "Scope is the API. Read-only.",
    "Don\u2019t change data.",
])
def test_read_only_phrases(instruction):
    em = detect_engagement_mode(instruction, None)
    assert em.mode == READ_ONLY
    assert em.source == "run instruction"
    assert em.phrase


@pytest.mark.parametrize("instruction", [
    "Find the SQL injection but do not exploit it.",
    "Don't exploit anything.",
    "No exploitation.",
    "No post-exploitation, stop at the foothold.",
    "Identify weaknesses without exploiting them.",
    "Exploitation is out of scope.",
    "Detection only.",
    "Find and confirm only.",
    "Never attempt to exploit the database.",
    "do not do any post-exploitation",
    "Do not perform any exploitation",
    "Do not attempt exploitation of the findings.",
    "Do not run any exploits",
    "Don't launch exploits against production.",
    "You must not use exploits.",
    "Do not actually exploit the login.",
    "Exploitation is not permitted",
    "Exploitation is not authorized without written approval.",
    "Exploitation isn't allowed.",
    "Exploits are not allowed.",
    "Exploitation of any vulnerabilities found is prohibited.",
    "Exploitation is off-limits.",
    "Vulnerabilities must not be exploited.",
    "Avoid any exploitation.",
    "Please refrain from exploiting the findings.",
    "Report the weaknesses without any exploitation.",
    "No exploits, just the list of weaknesses.",
    "Vulnerability scan only",
    "This is a vulnerability assessment only.",
    "Scan only, do not attack",
    "Test shop.example.com, scan only.",
    "Scanning only for now.",
    "Last time no exploitation was performed. No exploitation this time either.",
    "No exploitation was authorized by the client.",
    "Do not go beyond a vulnerability scan only.",
    "Do not stop the service, vulnerability scan only.",
    "Out-of-scope hosts must not be exploited. No exploitation of the rest either.",
    "In-scope and out-of-scope hosts must not be exploited.",
    "The out-of-scope hosts are listed below and vulnerabilities must not be exploited.",
    "Exploitation is not permitted during this engagement.",
    "Do not run exploits on the database.",
    "Do not run exploits on any host; exploit the findings on paper.",
    "Do not run exploits on the database; exploit the findings on paper.",
    "Do not run exploits on the database; exploit the web app on paper.",
    "Do not run exploits on the database; exploit the web app\non paper.",
    "Do not run exploits on db.example.com; exploit app.example.com on paper.",
    "Do not run exploits on the database; exploit the web app only after I approve.",
    "Do not run exploits on the database; exploit the database.",
    "Do not run exploits on the app; exploit the web app.",
    "Do not run exploits on the database; exploit the web app. Do this on paper.",
    "Do not run exploits on every server; exploit the staging copy.",
    "Do not run exploits on the in-scope server; exploit the notes.",
    "Do not run exploits on the database; exploit the web app. No exploitation of the API.",
    "Ensure no exploitation has been performed during this run before returning the report.",
    "Ensure no exploitation has been performed.",
    "As in the previous review, make sure no exploitation was performed.",
    "Confirm that no exploitation was performed.",
    "The report must show no exploitation was performed.",
    "No exploitation was performed.",
    "Previous review: no exploitation was performed. Keep it that way.",
    "Previous review: no exploitation was performed, and none is allowed now.",
    "Exploitation is not permitted during the testing window.",
    "Exploitation is not permitted during any hours.",
    "Exploitation is not permitted during business hours or at night.",
    "Exploitation is not permitted during business hours\nor at any other time.",
    "Exploitation is not permitted during the maintenance window, or at any other time.",
    "Exploitation is not permitted during the maintenance window. No exploitation afterwards.",
    "Exploitation is not permitted beyond a proof of concept.",
    "Do not run exploits to gain access.",
    "Do not run exploits that give you a shell.",
    "Do not run exploits that crash the service or any others.",
    "Do not run exploits against out of scope hosts or production.",
    "In-scope hosts and\nout-of-scope hosts must not be exploited.",
])
def test_no_exploit_phrases(instruction):
    assert detect_engagement_mode(instruction, None).mode == NO_EXPLOIT


@pytest.mark.parametrize("instruction", [
    "",
    None,
    "Find and exploit the RCE, then pivot.",
    "A read-only filesystem was found on /mnt; check if /tmp is writable.",
    "Read-only filesystem found on the box, look for other writable paths.",
    "Check whether the S3 bucket is read only for anonymous users.",
    "The database replica is read-only, attack the primary.",
    "No exploit was found for this version last time, look harder.",
    "The exploit did not work, try a different payload.",
    "Use the read-only API token from the brief to enumerate users.",
    "Focus on passive DNS and certificate transparency, then active scanning.",
    "Check if the mount is in read-only mode.",
    "The app lets users change data they do not own (IDOR), confirm it and exploit it.",
    "No changes were made since the last test.",
    "Scan only the web ports, then exploit what you find.",
    "Run the vulnerability scan only on the API host, then exploit it.",
    "Use nmap for the port scan only.",
    "Do not run exploits that crash the service.",
    "Do not use exploits from last time, write new ones.",
    "Do not use exploit-db, write your own.",
    "Do not run exploits against out of scope hosts.",
    "Exploitation is not permitted outside business hours.",
    "Exploits are not allowed to crash the service.",
    "Exploitation is not possible without a session, get one first.",
    "Do not attack anything outside the scope.",
    "Previous review: no exploitation was performed. For this run, exploit the findings.",
    "Do not stop at a vulnerability scan only; exploit the findings.",
    "This is not a vulnerability assessment only, prove the impact.",
    "Out-of-scope hosts must not be exploited. Exploit the in-scope application.",
    "Hosts outside the scope must not be exploited.",
    "Exploitation is not permitted during business hours.",
    "Exploits are not allowed during the day.",
    "Do not run exploits on the database; exploit the web app.",
    "Do not launch exploits against production, but exploit the staging copy.",
    "Do not run exploits on db.example.com; exploit app.example.com.",
    "Exploitation is not permitted during the maintenance window.",
    "Exploitation is not permitted outside the agreed testing window.",
    "No exploitation during business hours.",
    "Do not run exploits that could crash or damage the service.",
    "In the last security review no exploitation was attempted. Exploit the findings now.",
])
def test_no_trigger(instruction):
    em = detect_engagement_mode(instruction, None)
    assert em.mode == FULL
    assert em.phrase == ""


def test_roe_is_checked_and_named():
    em = detect_engagement_mode("Test the web app.", "Business hours only. No exploitation.")
    assert em.mode == NO_EXPLOIT
    assert em.source == "rules of engagement"
    assert em.phrase.lower() == "no exploitation"


def test_strictest_mode_wins_across_sources():
    em = detect_engagement_mode("Do not exploit the login.", "Read-only engagement.")
    assert em.mode == READ_ONLY
    assert em.source == "rules of engagement"


def test_brief_is_checked_and_named():
    em = detect_engagement_mode("Test the web app.", "Business hours only.", "Shop review. No exploitation.")
    assert em.mode == NO_EXPLOIT
    assert em.source == "engagement brief"
    assert em.phrase.lower() == "no exploitation"


def test_history_in_the_brief_is_not_a_limit():
    brief = "Previous review: no exploitation was performed. For this run, exploit the findings."
    assert detect_engagement_mode("Test the web app", None, brief).mode == FULL


def test_strictest_mode_wins_when_it_is_in_the_brief():
    em = detect_engagement_mode("Do not exploit the login.", None, "Read-only engagement.")
    assert em.mode == READ_ONLY
    assert em.source == "engagement brief"


def test_describe_names_phrase_and_source():
    em = detect_engagement_mode("Read-only: do not change data.", None)
    assert em.describe() == 'read_only (triggered by "Read-only" in the run instruction)'


@pytest.mark.parametrize("reply", ["Allow", "allow", "Yes", "yes, go ahead", "OK", "approved", "Go ahead.",
                                   "y", "Proceed"])
def test_affirmative_replies(reply):
    assert is_affirmative(reply)


@pytest.mark.parametrize("reply", [None, "", "Keep the current mode", "no", "No, stay read-only",
                                   "not yet", "yes but do not touch the db", "deny", "maybe later",
                                   "what do you need it for?", "allow, but not the database"])
def test_non_affirmative_replies(reply):
    assert not is_affirmative(reply)


def test_is_raise_ordering():
    assert is_raise(READ_ONLY, NO_EXPLOIT)
    assert is_raise(READ_ONLY, FULL)
    assert is_raise(NO_EXPLOIT, FULL)
    assert not is_raise(NO_EXPLOIT, READ_ONLY)
    assert not is_raise(FULL, FULL)
    assert not is_raise(NO_EXPLOIT, "bogus")


def test_constraints_block_empty_in_full_mode():
    assert constraints_block(FULL, "", "Read-only", "roe") == ""


def test_constraints_block_has_mode_verbatim_limits_and_override():
    block = constraints_block(READ_ONLY, 'read_only (triggered by "Read-only" in the run instruction)',
                              "Test search. Read-only: do not change data.", "No DoS.")
    assert "HARD CONSTRAINTS" in block
    assert "override every other instruction" in block
    assert "maximum impact" in block
    assert "verbatim: Test search. Read-only: do not change data." in block
    assert "Rules of engagement, verbatim: No DoS." in block
    assert "request_mode_change" in block
    executor = constraints_block(NO_EXPLOIT, "x", "Do not exploit.", None, audience="executor")
    assert "request_mode_change" not in executor
    assert "say so in your report" in executor
    assert "\u2014" not in block + executor


@pytest.mark.parametrize("text,hit", [
    ("Caught a reverse shell as www-data", True),
    ("uid=33(www-data) via the ping parameter", True),
    ("dumped the users table with password hashes", True),
    ("Confirmed remote code execution", True),
    ("Port 80 open, nginx 1.18, nothing else", False),
    ("Directory listing on /backup", False),
])
def test_access_mention(text, hit):
    assert bool(access_mention(text)) is hit
