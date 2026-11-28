# Security Policy

REDCELL is a red-team platform that runs real offensive tooling. Two things fall
under this policy: vulnerabilities in REDCELL itself, and responsible use of the
tool.

## Supported versions

Security fixes land on the latest release. We recommend always running the most
recent version.

| Version       | Supported |
| ------------- | --------- |
| Latest release | Yes      |
| Older releases | No       |

## Reporting a vulnerability

Report security issues privately. Do not open a public issue, pull request, or
discussion for anything exploitable.

**Preferred:** use GitHub's private vulnerability reporting on this repository.
Go to the Security tab and click "Report a vulnerability". This opens a private
advisory that only you and the maintainers can see.

**Alternative:** email the maintainer at fuadelizade469@gmail.com.

Please include:

- What the issue is and where it lives (file, endpoint, or component)
- Steps to reproduce or a proof of concept
- The impact you believe it has

## Response timeline

- **Acknowledgement**: within 3 business days
- **Initial assessment**: within 7 business days
- **Fix or mitigation**: as soon as practical, depending on severity

Once a fix is ready we will coordinate disclosure with you.

## Scope

The following are in scope for this policy:

- Authentication and authorization bypasses in the API or web UI
- Credential exposure (API keys, database secrets, SSH keys)
- Remote code execution outside of intended execution containers
- Scope enforcement failures (agent acting outside the defined scope)
- Cross-site scripting, injection, or similar web vulnerabilities in the UI
- Privilege escalation between user roles

The following are out of scope:

- Vulnerabilities in target systems discovered during authorized testing
- Issues in third-party dependencies (report these upstream, but let us know)
- Social engineering of REDCELL users
- Denial of service against a self-hosted instance

## Acknowledgments

We credit reporters in the advisory and release notes (unless you prefer to stay
anonymous). Let us know your preference when reporting.

## Responsible use

REDCELL exists for authorized security testing: engagements you are contracted
for, CTFs, and your own labs. Do not point it at systems you do not own or have
written permission to test. Doing so is likely illegal, and the responsibility
is yours, not the maintainers'. See the responsible-use note in the README.
