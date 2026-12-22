# Knowledge corpus ingestion

REDCELL keeps a knowledge store of reusable techniques and references. At planning time the orchestrator embeds the run context and pulls the closest knowledge entries into its prompt. Corpus ingestion fills that store with public security standards, so a run can lean on ATT&CK techniques and OWASP test cases without anyone typing them in.

Each ingested entry records where it came from: a `source` label, the upstream `external_id` (for example `T1059.001` or `WSTG-INFO-01`), a `url` and a `license`. Entries are stored in the `reference` category and the text reads as `<id> <title>: <body>`, so retrieved snippets explain themselves.

Ingestion is idempotent. Entries are keyed on source and external id: a second run with the same file leaves rows untouched, and a newer upstream file only updates the entries whose text changed.

## Formats

| Format | Upstream file | Default source | License label |
| --- | --- | --- | --- |
| `attack` | `enterprise-attack.json`, the STIX bundle in the `mitre-attack/attack-stix-data` repository on GitHub | `mitre-attack` | MITRE ATT&CK Terms of Use |
| `wstg` | `checklists/checklist.json` in the `OWASP/wstg` repository | `owasp-wstg` | CC BY-SA 4.0 |
| `asvs` | the flat JSON export attached to the `OWASP/ASVS` repository releases | `owasp-asvs` | CC BY-SA 4.0 |
| `jsonl` | your own file, one JSON object per line with `id`, `title`, `body` and optional `tags`, `url` | required `--source` | set with `--license` |

For ATT&CK only live techniques and sub-techniques are kept: revoked and deprecated objects are skipped, and citation markers are stripped from descriptions. Use `jsonl` for corpora without a native loader, such as the OWASP MASTG.

Check each upstream license before you redistribute the resulting database. The labels above are what REDCELL stores on each entry, not legal advice.

## Commands

Download the file yourself, then point the CLI at it. Nothing is fetched over the network except embedding calls.

On a self-hosted install, change into the installation directory (`~/redcell` by default), copy each downloaded file into the `api` container, and run the command there:

```bash
cd ~/redcell
docker compose cp ~/Downloads/enterprise-attack.json api:/tmp/enterprise-attack.json
docker compose exec api rc knowledge ingest attack --file /tmp/enterprise-attack.json
docker compose cp ~/Downloads/checklist.json api:/tmp/checklist.json
docker compose exec api rc knowledge ingest wstg --file /tmp/checklist.json
docker compose cp ~/Downloads/asvs.flat.json api:/tmp/asvs.flat.json
docker compose exec api rc knowledge ingest asvs --file /tmp/asvs.flat.json
docker compose cp ~/Downloads/mastg.jsonl api:/tmp/mastg.jsonl
docker compose exec api rc knowledge ingest jsonl --file /tmp/mastg.jsonl --source owasp-mastg --license "CC BY-SA 4.0"
docker compose exec api rc knowledge stats
```

In a local uv checkout, use `uv run rc knowledge ...` against the file path instead:

```bash
uv run rc knowledge ingest attack --file enterprise-attack.json
uv run rc knowledge stats
```

Options: `--source` and `--license` override the defaults, `--limit N` ingests only the first N records (useful for a trial run), and `--no-embed` stores entries without embeddings.

## Embedding cost

Every new or changed entry is embedded with the embedding model of the default provider in Settings, using that provider's stored key. That costs tokens: the full ATT&CK enterprise bundle is several hundred techniques. Unchanged entries are never re-embedded. Entries whose embedding fails are still stored, and a later run retries them. Entries without an embedding are not returned by similarity retrieval, so run with `--no-embed` only when you plan to embed later.
