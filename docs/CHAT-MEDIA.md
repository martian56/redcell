# Chat attachments and helper models

The session chat takes images, files and voice messages, and shows you what the agent finds: screenshots from its browser, images and files from the target, dumps it saved. The run's model stays in charge. When it cannot read something itself, a helper model reads it and passes on what it found.

## What each model can do

Every model in the catalog carries the modalities it takes in (text, image, file, audio, video) and gives back (text, image, audio).

- The catalog sync that runs every six hours (`scripts/sync_openrouter_catalog.py`, `scripts/sync_provider_catalog.py`) writes them to `packages/core/redcell_core/data/model_capabilities.json`: OpenRouter's `architecture.input_modalities` and `output_modalities`, and models.dev's `modalities` (its `pdf` counts as file).
- A model the sources say nothing about falls back to the family rules in `data/model_families.json` (Claude, GPT 5 and later, Gemini, Grok 4, Muse, Kimi K3, recent Qwen and a few more). When no rule matches either, the entry is marked `"unknown": true`: REDCELL treats it as text only but says so in Settings, and you can pick **Main model** for a task to send that content to it anyway.
- The same sync stores each model's context window and output limit (OpenRouter `context_length` and `top_provider.max_completion_tokens`, models.dev `limit`). `GET /api/v1/models/catalog` returns every model with its prices, context window and modalities, and the console shows them next to every model it lists, for example `$0.10 in, $0.50 out, 1M context`, or `price unknown` and `context unknown` when the sources do not say.
- OpenRouter prices (prompt and completion per million tokens, plus image and audio input where OpenRouter prices them) are synced to `data/openrouter_prices.json`; the direct providers' prices come from models.dev into `data/provider_prices.json`. Helper ranking and the fallback cost estimate both read these files. A model with no price ranks after every priced one.
- Models that are not chat models (speech to text, text to speech, image generation) never appear in the chat model pickers. The sync stores them in `data/specialists.json`: OpenRouter's from its full model list (`/api/v1/models?output_modalities=all`), with prices in the unit OpenRouter bills (per character, per second, per minute of audio, per token or per image) and, for speech, the voices and audio formats from `/api/v1/audio/speech/models`; the direct providers' from models.dev. `SPECIALISTS` in `redcell_core/model_caps.py` adds well known ones the sources leave out (OpenAI Whisper and TTS, for example). A direct provider's model is offered only when LiteLLM can call it.
- With an OpenRouter key, Read aloud and voice messages go through OpenRouter's `/audio/speech` and `/audio/transcriptions` endpoints. The voice is the first one the model publishes; a model with no published voice gets none, so its provider uses its default. Transcription cost comes from OpenRouter's reported `usage.cost`; speech cost from the synced price.
- `python scripts/sync_openrouter_catalog.py --offline` and `python scripts/sync_provider_catalog.py --offline` rebuild the capability file from the models already in the catalog without fetching anything.

## Helper models

There is one helper per kind of content:

| Task | Used for |
| --- | --- |
| Images (`see_image`) | Screenshots and pictures the operator attaches |
| Documents and PDFs (`read_file`) | PDFs the main model cannot read |
| Voice and audio (`hear_audio`) | Voice messages and audio files |
| Video (`watch_video`) | Video files |
| Read aloud (`speak`) | The Read aloud button on assistant messages |
| Image generation (`draw`) | Resolved and reported, not used in the chat yet |

For each task REDCELL picks, in order:

1. The model you chose in **Settings > Providers & keys > Helper models**, when its provider has a key, or **Main model** to always send that content to the run's own model.
2. The run's own model, when it handles that content itself. Nothing extra is called; the image, PDF or video goes to it directly.
3. Your default model from Settings, when it can do it, has a key and is not the run's own model.
4. Otherwise a catalog model that can do it, from a provider you have a key for: the main model's provider first, then the cheapest by the catalog prices.

The reason shown in Settings names the rule that picked the model ("your default model" or "the cheapest capable model on OpenRouter").

When nothing can do a task, the chat says so and names the providers whose key would enable it. The voice message button is turned off, with that reason in its tooltip, when no model can transcribe audio. `GET /api/v1/capabilities/helpers` (optionally `?runId=` or `?provider=&model=`) returns the choice, the effective model and the reason for every task.

Which keys enable what, with the built in catalog:

- **OpenAI**: images and PDFs (GPT 5 and later), voice (gpt-4o-mini-transcribe, gpt-4o-transcribe, whisper-1), read aloud (gpt-4o-mini-tts, tts-1), image generation (gpt-image-1).
- **Anthropic**: images and PDFs.
- **Google Gemini**: images, PDFs, voice and audio, video, read aloud (gemini-3.8-flash-lite-tts).
- **Groq**: voice (whisper-large-v3-turbo, whisper-large-v3), read aloud.
- **Mistral**: voice (voxtral-mini-latest), read aloud.
- **Together**: voice (whisper-large-v3). **Alibaba Qwen**: read aloud. **xAI**: images (Grok 4), image generation.
- **OpenRouter**: whatever the synced modalities say for each model.

Helper calls are booked to the run like any other model call, so they show in the run's tokens and cost.

## Attachments from you

Use **Add image or file** in the composer's + menu, paste, or drop files on the chat. Each file uploads as soon as you add it to `POST /api/v1/sessions/{id}/attachments`, which checks its size against the limit for its kind and takes its type from its bytes, not from what the browser said. The limits are set in the environment:

| Setting | Default |
| --- | --- |
| `REDCELL_ATTACHMENT_IMAGE_MAX_MB` | 10 |
| `REDCELL_ATTACHMENT_FILE_MAX_MB` | 25 |
| `REDCELL_ATTACHMENT_AUDIO_MAX_MB` | 25 |
| `REDCELL_ATTACHMENT_VIDEO_MAX_MB` | 25 |

When the message reaches the orchestrator (in planning and in a run):

- An image goes to the main model with the message when it accepts images. Otherwise the image helper writes a faithful description plus the text in the image, and that reading goes in as the main model's view of your attachment, naming the model that read it. The main model is told to answer normally and to mention the helper only when the reading is unclear or the question needs exact detail.
- A PDF works the same way with the documents helper. Text files and Word documents are read locally.
- Audio is transcribed; video goes to the main model or the video helper.
- Files are also copied into the run's container at `/root/assessment/<name>` so tools can use them.
- A helper's reading is kept on the message (shown under it as "Read by ..."), so it is paid for once.

Only the newest three images or files are sent to the model again on later steps; older ones are named in a short note. Saved transcripts hold references, never the file bytes.

## Voice messages

The microphone button records with the browser's MediaRecorder: click to start and again to send, or hold it and let go to send. The bar above the input shows the elapsed time, Cancel and Send. Recordings stop at ten minutes. The recording is converted to 16 kHz WAV in the browser when it can be, uploaded, transcribed by the voice helper (`POST /api/v1/runs/{id}/chat/transcribe`), and sent as your message with the recording above it. If transcription fails, the recording is kept and you can try again or discard it. The button is hidden when the browser cannot record or the page is not served over HTTPS (or localhost).

## What the agent shows you

The orchestrator and executors have a `show_to_operator` tool. It takes a browser or device screenshot key, a saved file's id or name, or a path in the container (saved first), and posts the files to the chat with a caption. Images show as pictures you can open in a viewer with fit, actual size and download; anything else shows as a row you can download. Image evidence on findings opens in the same viewer.

## Safety

- Only bytes that sniff as PNG, JPEG, GIF or WebP are shown as images, and only plain audio and video formats play inline. `GET /files/{id}/view` and `/thumb` refuse anything else.
- SVG, HTML and every other type are served from `GET /files/{id}` as downloads with `Content-Disposition: attachment`, and risky types as `application/octet-stream`.
- Every file response carries `X-Content-Type-Options: nosniff` and `Content-Security-Policy: default-src 'none'; sandbox`.
- Thumbnails are re-encoded server side with Pillow (already a dependency through reportlab), with a pixel limit against decompression bombs.
- A message's attachments are rebuilt from the session's file rows when it is sent, so a client cannot point at another session's files or supply a helper reading of its own.
- Markdown images in assistant text only render when they point at an attachment of the same message (`![caption](attachment:<file id>)`). Any other image URL shows as text and is never fetched, so a reply cannot carry a tracking pixel or leak data through an image URL.
- Your attachments are operator supplied, so their contents and helper readings reach the model as your material, labelled with the model that read them. Output captured from targets (tool results) keeps the untrusted data markers.
- Inline images are served with a `Cross-Origin-Resource-Policy` that follows the deployment: `same-origin` when the console is served from the API's origin, `same-site` when every origin in `REDCELL_CORS_ORIGINS` shares the API's site (local development on two ports), and `cross-origin` only when one of them is on another site.
- An agent shows a file in the chat once per run; showing it again returns a note that it is already there.
