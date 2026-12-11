# Technical Reference

> _Generated: 2026-06-11 — updated 2026-10-12 for roomkit 0.99.0 — re-run /project-review to update_

System context lives in [architecture.md](architecture.md); feature-to-code mapping in
[features.md](features.md); setup steps in [onboarding.md](onboarding.md).

## Technology stack

| Layer | Technology | Version (locked) |
|---|---|---|
| Language | Python | 3.12+ |
| GUI | PySide6-Essentials (Qt 6); the PySide6 metapackage (Addons, WebEngine) via the `mcp-apps` extra; PySide6-Addons via `camera` | 6.12.1 |
| Async/Qt bridge | qasync | 0.28.0 |
| Voice/AI framework | roomkit (core: `acp`, `local-audio`, `webrtc-aec`; every backend through an app extra) | 0.121.0 |
| Tool protocol | mcp (2.2.0 or later) | 2.3.0 |
| HTTP | httpx (the app's own requests); httpx2 (roomkit, mcp) | 0.28.1; 2.18.1 |
| Secrets | keyring | 25.7.0 |
| Markdown rendering | markdown-it-py | 4.2.0 |
| Global hotkeys | pynput (fallback; NSEvent native on macOS) | 1.8.2 |
| Local inference | sherpa-onnx (via roomkit extra; 2.x, which carries no espeak-ng) | 2.0.4 |
| Packaging | hatchling (build), PyInstaller 6 (bundles), uv (env) | — |
| Quality | ruff 0.16, mypy 2.3, bandit 1.9, pytest 9.1 | — |

## Project structure

```
src/roomkit_assistant/
├── app.py, features.py         # Startup (graphics env, --doctor, qasync); optional-backend registry
├── engine.py, engine_state.py  # Engine shell: start task / stop, state machine, model cache, teardown
├── engine_text.py, text_chat.py # Typed turns via AIChannel, streaming delivery and local readiness gate
├── images.py, image_messages.py # Prepared images, multimodal content and bounded image resume context
├── image_generation.py       # Images the assistant draws: provider, generate_image tool, drawing → chat
├── engine_vc.py, engine_vc_helpers.py, vc_stt.py  # Voice Channel mode (mixin + stateless builders)
├── vc_agent.py, agent_hooks.py                 # VC agent: speak policy, thinker, background work + chat lines
├── engine_realtime.py, realtime_providers.py   # Realtime mode (mixin + provider builders, audio wiring)
├── live_backend.py             # What GPT-Live is told of the tools its backend holds
├── engine_audio.py             # Pipeline builders: AEC, denoise, VAD, diarization, recording, DSP pool
├── engine_callbacks.py, engine_tools.py, toolset.py, builtin_tools.py   # Callbacks, tool dispatch
├── hooks.py, watchdog.py, session_ending.py, session_standby.py, cleanup.py, memory.py, aec_dump.py
├── mcp_manager.py, mcp_config.py, mcp_http_auth.py, mcp_auth.py, mcp_app_bridge.py, mcp_skills.py, url_policy.py
├── cli_tools.py, cli_exec.py, cli_help.py, cli_tools_config.py, env_config.py, ca_bundle.py
├── skill_manager.py, skill_git.py, skill_well_known.py, skills_sh_client.py, skill_approval.py
├── stt_engine.py, stt_sessions.py, dictation_stream.py, hotkey.py, front_app.py, tray.py, sounds.py
├── desktop_tools.py     # roomkit-tools' desktop tools (and dictation's paste)
├── file_tools.py, web_tools.py   # roomkit-tools' file tools (chosen folders) and web tools
├── tool_catalog.py      # The app's own tools for Integrations → Tools, and those turned off
├── speaker_manager.py, enrollment.py
├── speaker_roster.py, speaker_naming.py   # Voices Meta Muse tells apart: names, the user's voice, name_speaker
├── model_catalog.py, model_download.py, model_manager.py, download_flight.py
├── settings.py, settings_secrets.py, secret_store.py, constants.py, icons.py, theme.py
├── providers/                  # LLM factories: anthropic, openai, gemini, local, llamacpp (lazy registry)
├── tts/                        # TTS factories: pocket, vui, qwen3, gradium, elevenlabs, azure
├── wakeword/                   # Wake word: controller, listener, typed phrase
└── widgets/                    # Main window, chat, tool activity, MCP App views, startup progress,
                                #  settings/ (grouped settings workspace)
```

The Architecture section of [CLAUDE.md](../CLAUDE.md) describes every module.

## Data models & persistence

There is no server database. State lives in these places:

1. **QSettings** (`settings.py`) — ~150 flat keys: model choices, VAD/AEC/denoise
   tuning, hotkeys, theme, sanitized MCP server and CLI tool configs (JSON strings), skill
   sources, attitudes, wake word options. Renamed keys, retired defaults and removed
   choices migrate on load. Secrets go through `settings_secrets.py` → `SecretStore` (OS
   keyring first, under the service `roomkit assistant` and the account
   `roomkit-assistant:<name>`; QSettings fallback). The store is organization `roomkit`,
   application `roomkit assistant` (`com.roomkit.roomkit assistant.plist` on macOS,
   `~/.config/roomkit/roomkit assistant.conf` on Linux, the registry on Windows).
2. **Conversation history** — `conversations.db`, roomkit's `SQLiteStore` plus the
   UI-owned `ui_conversations` table (ID, title, title source, created/updated timestamps, JSON display
   snapshot). Each conversation uses a separate room; multiple Live calls can continue
   the same thread. The previous `main` room is exposed once as Earlier history without
   rewriting its events. Deleting a thread removes its room and its task rooms through
   roomkit's `delete_room` (task rooms carry `parent_room_id`), then its row, then runs
   `VACUUM`: roomkit's store does not set `secure_delete`. With history saving disabled, new events and snapshots stay
   in memory. The database lives in the
   platform data dir (`paths.data_dir()`: `~/Library/Application Support/roomkit assistant/`
   on macOS, `~/.local/share/roomkit-assistant/` elsewhere), mode 0600. Every stored file
   lives under that one root; older macOS versions kept models, the wake word, recordings
   and debug audio under `~/.local/share` and move once at startup
   (`paths.migrate_legacy_mac_data`, never overwriting). The wake phrase recorded by
   older versions is deleted at startup (`paths.remove_retired_data`).
5. **The names of RoomKit UI** — until 0.5.0 the app was RoomKit UI: data folder
   `~/Library/Application Support/RoomKit UI` (macOS) or `~/.local/share/roomkit-ui`,
   QSettings organization `RoomKit` and application `RoomKit UI`, keyring service
   `RoomKit UI` with accounts `roomkit-ui:<name>`. `former_name.py` moves them once at
   startup, before anything reads them: the folder is renamed when the new one is absent
   (both there: the new one is kept), the settings are copied into an empty new store
   (the old one stays; paths into the old folder are rewritten), and each keyring entry
   is read, written under the new service, read back, then deleted. The keyring pass runs
   at startup, all at once; a refusal ends it and the next start asks again, three starts
   at most. The names come from `settings.stored_secret_names` (the keyring lists nothing).
3. **Speaker profiles** — one JSON file per speaker in the platform data dir
   (`speakers/<name>.json`): name, embeddings (list of float vectors), `is_primary`.
   Skills sources are cloned under the same data dir (`skills/`).
4. **Model store** — `models/<model-id>/v1/` in the data dir; the `v1` segment leaves
   room for format migrations. Recordings and debug taps live in the data dir too.

## Key patterns

### Engine mixin composition

`Engine(CallbackMixin, ToolMixin, RealtimeMixin, VoiceChannelMixin, TextMixin, QObject)` — mixins
contribute behavior only; every attribute lives on `Engine`. This keeps Qt signal
definitions in one QObject while splitting the two session modes into separate files.
Stateless builders sit beside them (`engine_vc_helpers.py`, `vc_stt.py`,
`realtime_providers.py`, `engine_audio.py`).

### Session lifecycle

`start()` claims CONNECTING before its first await and runs the session start as its own
task; `stop()` publishes STOPPING, cancels that task where it waits, and runs the teardown
once it has unwound. A failed start holds STOPPING through its teardown and reports ERROR
after (`_fail_start`). The teardown (`_cleanup`) is a sequence of named steps whose order
encodes past fixes; see [onboarding.md — Common pitfalls](onboarding.md#common-pitfalls).

### Lazy provider factories and optional backends

```python
# providers/__init__.py — registry dispatch, no if-chains
_REGISTRY = {"anthropic": "roomkit_assistant.providers.anthropic", ...}

def create_ai_provider(name: str, settings: dict) -> Any:
    feature = AI_PROVIDER_FEATURES.get(name)
    if feature is not None:
        require(feature)            # FeatureUnavailableError: what is missing, where to add it
    module = importlib.import_module(_REGISTRY[name])
    return module.create(settings)
```

Heavy SDKs (anthropic, google-genai, openai) are only imported when the user actually
selects that provider. `features.py` maps each provider to an extra and the modules it
imports; a missing one reaches the chat and the Settings combo as "<feature> is not
installed — add it in Settings → Models & components → Components" (with an Install button), and `--doctor`
as the command that installs it. Extras that pin conflicting `transformers` versions (`qwen3-tts`,
`smart-turn`) are listed in `EXCLUSIVE_EXTRAS`, mirroring `[tool.uv].conflicts`.

A missing backend is a state, not a fault: `require()` raises `FeatureUnavailableError`
(with the feature key) before anything imports it, and a session start reports it as
`component_missing` without a traceback. `components.py` groups the features by extra and
says how this install takes one (`install_plan`), run through `component_installer.py`, one
install at a time for the whole app:

- a uv tool environment (`install_env.uv_tool_receipt`): `uv tool install --python <the
  receipt's, else this X.Y> 'roomkit-assistant[<extras>]'`, where the extras are the receipt's, those
  the environment carries beyond it (`env_extras.kept_extras`: components an older version
  added with `uv pip`) and the new one, an exclusive extra replacing the other. The receipt
  then records it, so `uv tool upgrade` keeps it. No version pin: it would go into the
  receipt and block every later upgrade. `UV_TOOL_DIR` points uv at this environment;
- any other plain environment (and a uv tool one on Windows, where `uv tool install`
  rewrites the running `roomkit-assistant.exe`, or one whose receipt a reinstall would lose part
  of): `uv pip install --python <this interpreter> 'roomkit-assistant[<extra>]==<version>'` (or
  this environment's pip);
- a source checkout gets `uv sync --inexact --extra <extra>`; a frozen build nothing.

Settings → Models & components → Components, the line under a combo whose choice is missing
(`widgets/install_offer.py`) and the chat after a failed start all use it.

Which extras an environment carries is read from its installed distributions
(`env_extras`): an extra counts when every distribution it names is installed and one of
them is not something the core pulls in anyway; at most one exclusive extra. Module probes
say whether a feature works, not which extra brought it.

### Updates

`update_check.UpdateService` (one per app) checks shortly after startup, then at most once a
day, unless the About page's switch is off; never in a source checkout. `updates.fetch_latest`
asks PyPI's JSON (Python installs) or GitHub's latest release (built apps) with httpx, a 10 s
timeout and the last ETag; only a final X.Y.Z counts. Any failure is a log line. What it
found persists (`update_latest`, `update_etag`, `update_checked_at`), and a dismissed version
(`update_dismissed`) keeps the home-screen notice (`widgets/update_notice.py`) quiet. The
notice shows only while no session is open. `updates.update_plan` follows the install kind
(`install_env.install_kind`): uv tool → `uv tool upgrade`, or `uv tool install --upgrade`
when components sit outside the receipt; pipx → `pipx upgrade`; pip → an upgrade of the app
alone with the extras it carries; checkout → `git pull && uv sync --inexact`; Homebrew →
`brew upgrade --cask roomkit-assistant` (never run by the app: the cask's uninstall quits it); a
built app → the release page. On Windows the user runs the command after quitting (the
program's files are locked). The app runs the update on the component installer (`UPDATE`
key), refuses it under an open session, then offers a restart.

Installs made as `roomkit-ui` (the app's name until 0.5.0) move through
`packaging/roomkit-ui`, that name as a package depending on `roomkit-assistant` with the
same extras: their own update installs it, and the `roomkit-ui` command starts the new app.
There the app is a pip install (the uv receipt and pipx metadata name roomkit-ui); About
shows the commands that reinstall it under the new name (`install_env.former_install`:
`uv tool uninstall roomkit-ui`, then `uv tool install` with the receipt's extras and
`--with` requirements; or the pipx pair). The Homebrew cask moves through the tap's
`cask_renames.json`, written by the Build workflow.

### Tool calls

Tools are grouped by source (`ToolSet`: built-in, CLI, MCP). Every channel built with tools
takes `toolset.channel_options()`, which turns off roomkit's own per-call timeout (the app
bounds MCP calls at 60 s and each CLI tool at its own timeout) and pins the built-ins
against Tool Search. `toolset.tool_search_options(settings, realtime=...)` adds the Tool
Search mode and thresholds from Settings → Integrations: a realtime channel takes the
tool count, an AIChannel the schema-token budget and the share of its model's context
window too (the count only when the window is unknown). Automatic is off for a local
Voice Channel LLM (`local_model=`, `engine_vc_helpers.LOCAL_LLMS`). A failed call raises `roomkit.ToolFailedError` or `ToolRefusedError`,
which every provider reads as a failure — Gemini reads any returned body as a success.

The dispatch wrapper emits `ToolCall` / `ToolResult` events through `tool_started` and
`tool_finished`. A fresh invocation ID associates every outcome with its activity row
and optional MCP App, even when calls complete out of order. Exceptions and cancellation
still propagate to roomkit after the UI receives a terminal state. `ToolActivity` keeps
details collapsed and renders output as plain text; the display preview is capped at
20,000 characters per input/result, while the MCP App receives the original result.
Its row also saves the fetched HTML as `app_html`, alongside the call and result.
Restoration uses the same sandbox and queues the saved input/result until initialization,
with server calls disabled. Session end preserves the view; navigation releases it.
App-initiated display reads are saved as `app_results` per tool name and canonical
JSON arguments. The archived bridge serves those responses locally, so pages using
`tools/call` to obtain their visual data render without a live server. Data is scoped
to its original invocation, including when multiple calls use the same page.
Old snapshots without `app_html` remain readable, and missing WebEngine never discards
saved HTML when the conversation is saved again.

The Voice Channel's AIChannel gets its tools from `ToolSet.turn_config()`, its
`config_provider`, not from the room binding's metadata: the metadata reaches only the room
it was attached with, and a background task runs the agent in a room of its own. The
constructor's `tools=` would reach every room too, but it refuses the channel when a host
tool is named like one the channel serves itself (skills, Tool Search); a turn config's
tools are left out with a warning instead.

### Skills from MCP servers

An MCP session opens on the 2026 protocol when its server offers it (`server/discover`),
on the initialize handshake otherwise (`mcp_manager.negotiate_era`, mcp's own
`Client(mode="auto")` policy); a 2026 server declares its extensions there only. A server
that declares the MCP Skills extension (`io.modelcontextprotocol/skills`, SEP-2640), with
"Use its skills" on, is handed to roomkit once the servers are connected:
`SkillRegistry.add_mcp_server` lists its skills under a label from the server's name
(`hugging_face:hf-cli`) beside the user's own, in both modes. `mcp_skills.SessionSkillServer`
is the app's session as roomkit reads a server: the declared extensions, raw
`skills/list`/`skills/get` requests, `resources/read`. Nothing of a skill is read before
the model activates it; roomkit then checks its `SKILL.md` and files against the listing
(size, SHA-256, frontmatter) and gives the model their text as that server's data. A
server whose listing fails, and an entry roomkit does not take (dynamic, past the
extension's limits), are named in the chat.

While a served skill is active, the CLI tools (roomkit's `execution_tools`) run only with
the user's approval: `SkillApprovals` emits `skill_approval_requested`, the window asks
(`skill_approval_dialog`, Refuse by default), and no answer within 60 s refuses. Calls
waiting together share one question; roomkit keeps a yes for the conversation and that
version of the skill's files. A session's end refuses and closes a question still open.

### Instructions from MCP servers

A server may publish how to use its tools in the handshake: `session.instructions` reads
the one `negotiate_era` settled (`DiscoverResult.instructions` on the 2026 protocol,
`InitializeResult.instructions` otherwise). `MCPManager` keeps it per server (its id,
else its name: a reconnection replaces it), unless "Pass its instructions to the model"
is off for that server (the entry's `instructions` key, `mcp_config.uses_instructions`);
`instructions()` gives them by the server's label (`skill_label`, the label its skills
carry). `ToolSet.instructions` carries them with the MCP tools, and
`ToolSet.channel_options()` hands them to every channel built with those tools as
roomkit's `server_instructions=` (0.99, RMK-692): the Voice Channel's AIChannel, its
background worker, the typed turns' AIChannel and the RealtimeVoiceChannel. The app never
writes them into its own prompt: roomkit adds them to each system prompt it composes,
after the app's and before the skills, fenced in `<server_instructions>` and cut at 8192
characters with a warning in the log. `set_system_prompt` and `reconfigure_session` (an
attitude, the memory recap) therefore keep them once, and Tool Search leaves them in the
prompt. The no-MCP realtime retry (`ToolSet.without_mcp`) sheds them with the tools.

### Voice Channel agent

`vc_agent.build_vc_agent()` turns the Agent tab's settings into the AIChannel's
`speak_policy` (`ClassifierSpeakPolicy` on `OpenAIClassifier`, `JevClassifier` or
`LLMClassifier`) and `thinker` (`LLMThinker` on the conversation model), and a `background`
flag `VCAgent.setup_background` turns into `kit.setup_background(ai_channel, worker=...)`.
With a model of their own picked for the tasks (`vc_background_model`: any provider of
`providers.LLM_PROVIDERS`), the engine builds a second AIChannel, `background` (the
session's prompt, tools and skills, that model's reasoning and Tool Search), registered
on the kit but never attached to the session room, where it would answer every turn;
the kit closes it. Its model comes from `providers.llm_settings(settings, "background")`:
`vc_llm_provider` becomes the tasks' provider, the Agent tab's fields
(`vc_background_<field>`) replace Think · LLM's where set, and its reasoning is its own
(`vc_background_anthropic_effort` …), the model's default where empty, never Think ·
LLM's, set for spoken replies. `providers/llamacpp.py`
keeps a server per role (conversation, background, text), one when two run the same
configuration; an owned task starts it while the session opens
(`vc_agent.warm_up_worker`). A task's room, marked by roomkit with `task_id`, gets no
`toolset.SESSION_TOOLS` from `ToolSet.turn_config()`, and roomkit refuses a tool its turn
did not declare. Its usage is priced as its own model (`Engine._task_pricing`), the
conversation's as the conversation model. roomkit closes neither the classifier nor the
thinker: `Engine._close_vc_agent()` does, after the kit. Since roomkit 0.115 an AIChannel
leaves the LLM provider it was handed open too: `VCAgent.close()` closes the tasks' model,
then `Engine._close_ai_provider()` the conversation's (Voice Channel and typed turns).

Typed turns read their model the same way, `llm_settings(settings, "text")` from the
Text chat tab (`text_llm_provider`, `text_<field>`), in `text_chat_unavailable()` and
`Engine._start_text`; left on Think · LLM's model, they get the settings as they are.
Think · LLM, the Agent tab and the Text chat tab build one widget for a model,
`widgets/settings/llm_fields.LLMFields`: the provider, its model, its reasoning (Claude's
thinking and effort, Gemini's thinking level, with the model's catalog caveats) and a
local server's or a GGUF's fields, the same everywhere.
`agent_hooks.py` logs `ON_SPEAK_DECISION` and `ON_THOUGHT`; those diagnostics stay out
of the transcript. `ON_TASK_DELEGATED` and `ON_TASK_COMPLETED` produce chat notices
and update `Engine._background_tasks`, which the idle hang-up waits on.

### No private-API reaches

The app uses only public roomkit APIs. Operations that once poked roomkit
internals now have public entry points (roomkit 0.24.0+):

- **Provider lifecycle** — `VoiceChannel(close_providers=False)` (the engine owns
  STT/TTS closing for model caching), instead of nulling `channel._stt`/`_tts`.
- **Live system-prompt swap** — `AIChannel.set_system_prompt(...)`, instead of
  writing `AIChannel._system_prompt`.
- **Diarization enrollment reset** — `DiarizationProvider.clear_speakers()`,
  instead of clearing `_manager` / `_enrolled_embeddings`.

### Qt-signal safety in async callbacks

Callbacks invoked by roomkit may fire after the C++ side of a QObject is deleted, so
emits are wrapped in `try/except` (`SIM105` is disabled for this reason). The cost:
some real failures are swallowed silently — see Technical debt. Work that outlives the
Settings dialog (destroyed on close) checks its widget still exists before touching it.

## Security implementation

- **MCP HTTP authentication** — `mcp_http_auth.HTTPAuthentication` maps the five form
  choices to the existing protected header block. Bearer adds its prefix, raw API key
  preserves the exact Authorization value, and Basic encodes username/password together.
  None and OAuth remove manual Authorization; the OAuth transport supplies it itself.
  Loading a legacy None + Authorization configuration recognizes Bearer or valid Basic,
  preserving unrecognized values as raw keys. Removing Authorization deletes its stored
  secret too. `mcp_server_problem` validates required credentials before connection.
- **Secrets** — API keys, MCP OAuth client secrets and secret-looking env values of MCP
  servers and CLI tools are stored in the keyring (`cli_tool:<id>:env:<KEY>` for CLI
  tools); QSettings keeps `KEY=`. Every header value of an MCP HTTP server is a secret
  (`mcp_server:<id>:header:<name, lowercased>`); QSettings keeps `Name:`. A URL carrying credentials counts as a secret whatever
  the variable is called. A value written to the QSettings fallback while the keyring was
  locked is read first and moved back into the keyring once it works.
- **MCP OAuth** — stored tokens record the server URL they were issued for; when the
  server's URL changes, the tokens and the client registration are dropped instead of
  being sent to the new host.
- **MCP Apps** — QtWebEngine runs with the same-origin policy on (no
  `--disable-web-security`). `url_policy.py` decides what a request or an "Open link" may
  reach: numeric IPv4 forms parsed per the WHATWG URL standard, a host public only when
  `is_global` (judged on the embedded IPv4 where there is one), and a name must resolve
  within 2 s, only to global addresses. Each widget has its own web profile.
- **CLI tools** — argv lists only, through `cli_exec` (PATH and library paths repaired
  for a Dock launch and a frozen build). `--help` probes run in batches of 16 under a byte
  cap and are cached for the app's lifetime, keyed by argv, env, depth, cap and the
  binary's mtime.
- **Skills** — git runs through `cli_exec` with `--` before the URL, timeouts (clone
  180 s, pull 120 s), `GIT_TERMINAL_PROMPT=0`, without inherited `GIT_DIR` & co., and
  clones into a staging folder. Well-known installs are https only, redirects included,
  streamed under a 5 MB per-file and 50 MB per-skill cap.
- **Model downloads** — every request gives up after 30 s without a byte; Git LFS files
  are checked against their OID (SHA-256); Smart Turn and the
  sherpa-onnx release assets (GTCRN, DPDFNet, the speaker models, the Nemotron
  and wake word archives) against a pinned SHA-256; one download
  per model at a time (`download_flight.py`), joined by a second request.

## Configuration management

- All user configuration is edited in the Settings dialog and persisted via QSettings —
  no config files, no required env vars. The dialog saves when it closes, however it is
  closed.
- Env vars honored at startup: `DEBUG=1` (verbose logging for mcp/roomkit),
  `ROOMKIT_AEC_DUMP=<dir>` (record what the realtime AEC sees, for roomkit's offline
  bench).
- Rendering overrides set *by* the app, before PySide6 is imported
  (`app._graphics_env()`): `QTWEBENGINE_CHROMIUM_FLAGS` always; `QT_QUICK_BACKEND=software`
  and `LIBGL_ALWAYS_SOFTWARE=1` only when the Linux-only OpenGL probe fails. Values
  already in the environment win.

## Build & deployment

```bash
./scripts/build_app.sh            # PyInstaller bundle (--extra all)
```

CI (`.github/workflows/`):

- `ci.yml` — on every push to main and PR, and called first by both release workflows
  (`workflow_call`): one job for ruff check + format check, bandit and mypy against the
  synced dev environment; pytest (offscreen Qt); a Windows job that imports the app on a
  core-only install and runs `--doctor`.
- `build.yml` — on a `v*` tag: CI, a tag/version check, then PyInstaller builds for macOS
  (signed + notarized when the Apple secrets are set, else ad hoc; DMG), Linux (tar.gz),
  Windows (ZIP), uploaded to GitHub Releases; then the Homebrew cask, only for an app
  that passes `xcrun stapler validate`.
- `release.yml` — on the same tag: CI, then the wheel to PyPI through Trusted Publishing,
  after installing it with `[all]` and running `--doctor`.

The PyInstaller flags live in `scripts/build_app.sh` and the Unix and Windows steps of
`build.yml`; `tests/test_build_flags.py` fails when the three lists differ. `roomkit assistant.spec`
is PyInstaller's output, regenerated by each build and gitignored.

## Testing strategy

The pytest suite (`tests/`, ~90 modules) covers pure-Python logic, the security-sensitive
helpers, the engine's lifecycle and teardown, tool dispatch, settings round-trips, the
wake word, and pieces of the UI under `pytest-qt` (offscreen). Several tests run real
roomkit channels on roomkit's mocks (`tests/vc_harness.py`). Guards that keep packaging
honest: `test_features.py` (extras ↔ `features.py`, exclusive extras ↔ uv conflicts) and
`test_build_flags.py` (the three PyInstaller flag lists). The main remaining gap is
end-to-end coverage with real devices and providers. What should stay covered first, in
order of value:

1. `Engine._cleanup` ordering — the teardown sequence encodes hard-won fixes
   (ElevenLabs double-close hang, qasync timer leaks); a regression is a 100 % CPU bug.
2. `settings.py` round-trip — ~150 keys with type coercion, migrations and secrets.
3. `skill_manager` discovery / `model_download` LFS pointer parsing — pure logic, easy to
   unit-test with fixtures.
4. Tool dispatch (`engine_tools.py`) — precedence (engine built-ins, built-ins, CLI, MCP),
   raised failures and the pending-call counter.

## Code quality tools

```bash
uv run ruff check .              # E,F,I,N,UP,B,SIM — line length 99
uv run ruff format --check .
uv run mypy src/                 # attr-defined disabled for PySide6 dynamic enums
uv run bandit -r src/ -c pyproject.toml
QT_QPA_PLATFORM=offscreen uv run pytest -q
```

## Known technical debt

| # | Item | Where | Recommendation |
|---|---|---|---|
| 1 | No end-to-end coverage with real devices and providers | engine workflows, audio | Scripted smoke sessions against the providers' sandboxes |
| 2 | SecretStore can fall back to QSettings, unencrypted, when no OS keyring backend is available; Providers & keys says so | `secret_store.py`, `settings_secrets.py`, `mcp_auth.py` | Offer not to save keys at all in that case |
| 3 | Largest modules: `realtime_section.py` (~750 l), `engine.py` (~660 l), `engine_vc.py` (~570 l), `mcp_page.py` (~540 l), `models_page.py` (~530 l) | - | Split by responsibility when they next grow; Audio Debug has been replaced by focused Diagnostics pages |
| 4 | Repeated stylesheet f-strings (~200 `setStyleSheet` calls) | `widgets/` | Shared style helpers per pattern |
| 5 | `cleanup.py` depends on qasync name-mangled internals | `cleanup.py` | Re-verify on every qasync upgrade; upstream a fix |
| 6 | MCP stdio and CLI tool execution trust is user-configured | `mcp_manager.py`, `cli_tools.py` | Consider per-call confirmation for sensitive tools |
| 7 | Realtime sessions run without diarization. roomkit 0.97.0 forwards pipeline speaker changes at the provider's rate; primary-speaker gating still drops frames before the pipeline | `engine_realtime.py` | Gate after diarization, then bring speaker labels and primary-speaker mode back |
