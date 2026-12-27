# Frequently asked questions

Redcell is an AI red team platform for authorised security testing. This FAQ answers common setup and support questions and lists first checks for common failures.

## Who should use Redcell?

Use Redcell only on systems you own or have explicit written permission to test. Keep the authorised scope, target list and testing window with your engagement records.

## What do I need before I start?

Follow the README for the current Docker, model provider and environment requirements. Start from `.env.example`, keep real keys in a local environment file, and never commit them.

## Which model providers can I use?

Redcell is provider agnostic through LiteLLM. Record the provider and model name when you report a problem, but do not include the API key.

## What report formats are available?

The project can produce PDF, JSON and SARIF output. Note the format you selected if a report is missing or malformed.

## How do I get support?

Search existing issues first. Include the commit, operating system, Docker version, model provider, selected mode, target type and exact error text. Redact target addresses, credentials, tokens and report contents that are not safe to share.

## Troubleshooting

### Containers do not start

Check Docker is running, confirm the required ports are free, and read the logs for the first service that exits. Rebuild only after noting the original error.

### The model provider rejects requests

Confirm the key is present locally, the model name is valid for that provider, and the account has quota. Try a small request outside a full engagement to separate provider errors from target errors.

### A run cannot reach the target

Confirm the target is inside your authorised scope, then check container networking, DNS, proxy settings and any firewall rules between the Kali container and the target.

### A run stops or repeats the same step

Save the run identifier and the last visible step, check provider rate limits, and retry with a smaller scope. Include timing and token usage details if they are shown.

### A report is empty or incomplete

Check whether the run finished, whether findings were recorded before export, and whether the selected output format completed. Keep the JSON output if available because it helps maintainers inspect the structure without sensitive PDF content.
