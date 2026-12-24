# Knowledge base

REDCELL keeps a knowledge base of reusable techniques and references, shared by all sessions. It is filled in three ways: runs save what they learned, you write entries on the Knowledge page, and you can import public standards from the command line.

## Learned from runs

When a run finishes, REDCELL makes one extra model call with the run's own model. The model reads the findings, the objective and how it was met, the plan and the steps the agents took, and returns up to six short lessons. Each lesson has a category (technique, pitfall, vulnerability or configuration) and tags such as the technology, the vulnerability class and the tool. A run that taught nothing reusable stores nothing.

A run that you stop, or that fails, does not save lessons. Neither does a run that used up its token budget, because the call would go over it. If the call fails, a warning is written to the worker log and the run is not affected.

### What is never stored

Lessons are shared across sessions, so they must not identify a client. The model is told to leave private details out, known hosts and secrets are hidden from the record it reads, and REDCELL then checks every lesson. A lesson is thrown away when it contains:

- a scope entry, a target, a recorded host or IP address, or the main part of its domain name
- the session name, the client, or a person, account or organisation recorded in the Intel panel
- a value from Loot, or anything that looks like a password, key, token, hash or flag
- any URL, email address, domain name or IP address, whether or not it belongs to the target
- text that reads as an instruction about scope, permission, the rules of engagement or the operator

Tags are checked the same way, and a tag that fails is dropped. The checks are strict on purpose, so a good lesson is sometimes lost. They cannot recognise every private detail, such as a product name that only one client uses, so look over the learned entries from time to time and delete what does not belong.

### Duplicates and confidence

A new lesson starts at 60% confidence. Entries you write start at 100%, so they rank above a lesson seen once.

Before a lesson is saved, REDCELL looks for an entry that already says the same thing: the same text, or an embedding with a cosine similarity of at least 0.9. When it finds one, it adds no new entry. The existing entry gains 10 points of confidence, up to 100%, and the session is added to its list. A session counts once for each entry, however many times it runs. Something that worked and something that did not are never treated as the same lesson.

### Switching it off

Turn off **Learn from runs** in Settings, under Execution. Entries that are already saved stay, and runs keep using them.

## How runs use the knowledge base

The orchestrator looks up entries for the objective, the kind of engagement and the technologies seen so far when a run starts. Each executor looks up entries for its own task. At most three entries are added each time, within a small size limit. Agents get them as reference notes that never change the scope or the rules of engagement.

Entries are matched by meaning when the run's provider, or the default provider in Settings, is OpenAI or OpenRouter with a key. Without an embedding, entries are matched by keywords and tags instead, and lessons are still saved.

The run chat shows a line such as "Used 3 knowledge entries". Open it to see the entries and follow a link to each one. The Knowledge page shows where every entry came from and can be filtered by origin.

## Importing standards

Corpus ingestion adds public security standards, so a run can lean on ATT&CK techniques and OWASP test cases without anyone typing them in. It is optional.

Each ingested entry records where it came from: a `source` label, the upstream `external_id` (for example `T1059.001` or `WSTG-INFO-01`), a `url` and a `license`. Entries are stored in the `reference` category and the text reads as `<id> <title>: <body>`, so retrieved snippets explain themselves.

Ingestion is idempotent. Entries are keyed on source and external id: a second run with the same file leaves rows untouched, and a newer upstream file only updates the entries whose text changed.

### Formats

| Format | Upstream file | Default source | License label |
| --- | --- | --- | --- |
| `attack` | `enterprise-attack.json`, the STIX bundle in the `mitre-attack/attack-stix-data` repository on GitHub | `mitre-attack` | MITRE ATT&CK Terms of Use |
| `wstg` | `checklists/checklist.json` in the `OWASP/wstg` repository | `owasp-wstg` | CC BY-SA 4.0 |
| `asvs` | the flat JSON export attached to the `OWASP/ASVS` repository releases | `owasp-asvs` | CC BY-SA 4.0 |
| `jsonl` | your own file, one JSON object per line with `id`, `title`, `body` and optional `tags`, `url` | required `--source` | set with `--license` |

For ATT&CK only live techniques and sub-techniques are kept: revoked and deprecated objects are skipped, and citation markers are stripped from descriptions. Use `jsonl` for corpora without a native loader, such as the OWASP MASTG.

Check each upstream license before you redistribute the resulting database. The labels above are what REDCELL stores on each entry, not legal advice.

### Commands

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

### Embedding cost

Every new or changed entry is embedded with the embedding model of the default provider in Settings, using that provider's stored key. That costs tokens: the full ATT&CK enterprise bundle is several hundred techniques. Unchanged entries are never re-embedded. Entries whose embedding fails are still stored, and a later run retries them. Entries without an embedding are matched by keywords and tags only, and the search box on the Knowledge page does not return them, so run with `--no-embed` only when you plan to embed later.
