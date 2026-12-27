# Frequently asked questions

REDCELL is an AI red team platform for authorised security testing. This FAQ answers common setup and support questions and lists first checks for common failures.

## Who should use REDCELL?

Use REDCELL only on systems you own or have explicit written permission to test. Keep the authorised scope, target list and testing window with your engagement records.

## What do I need before I start?

You need Docker and an API key for a model provider, or a local model through Ollama. Follow the [README](README.md) quickstart, then add the provider key in the app under Settings, where it is stored encrypted. Provider keys do not go in `.env`. That file is for backend settings (see `.env.example`) and should never be committed.

## Which model providers can I use?

REDCELL is provider agnostic through LiteLLM. Record the provider and model name when you report a problem, but do not include the API key.

## What report formats are available?

The project can produce PDF, JSON and SARIF output. Note the format you selected if a report is missing or malformed.

## How do I get support?

See [SUPPORT.md](SUPPORT.md) for what to check first and what to include in an issue.

## Troubleshooting

### Containers do not start

Check Docker is running, confirm the required ports are free, and read the logs for the first service that exits. Rebuild only after noting the original error.

### The model provider rejects requests

Confirm the key is saved in the app under Settings, the model name is valid for that provider, and the account has quota. Try a small request outside a full engagement to separate provider errors from target errors.

### A run cannot reach the target

Confirm the target is inside your authorised scope, then check container networking, DNS, proxy settings and any firewall rules between the Kali container and the target.

### A run stops or repeats the same step

Save the run identifier and the last visible step, check provider rate limits, and retry with a smaller scope. Include timing and token usage details if they are shown.

### A report is empty or incomplete

Check whether the run finished, whether findings were recorded before export, and whether the report shows as failed. Dismissed findings are left out of reports. Keep the JSON output if available because it helps maintainers inspect the structure, but it contains targets, finding locations and request and response evidence, so remove anything sensitive before sharing it.
