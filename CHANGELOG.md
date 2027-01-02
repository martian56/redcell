# Changelog

All notable changes to REDCELL are documented here. This file is compiled from
GitHub releases.

## [0.24.0] - 2027-01-02

This release fixes five security reports. Update when you can.

**Before you update**
- From 0.23.0, updating with the Update button, or in a shell with `git pull`, `docker compose pull` and `docker compose up -d`, needs nothing else. Four database migrations run on start.
- From 0.22.2 or older, if the Update button shows "Refresh the install files" as skipped, if you pinned a version or checked out a tag, or if you start the stack with extra compose files, follow `docs/UPDATING.md`.
- Supervised mode now asks before a command that a delegated agent wants to run, not only before the orchestrator's own calls. Expect more approval cards than before. "Approve all of this kind for this run" settles a whole kind at once.
- A Metasploit module has to be given by its full path, and an option value that contains `;` is refused.
- `REDCELL_CORS_ORIGINS=*` does not apply to live connections. They are accepted from the console's own address and from the origins you list by name.

**Security**
- Device input sent from the console is checked and passed to adb as plain arguments, so text or a key name can no longer run commands on an attached mobile host (#1591, GHSA-ppx6-h7wj-gqmr)
- The mobile tool applies the destructive-command and engagement mode checks to device shell commands and quotes its launch and input values (#1590, GHSA-mmgq-gcgc-43vg)
- The scope check reads its verdict strictly. A refusal that happens to contain the word ALLOW no longer lets a command through (#1590, GHSA-2c6m-mg28-hg3g)
- Values passed to the Metasploit tools are validated and quoted, so one tool call cannot run extra console or shell commands (#1589, GHSA-j4wr-8f95-gw4g)
- Live connections are accepted only from the console's own origins (#1592, GHSA-6p49-36gx-999m)
- Interception covers tool calls made by delegated agents, and a call nobody answers is denied (#1514). A rule or evidence entry is matched to its session, and the server records who decided (#1584)
- Excluded hosts are blocked in the agent browser at request level, also when traffic goes through a proxy (#861, #873)

**Chat**
- A message sent while a reply is in progress waits in a queue above the input. The queue can be collapsed, a queued message can be removed or sent now, and the send button stops the reply in progress. On a live run it stops the current step and the run carries on (#1602)
- The working indicator is the logo mark, in six motions (#1601)
- The full tool call is shown before it is approved, and the approval state shows in the chat (#826, #863)
- Chat messages from earlier days show their time, new replies are announced to screen readers, and typing no longer redraws the whole thread (#1283, #1273, #1344)

**Runs**
- Sessions have an exclusions setting that the planner fills in and the run enforces (#822, #857)
- A run that breaks while loading or loses its worker is marked failed, one worker owns a run at a time, and a stopped run gets a closing message (#678, #862, #675)
- Operator messages and agent reports are kept until they are used (#703)
- Post-exploitation starts when a shell is caught, not when a listener opens, and a listener that fails to start is reported as an error (#697, #1445)
- Footholds on Windows work through cmd.exe and PowerShell (#1479)
- A dropped SSH connection is reconnected, a dead OpenVPN tunnel is noticed, and WireGuard routing rules are removed on stop (#836, #841, #844)
- nmap: IPv6 targets, hosts that ran out of time, script results and TLS services are reported correctly (#1349, #1253, #1383, #1366)
- nuclei: the request and response of a match are kept as evidence (#1382). A failed subfinder run is an error, and requests to one host are spaced out (#1254, #1252)
- Different weaknesses on one host stay separate findings, and new ports and tech are merged into a host already recorded (#686, #683)
- Mobile: screenshots and file pulls fail clearly when adb errors (#1580). Helper models set by hand are used over the main model (#1581)
- Attachments: UTF-16 text and Word files are read correctly (#1355, #1376, #1343)
- A retest reads its verdict more strictly and knows the session it belongs to (#1453)

**Reports**
- PDF: Unicode text prints correctly, long evidence stays whole and in its box, open ports are listed per host, and a wide logo fits the cover (#1338, #1231, #1237, #1475)
- Sections the model leaves out are filled in, the most severe findings go to the model first, and each session type has its own fallback overview (#1249, #1233, #1279)
- SARIF: fixed and accepted findings are marked, and a shared rule takes the highest level of its findings (#1239, #1238)
- Open shells and listeners are listed as left on the target (#700)
- Deleting a report deletes its files (#658)

**Interface**
- Findings can be managed by the operator: sorted by severity, exported as CSV, moved through with the arrow keys, and linked to their run, CWE and references (#846, #1340, #1361, #1303, #1295, #1359, #1341)
- Sessions page: search and sort (#1339, #1364). Reports page: delete (#1362)
- Panels: copy buttons in Intel and Traffic, a status filter in Traffic, a text filter in Loot, "Show earlier" in Activity, "Save output" in the terminal (#1357, #1456, #1304, #1287, #1365, #1305)
- Live chat, activity and terminals reconnect and load what was missed, and a notice shows when live updates fall back (#699, #1406)
- Panel filters are kept in the address (#702)
- A failed action says so, a failed sign in says why, and an expired login goes to the login screen (#664, #656, #659)
- Deleting saved items or merging findings asks first (#674). A session with a run in progress, or a server or proxy still in use, cannot be deleted (#866, #865)
- Keyboard and screen readers: rows work from the keyboard, focus is kept inside the command palette and the drawer, and many buttons and fields have proper names (#677, #831)
- Phones: 44 px tap areas, tables shown as cards, Pause and Stop stay on screen, dialogs scroll in one area, the run status is shown (#854, #816, #805, #810, #1412)

**Install and updates**
- `REDCELL_VERSION` pins the images (#819)
- The example env file is safe to copy, the dev admin password is refused in production, and the settings documented for `.env` reach the containers (#687, #689)
- The installer states the disk space a server needs and checks it (#698)
- A saved provider key that can no longer be read is explained in the planner, in live runs and in Settings (#815, #872)

**Project**
- Model catalog refreshed. Docker base images updated.
- More than 50 new test files from contributors.

Thanks to @omarkhan2217, @rickyjohndeluna-sys, @KasenDing, @kamalbuilds, @Arbab1308, @TuanChill, @saurabhbhoir456, @Soham1660, @drdixit, @Sumit95233, @Gwsq, @SujailXD, @jayanth478, @sar-kaar, @adityajoshi18vk-art, @Torch4084, @saswatdutta1310, @lschiaffino, @devkappiushon, @yowanda, @weiyijie24, @webdryk, @therajchhetri, @sanika-kulkarni, @rxmna8502, @qwist1233-cpu, @peakaton, @otavioturatti, @neuropathogens, @moulik-byte, @marcusvinicius-io, @ksrinivasarao2012, @juliosuas, @fasyaziyan, @farhan9545, @dj20014920, @diversfn, @blueNinja00, @bh00t, @bfrontend, @battlecodex, @YashYS04, @VoxDroid, @SushilB2402, @SplexArtss, @Param-10, @MengW9, @MarcoBraanco, @KDrop25, @Harsh-Codes-77, @GrampHoang, @Fernando-Roque-Original, @Dhanu2007-G, @CandiceLuo123 and @AndrewDisco for the pull requests.

## [0.23.0] - 2026-12-29

This release fixes five security reports. Update when you can.

**Before you update**
- Updating with the Update button on 0.22.2, or in a shell with `git pull` and `docker compose up -d`, needs nothing else. If you start the stack with extra compose files, use the same ones here, as `docs/UPDATING.md` describes.
- If the Update button shows "Refresh the install files" as skipped, the checkout has local changes that block the pull. The update then stops at the migration step and the running version keeps working. Fix the checkout and update in a shell; `docs/UPDATING.md` has the steps.
- The Update button on 0.22.1 or older does not refresh the install files, so the new version stops at the migration step and tells you to update in a shell in the checkout. The running version keeps working until you do. See `docs/UPDATING.md`.
- Behind a CDN such as Cloudflare, set `TRUSTED_PROXIES` in `.env` to the CDN's address ranges. See `docs/DEPLOY.md`.

**Security**
- The database password is generated per install instead of shipping a default, and an existing install has its password changed in place on start. A production start refuses a missing or default database password (#802)
- A code session can no longer use the root folder, a system folder, a home folder or a folder that holds a Docker socket as its source (#802)
- Redis has a generated password, and a production start refuses a Redis address without one (#803)
- What the operator sends to a run (answers, messages to a running agent, approve or deny on a held command) is signed by the API, and the engine ignores anything unsigned. Code inside the tool container can no longer approve its own request to leave read-only mode (#803)
- A target range has to sit completely inside the scope. `10.0.0.0/8` no longer passes a scope of `10.0.0.0/25`, in the scan tools and in free-form commands, and an address written as a single integer is checked too (#800)
- In proxy mode the visitor's address is taken only from trusted proxies, so one visitor can no longer use up the sign-in limit for everyone (#801)

**Runs**
- A failed scan is reported as an error instead of a clean target (#693)
- The run timer counts only active time (#795)
- A continued run is told about settings edited since it last ran, and follows the run instruction instead of the run name (#651, #650)
- The planner keeps settings the operator edits during its turn, stays off model providers that are not set up, and reads more ways of excluding a host (#773, #648, #782)
- Reports and retests are booked on the run they belong to (#769)
- OpenVPN applies the DNS servers the server pushes (#786)
- Mobile: Frida and Objection commands updated, with a time limit so a stalled start cannot hang (#787, #798). The mobile image is built on the current Kali image and shown on the Updates page (#796)

**Interface**
- Every button shows a press, and Save shows a working state (#781)
- The Knowledge lists are paged with a count, and an engagement summary opens in full (#745)
- A maximized panel is kept in the address and restored with Escape (#653)
- A refused chat message goes back to the session it was sent from (#649)
- A saved VPN test is shown as a past result, not a live connection (#791)
- Tooltips stay inside the window and no longer open on tap or click (#775, #783)
- Phones: Notifications in the menu and in search, the findings filter on its own line, a tapped finding scrolls into view, long values wrap on the proxy, VPN and server pages, larger tap areas for switches, panel buttons and the dialog close button, toasts above the bottom navigation, the drawer scrolls in landscape, badges stay on one line (#793, #794, #790, #789, #778, #774, #770, #771, #785, #784, #777, #779, #776)
- The layout of a session dropped for age keeps saving (#772)

**Project**
- `AGENTS.md` and `CLAUDE.md` tell coding agents how to contribute (#799, #804)
- Model catalog refreshed (#736, #752, #788). Docker base images updated (#709)

Thanks to @anagnorisis2peripeteia and @dreamer1eh for the security reports, and to @neuropathogens, @drdixit, @fasyaziyan, @KasenDing, @shreyanshverma7, @kamalbuilds, @imanhaikal, @VSK-18, @Pooria82, @NISTALTALSON, @MikeFTV and @Malekabokhatwa for the pull requests.

## [0.22.2] - 2026-12-27

- The Update button now refreshes the install files and restarts every service whose definition changed. Before, it only pulled the api, worker and web images, so a change in `docker-compose.yml` never arrived. If the checkout cannot be refreshed the step shows as Skipped and the update carries on. Installs on 0.22.1 or older get this from the update after this one: run `git pull && docker compose up -d` once in the checkout to pick up the storage fix from 0.22.1. If you start the stack with an extra compose file, set `COMPOSE_FILE` in `.env` first as described in `docs/UPDATING.md`, or the worker comes back without it (#744)
- Pages outside the session console say when a load failed and offer a retry, instead of showing an empty list or "not found" (#741)
- Lessons from runs are checked more strictly for captured passwords and values, also in their escaped form inside JSON, and an ordinary sentence with a colon is no longer rejected (#742)

Thanks to @omarkhan2217 for the pull requests.

## [0.22.1] - 2026-12-27

- Object storage no longer reserves 1 GB of disk for every volume file. A server with a few megabytes of stored files was losing 7 to 18 GB to empty reserved space. The space already reserved is given back the first time the storage container starts after the update (#739)

## [0.22.0] - 2026-12-27

- The new session page greets you with the logo mark, which draws itself, and a heading above the input. Both fade out on the first message, and the input says what to type (#737)
- Wider model lists, and any model id can be typed where a model is chosen (#717)
- Runs are named from their instruction instead of Full assessment, and Recent runs shows the session name first (#731)
- Notifications are reachable on short screens, shorter, and open what they are about (#705)
- Hosts you exclude are kept out of the planning footprinting, whether you write them in the chat, the rules of engagement or the brief (#732)
- Deleting a session deletes its files and reports with it (#730). A removed attachment is deleted, and only the files that were sent are staged (#729)
- Files, playbooks, priority and a sent message stay in the session they belong to (#708, #719)
- Code and mobile reviews get the rules of engagement and the uploaded files (#721)
- A keyless provider uses its saved address everywhere, so a run on a second provider no longer goes to the default provider's endpoint (#704)
- The API retries Redis in live mode and reports the in-memory fallback as unhealthy (#728)
- Each request is committed before its response is sent (#652)
- The VPN restores DNS before it reconnects (#724). The pivot cleanup no longer matches its own shell (#726)
- An interception rule whose regex does not compile is refused, and the refused rule stays in the form (#727, #707)
- Reports drop an unset client from the cover and Contents from its own list (#725)
- Terminal output is shown exactly as the shell sent it (#681). A microphone request that is no longer wanted is dropped (#684)
- Pull to refresh reloads the app, so a new version is picked up on a phone (#646)
- The catalog lists the newest dated snapshot of a model when the rolling id is older (#647)
- Updating keeps the worker's override files (#722), gives an admin password command that works after an update (#682), and passes the attachment size limits to the containers (#685)
- CI runs the database migrations on an empty Postgres (#692)
- Docs: new FAQ and support guide (#723, #718), README shows the contributors and points to the good first issue and help wanted labels (#715, #701)
- Dependencies updated, including TypeScript 7 (#710, #711, #712, #713). Model catalog refreshed (#706, #720)

Thanks to @Aarpit688, @Arbab1308, @kamalbuilds, @lazyboy1234, @lucifer-135, @MikeFTV, @nabeelbaghoor, @Torch4084 and @zaiduuxd for their pull requests.

## [0.21.0] - 2026-12-25

- Plugins: import a set of playbooks from a GitHub repository or a zip, pinned to a commit, with preview, update and removal on the new Plugins tab of the Playbooks page. Plugin layouts of other tools and marketplace lists are read too, and one plugin can be chosen from a marketplace. An optional GitHub token raises the download limit (#626, #631)
- The redcell-skills plugin is installed on first start. If the download fails the start carries on and the next start tries again. Set `REDCELL_DEFAULT_PLUGINS` to change or switch it off (#627)
- Playbooks of up to 1 MB. A long playbook shows its sections and an executor reads the ones it needs (#631)
- The knowledge base is now filled by runs: a finished run saves what it learned, confirms lessons that were already known, and the chat shows which entries a run used. Lessons are checked for private details and for instructions before they are saved. The Knowledge page shows where each entry came from, and learning from runs can be switched off in Settings (#629, #634)
- A local embedding model ships in the API and worker images, so the knowledge base works without an embeddings provider and on small servers. Settings offer Automatic, Local or a provider model, and stored knowledge is indexed again in the background when the choice changes (#630, #634)
- Context meter in the chat: how much of the model's context window the run uses, from the provider's own token counts (#635)
- Automatic compaction when a run nears the limit (80% by default, adjustable in Settings) and `/compact` on request. Old tool output is shortened first; then the conversation is replaced by a summary plus the scope, plan, findings, hosts and loot rebuilt from the database, so key context is kept. Compactions show in the chat and the Activity panel (#635)
- Per-agent usage: context, input and output tokens, cost and compactions for every agent, with run totals (#635)
- Agents panel: list and graph views, agents grouped by status and laid out in delegation rounds, and a live view of one agent's steps, events and findings. The Context panel shows an agent's objective, outcome and timing (#632, #635)
- Each session keeps its own panel layout. A new session starts with the chat, and the default layout is the chat beside one group of tabs led by Activity (#641)
- The Activity panel groups rows by agent and gives the text more room in a narrow panel (#635)
- A run cut short by a budget limit shows as stopped, with the reason in the chat and the report (#616)
- A malformed tool call goes back to the model instead of failing the run (#621)
- Cut tool output is marked and the full text is saved for the agent (#618). The full objective result and its line breaks are kept in the chat (#617)
- More ways of asking for no exploitation are recognised (#620)
- Scope entries written as host:port match the host (#613)
- Target cleanup counts only 404 and 410 as removed (#545). Only the newest upload of each file name is staged (#605)
- Pause, resume and stop are refused for runs in the wrong state (#622). Retest all sends one notification (#623)
- Knowledge searches use the stored provider key and report failures (#615)
- SARIF locations have a clean file path and line region (#614)
- Placeholder values are refused in planner settings (#612)
- A time ahead of the local clock shows as just now (#628)
- Docs: UPDATING, HARDENING, ARCHITECTURE and the API README brought up to date (#609), new guides for plugins, the knowledge base and context management
- Model catalog refreshed (#493, #611, #619, #625, #633, #640)

## [0.20.0] - 2026-12-21

- New Updates page: installed and latest version, release notes for every release you are behind, checks before updating (runs in progress, free disk space, database migrations), update from the console with step progress, update history, the Kali image version, and the manual commands for installs that cannot update themselves. A notification is sent when a new release is found (#487)
- The update from the console now runs database migrations as their own step and reports an update it could not fully confirm as not confirmed (#487)
- A run that is waiting for your answer shows Waiting for you in the session header, the Recent runs sidebar and the sessions list, with a notification that opens the question. Stopping a run ends the wait straight away (#489)
- On a phone the console keeps the phone layout when the phone is turned sideways, and the unsent chat message survives the rotation (#491)
- Read aloud keeps playing through a rotation or a panel switch. New speaking speed from 0.75x to 2x and an option to read new replies aloud as they arrive, both saved in the browser (#491)
- The chat shows a loading state instead of empty runs while its history loads (#491)
- The helper models request no longer holds up the rest of the API. It went from about 3 seconds to under 100 ms, and the model catalog request is faster too (#490)
- Model catalog refreshed (#486)

## [0.19.2] - 2026-12-20

- On a phone the session page no longer scrolls as a whole, so the chat input stays above the bottom nav and each panel has a single scroll (#484)
- A session opens on the Chat panel on a phone unless the URL names a tab. Chat is the first tab in the phone tab strip and the active tab is kept in view (#484)
- Model catalog refreshed (#482, #483)

## [0.19.1] - 2026-12-20

- A new run starts on the session's model, then the model of the session's latest run, then the Settings default. The New run dialog preselects it and the API applies the same order when no model is sent (#475)
- A finding's severity follows its CVSS score. A valid CVSS 3.0 or 3.1 vector sets the score, and the agent is told when its label or score was adjusted (#477)
- Repeated findings of the same weakness in the same place are merged into one, keeping the stronger rating and adding the new evidence. Agents see the ids of recorded findings and can update one by id (#478)
- Runs track what they place on a target, remove it when the run ends and list anything still there in chat and in the report. Later runs are told which leftovers came from the engagement (#479)
- Leaving the Browser panel no longer logs a console error, and a browser that is still starting is not left with an unused screen connection (#476)

## [0.19.0] - 2026-12-20

- VPN profiles: upload an OpenVPN `.ovpn` or a WireGuard `.conf` and attach it to a session, for labs such as HackTheBox and TryHackMe. The tunnel runs inside the session's Kali container, reverse shells use the tunnel address, and a session uses a VPN or an egress proxy, never both. The Kali image is now 1.3.0 (#466)
- A new session is planned in its own chat. The first message opens a draft session, the planner does light footprinting, proposes the settings as a card and waits for you to start the run. The old planner screen is gone, and session settings have their own panel (#467)
- Images, files and voice in chat. The run's model stays in charge and hands content it cannot read to a helper model, set per content type in Settings or picked automatically. Agents can show screenshots and found files in the chat, and assistant messages can be read aloud (#468)
- Model data for every provider now includes input and output types, context window and prices, shown wherever a model is listed or picked. Speech, transcription and image models from OpenRouter and the direct providers are synced too (#468)
- A run with one stated objective, such as capturing a flag, ends when the objective is met and puts the result first in chat. Full assessments are unchanged (#472)
- The planner no longer offers to start a run before the session has what it needs, and the settings card says what is missing (#472)
- Recent runs in the sidebar replace Active runs: the latest runs across all sessions, live ones first, each opening its session on that run (#465)
- Tabs, filters and selections live in the URL, so they survive a refresh and can be shared as links. An earlier run can be opened while another run is live (#469)
- Terminal input stays in order when typing fast (#464)
- Dependency and GitHub Actions updates (#459, #460, #461, #462, #463)

## [0.18.0] - 2026-12-19

- Slash commands in the run chat: type `/` to pick a playbook or a command. An attached playbook is sent with the message and loaded on the orchestrator's next delegation (#449)
- A panel can be opened in its own browser window, for a second monitor, and docks back where it was when that window closes (#450)
- Every panel group has a maximize button; Escape or the same button restores the layout (#448)
- Terminal output is stored in the database as well as the live buffer, so shell history survives a cache restart (#444)
- The Terminals panel shows closed shells as closed, lists them last and no longer sends them input (#447)
- Console tabs on the same session keep their layout in step instead of overwriting each other (#446)
- The model catalog sync runs only in the main repository, not in forks (#443)

## [0.17.2] - 2026-12-19

- After a worker restart, reverse shells and listeners that died with the old process are marked closed, so runs and the panels no longer offer them, and the API refuses input to a closed reverse shell (#435)
- Executors are told the id of a reverse shell they caught, in the result of the tool call that caught it, and a new `list_shells` tool lists the live shells of the session (#436)
- A run that fails because the model provider refused the request says so in Chat in plain words, Activity leads with the provider's reason, and refused keys or blocked accounts are not retried (#439)
- Reloading the app while the API is unreachable no longer signs you out; only a rejected session does (#441)

## [0.17.1] - 2026-12-19

- One-line install for self-hosting: `curl -fsSL https://raw.githubusercontent.com/martian56/redcell/main/install.sh | bash`. The deploy script can also be answered through the environment and prints the admin password when it finishes (#428)
- `shell_exec` keeps its output on interactive reverse shells that echo the command (#430)
- A command that names the callback address of a listener the run opened is no longer refused as out of scope (#430)
- The caught-shell event includes the shell id (#430)

## [0.17.0] - 2026-12-19

- Engagement modes: "read-only" or "no exploitation" in the run instruction or rules of engagement holds the run to that limit at the tool gate; blocked actions are logged and only the operator can lift the limit (#415, #422)
- The orchestrator checks the engine's own record before reporting what happened, and every finished run ends with a summary in the chat (#415)
- Agent browser: response status and headers, cookie flags, storage, script evaluation and a request log (#416)
- Metasploit: an exploit can hand its session to a REDCELL listener, a payload helper builds payloads wired to it, and Metasploit now ships in the default Kali image (#420, #425)
- Kinds are built from named, shared prompt sections, so a new kind is one short descriptor (#417)
- Host detail view, and filters for the proxy and attack surface panels (#423)
- The proxy log records the real requests a command made instead of the shell line (#422)
- One command brings up the whole stack for contributors: `docker compose -f docker-compose.dev.yml up` (#414)
- README demo recording and new screenshots (#424)
- Fixes: chat reply tasks are settled before shutdown, and the Findings page says when it is loading (#413, #426)
- Kali image 1.2.0

## [0.16.0] - 2026-12-19

- The orchestrator is in the chat: it answers operator messages during a run, reports at milestones, and replies after a run from its own saved conversation (#397)
- An orchestrator-owned task plan, shown in a new Plan panel, that carries into the next run of the session; the step ceiling is now 100 (#402, #409)
- Executors get a per-task step budget, a closing report when they run out of steps, a longer handoff and an engine-built record of the commands they ran (#403)
- Playbooks: ten built-in technique playbooks loaded into matching executors, an API and a Playbooks screen to browse, edit, add and turn them off (#392, #403, #405, #407, #409)
- One continuous chat per session with a divider per run, a run switcher in the header, and a guard against starting a second run while one is live (#396, #409)
- Model failover inside a run, and optional rotation of executors across the configured models (#386, #406)
- Panels open on their own when the agent starts using them: browser, terminals, device, findings, plan (#408, #409)
- A decision record for every agent step, linked to the findings it produced (#387)
- Knowledge store ingest for ATT&CK, WSTG and ASVS (#388)
- Reports: CVSS vector, references, evidence images, stable SARIF rule ids and export counts (#389, #391, #393)
- Model lists and prices for every direct provider are synced automatically (#394)
- New logo, a rebuilt login page, a slimmer session header and a custom icon set (#385, #409)
- Fixes: finished runs record their elapsed time, agents are closed out when a run ends (#400, #405)
- The engine's runner is split into focused modules (#395)

## [0.15.0] - 2026-12-18

- Secret-scanning tool for code-review engagements, recording CWE-798 hits (#376)
- Structured OSINT subdomain wrapper (subfinder) that feeds the attack surface (#382)
- Nuclei template/tag selection per scan, with the firing template recorded (#377)
- Ground finding CWE citations against the catalog in reports (#374)
- Persist the run_command rationale as a thought event (#373)
- Normalize loopback aliases and scheme when deduping findings (#372)
- Optional structured JSON logging with an env-driven level (#375)
- One-command dev bootstrap script and README screenshots (#381, #378)
- Integration tests for the orchestrator plan/act loop (#379)

## [0.14.0] - 2026-12-18

- Redesign the run chat as a Codex/Claude-style window with live orchestrator status, a context (+) menu, and a shared composer with the planner (#362, #366)
- Engine safety: nonce-frame untrusted tool output against prompt injection and enforce the run token budget (#363)
- Ship SMB/RPC/LDAP/Redis enumeration tooling in the execution image (#367)
- Tell the executor which tools are installed so it stops probing or reimplementing them (#369)
- Broaden the OpenRouter catalog sync to track many more models, 80 to 156 (#368)
- Add an honest feature comparison vs the common alternatives (#370)
- Fix the chat attachment crash, sqlite3 scope false-positive, heredoc destructive false-positive, re-fetch output dedupe, and duplicate-finding merge (#354, #355, #356, #357, #358)
- Surface agent reasoning as live THINK events, code-split the web bundle, and make long reasoning rows collapsible (#359, #360, #361)

## [0.13.3] - 2026-12-02

- Escape HTML in PDF evidence (#325)
- Enforce LF line endings via gitattributes (#323)
- Model catalog sync (#322)

## [0.13.2] - 2026-11-30

- Dependency, Docker image and GitHub Actions updates (#268, #269, #270, #289, #318)

## [0.13.1] - 2026-11-30

- Auto-sync OpenRouter models and deploy the pgvector fix (#317)

## [0.13.0] - 2026-11-29

- Noise governor for request pacing (#257)
- Coverage tracking for tested vs untested assets (#258)
- Interception gate for human-in-the-loop tool approval (#259)
- Retest loop and community docs (#260)
- Evidence proxy with traffic capture and finding binding (#261)
- Enhanced chat with file uploads and broader scope (#262)
- Engagement memory with pgvector RAG (#263)
- Terminal/output persistence, agent file save-load, and UX fixes (#265)
- Add star history chart to README (#246); remove em-dashes from UI and docs (#256); add Dependabot config (#267)

## [0.12.19] - 2026-11-12

- Maintenance release (container image refresh)

## [0.12.18] - 2026-11-12

- Maintenance release (container image refresh)

## [0.12.17] - 2026-10-06

- Fix web healthcheck failing on IPv6-first hosts (#239)

## [0.12.16] - 2026-10-06

- Swap object storage from MinIO to SeaweedFS (#237)

## [0.12.15] - 2026-09-18

- Security hardening: SSH host-key pinning, proxy headers, scope enforcement, health/docs endpoints (#235)

## [0.12.14] - 2026-09-16

- Custom tooltips replacing native title attributes (#233)

## [0.12.13] - 2026-09-16

- Robust redroid boot detection and stale mobile image refresh (#231)

## [0.12.12] - 2026-09-16

- Actively auto-update the PWA so the UI stays current after deploys (#229)

## [0.12.11] - 2026-09-16

- Device panel always present for mobile sessions (#227)

## [0.12.10] - 2026-09-16

- Live Device panel and agent control in local-first dynamic mobile (#225)

## [0.12.9] - 2026-09-16

- Deploy hardening: healthchecks, restart policy, real `/health` and version endpoint (#215)
- Kind-aware console workspace with per-kind panels (#216)
- Files panel: list, download, upload, delete session files (#217)
- OSINT intel entities and Intel panel (#218)
- Kind-aware reports, `report_failed` notification, live notify push (#219)
- Chaining: share engagement state with executors, reuse credentials (#220)
- Panel filters and session edit/archive/delete (#221)
- Extract structured toolset handlers from runner.py (#222)
- Match filter control heights in Findings/Loot panels (#223)

## [0.12.1] - 2026-09-16

- Use custom dropdowns on the New Session page (#212)
- Local-first dynamic mobile: run the device on the deployment host (#213)

## [0.12.0] - 2026-09-16

- Redroid device-host backend for dynamic mobile (#207)
- Agent ADB and Frida tools for dynamic mobile (#208)
- Wire the mobile kind to an optional device host (#209)
- Live Android screen panel for dynamic mobile (#210)

## [0.11.0] - 2026-09-16

- Host capability probe for environment self-awareness (#204)
- Multiple servers per session with execution, mobile, and pivot roles (#205)

## [0.10.0] - 2026-09-16

- Run commands on a caught reverse shell (real post-exploitation) (#200)
- Enforce scope on run_command and msf (#201)
- No silent simulated-output fallback on backend failure (#202)

## [0.9.0] - 2026-09-16

- Split runner.py into focused run/ modules (#175)
- Add the redcell-mobile execution image (#180)
- Make mobile a working static-analysis kind (backend) (#181)
- Mobile session upload flow and Settings image field (#182)

## [0.8.0] - 2026-09-16

- Deepen agent tradecraft: analysis, manual testing, vulnerability chaining (#173)

## [0.7.0] - 2026-09-16

- Add a mobile session kind (#171)

## [0.6.0] - 2026-09-16

- Add an OSINT session kind (#169)

## [0.5.0] - 2026-09-16

- Declarative session-kind registry (#166)
- Add a general session kind as the full-capability fallback (#167)

## [0.4.10] - 2026-09-16

- Click-to-copy full loot values (#158)

## [0.4.9] - 2026-09-11

- Pull MinIO from quay.io instead of the removed Docker Hub image (#156)
- Add deepseek-v4.1-flash to the model catalog (#155)

## [0.4.8] - 2026-09-11

- Default the Kali execution image to GHCR (#153)

## [0.4.7] - 2026-09-09

- Catch reverse shells on a bounded, reachable callback range (#145)
- Store an ngrok auth token as a global encrypted secret (#147)
- Catch reverse shells over ngrok TCP tunnels (#148)
- Dashboard recommended actions (AI key and ngrok setup) (#151)

## [0.4.6] - 2026-09-07

- Installable PWA with REDCELL icon set (#137)

## [0.4.5] - 2026-09-07

- Pull-to-refresh on mobile (#133)

## [0.4.4] - 2026-09-07

- Postgres checkpointer, remove SQLite (#130)

## [0.4.3] - 2026-09-07

- Reconstruct run context from Postgres on continue (#127)

## [0.4.2] - 2026-09-07

- Fix bottom nav clearance and console header layout on mobile (#124)

## [0.4.1] - 2026-09-05

- Enrich the sidebar account menu (#119)
- In-app notifications with per-category settings (#121)

## [0.4.0] - 2026-09-05

- Full mobile-responsive UI: responsive foundation, bottom tab bar, overflow drawer, app shell, all pages adapted for mobile (#104-#115)

## [0.3.8] - 2026-09-04

- Portal the combobox popover so it is not clipped by cards (#87)

## [0.3.7] - 2026-09-04

- Searchable combobox for Provider and Model in Settings (#84)

## [0.3.6] - 2026-09-04

- Remove the placeholder workspace switcher (#80)
- Show version and update indicator in the sidebar (#81)
- Update progress panel (#82)

## [0.3.5] - 2026-09-04

- Keep the workspace switcher dropdown inside the sidebar (#74)

## [0.3.4] - 2026-09-04

- Scope the in-app updater to the app services (#72)

## [0.3.3] - 2026-09-04

- Make the deploy work in any case: direct, domain, or behind a proxy (#62)
- Compute real session cost from OpenRouter cost or price table (#68)
- Search real entities in the command palette (#69)
- In-app Update button when a new version is available (#70)

## [0.3.2] - 2026-09-04

- Draft every session field in the planner (#60)

## [0.3.1] - 2026-09-04

- Reverse proxy for single-origin self-hosting (#58)

## [0.3.0] - 2026-09-04

- No usable default secrets outside dev (#43)
- Retries and request timeout on LLM calls (#46)
- Enforce session scope in code at the tool boundary (#47)
- Rate-limit login and draft chat endpoints (#48)
- Structured logging (#49)
- Parallel executors: keep planning while executors run (#53)
- Advance the engagement phase as the run progresses (#54)
- Harden name-based-vhost and network engagements (#55)
- Rebuild the operator UI (#56)

## [0.2.0] - 2026-08-18

- Zero-setup docker compose up with no required .env (#27)
- Live-run chat answers and persistent terminal scrollback (#29)
- Operator context to the orchestrator and cancellable execution (#30)

## [0.1.0] - 2026-08-15

- Initial release
- Ruff and ESLint linting (#13)
- Agent browser with live view and interactive takeover (#16)
- Structured agent tool integrations: nmap, nuclei, web discovery, metasploit (#17)
- Operator triage: verify, dismiss, and dedupe findings (#19)
- Network pivoting through a caught reverse shell (#20)
- App Dockerfiles, GHCR release workflow, and root docker-compose (#26)
