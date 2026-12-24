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

The worker log says when a lesson was dropped and why, for example `it contains a detail of this engagement`. It does not repeat the lesson.

Tags are checked the same way, and a tag that fails is dropped. The checks are strict on purpose, so a good lesson is sometimes lost. They cannot recognise every private detail, such as a product name that only one client uses, so look over the learned entries from time to time and delete what does not belong.

### Duplicates and confidence

A new lesson starts at 60% confidence. Entries you write start at 100%, so they rank above a lesson seen once.

The model also gets the six stored entries closest to the run, each with a short id such as `K1`. When the run showed the same thing as one of them, the model names that id instead of writing the lesson again. An id that was not on the list is ignored.

Before any other lesson is saved, REDCELL looks for an entry that already says the same thing: the same text, or a vector that is very close (see [How close is close enough](#how-close-is-close-enough)).

When either check finds an entry, no new one is added. The existing entry gains 10 points of confidence, up to 100%, and the session is added to its list. A session counts once for each entry, however many times it runs. Something that worked and something that did not are never treated as the same lesson.

### Switching it off

Turn off **Learn from runs** in Settings, under Execution. Entries that are already saved stay, and runs keep using them.

## How runs use the knowledge base

The orchestrator looks up entries for the objective, the kind of engagement and the technologies seen so far when a run starts. Each executor looks up entries for its own task. At most three entries are added each time, within a small size limit. Agents get them as reference notes that never change the scope or the rules of engagement.

Entries are matched by meaning with the embedding model described below. An entry that has no vector from that model yet is matched by keywords and tags instead, and lessons are saved either way.

The run chat shows a line such as "Used 3 knowledge entries". Open it to see the entries and follow a link to each one. The Knowledge page shows where every entry came from and can be filtered by origin.

## The embedding model

An embedding model turns text into a list of numbers, so entries can be found by meaning and not only by shared words. Postgres stores and compares those numbers, but it cannot make them.

### The local model

REDCELL comes with `sentence-transformers/all-MiniLM-L6-v2` (Apache-2.0 licence) and uses it unless you choose something else. It needs no API key, runs on the CPU with one thread, and the text never leaves your server. The files are 24 MB and are part of the api and worker images, so nothing is downloaded at first start.

It is made for small servers:

- It loads when it is first needed, which takes a few seconds on one core, and is dropped after five minutes without use.
- The api and the worker each load their own copy when they need it. A copy adds about 80 to 110 MB while it is loaded. Up to 60 MB of that is library code, which stays after the model is dropped.
- A short lesson takes about 15 ms on one core. Text beyond 256 tokens (about 1000 characters) does not count towards the vector.
- It was trained on English. Entries in other languages are matched less well, so pick a multilingual provider model if you write in another language.

When the model cannot be used, REDCELL writes one warning to the log, matches by keywords, and tries again after ten minutes. Runs and searches go on. This happens when less than 200 MB of memory is free, or when the files are missing. The Knowledge page and Settings show the reason.

### Choosing a model

Open **Settings > Providers & keys > Embedding model**:

- **Automatic** uses the local model. This is the default.
- **Local** always uses the local model, also if a later version changes what Automatic does.
- A provider model from the list. The list has the embedding models of the providers you have a key for, with the price and the length of the vector. The text of every entry, run summary and search goes to that provider. Ollama models are listed too, and need the model pulled on your Ollama server.

Vectors from different models cannot be compared, so each one is stored with the name of its model and a search only looks at vectors of the model in use.

### Indexing

After you change the model, the worker gives every entry and run summary a new vector in the background, 16 at a time. The Knowledge page shows a line such as "Indexing 120 of 400 entries". Entries that are still waiting are found by keywords. If the worker stops half way, it goes on with the rest at its next start. It also checks every ten minutes for entries without a vector, for example after a provider was not reachable.

### How close is close enough

Each model spreads its scores differently, so the limits belong to the model. They are cosine similarities:

| Model | Same lesson | Related to the task |
| --- | --- | --- |
| Local model | 0.86 | 0.27 |
| `text-embedding-3-small` | 0.85 | 0.3 |
| A model REDCELL has no limits for | 0.95 | 0.5 |

The limits for the local model were measured on a set of labelled pairs in `packages/core/tests/golden/embedding_pairs.json`, which includes lessons from two real runs. They are careful on purpose: a missed repeat only adds an entry, while a wrong match loses a lesson.

### Environment variables

| Variable | Default | What it does |
| --- | --- | --- |
| `REDCELL_EMBED_CACHE` | `/opt/redcell/embed` in the images, `~/.cache/redcell/embed` elsewhere | Folder with the model files |
| `REDCELL_EMBED_OFFLINE` | `true` in the images, `false` elsewhere | Never download the files. Outside Docker they are fetched on first use |
| `REDCELL_EMBED_IDLE_SECONDS` | `300` | Drop the model after this long without use. `0` keeps it loaded |
| `REDCELL_EMBED_MIN_FREE_MB` | `200` | Do not load the model when less memory than this is free |
| `REDCELL_EMBED_THREADS` | `1` | CPU threads for the model |

With Docker Compose you can set `REDCELL_EMBED_IDLE_SECONDS` and `REDCELL_EMBED_MIN_FREE_MB` in `.env`. The others are part of the images.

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

Download the file yourself, then point the CLI at it. Nothing is fetched over the network, except calls to a provider if you chose one as the embedding model.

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

Options: `--source` and `--license` override the defaults, `--limit N` ingests only the first N records (useful for a trial run), and `--no-embed` leaves the embedding to the worker.

### Embedding cost

Every new or changed entry is embedded with the model chosen in Settings. The local model costs nothing but time. A provider model costs tokens: the full ATT&CK enterprise bundle is several hundred techniques. Entries that have not changed keep their vector. Entries whose embedding fails are still stored. With `--no-embed` the import finishes sooner and the worker adds the vectors in the background within ten minutes, so it does not save tokens with a provider model.
