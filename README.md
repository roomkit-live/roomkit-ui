# roomkit assistant

<p align="center">
  <img src="assets/logo.svg" width="80" height="80" alt="roomkit assistant">
</p>

A native desktop assistant for **text, images and Live voice**, built with [PySide6](https://doc.qt.io/qtforpython-6/) and [roomkit](https://github.com/roomkit-live/roomkit). Keep separate conversations, bring your own tools, and choose cloud or local models.

![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue)
![License MIT](https://img.shields.io/badge/license-MIT-green)

<p align="center">
  <img src="assets/screenshots/conversation-dark.png" width="280" alt="A conversation with an image attachment in roomkit assistant">
  <img src="assets/screenshots/live-light.png" width="280" alt="Live voice with a transcript and tool activity in the light theme">
</p>

[Explore the interface](https://www.roomkit.live/roomkit-ui/) ·
[Feature guide](docs/features.md) · [Changelog](CHANGELOG.md)

This README and the screenshots describe the current `main` branch. Features under
**Unreleased** in the changelog are coming in the next release; use a source checkout
to try them today.

## Install with uv (recommended)

For now, the recommended install is [uv](https://docs.astral.sh/uv/)'s tool installer:
roomkit assistant gets an environment of its own and a `roomkit-assistant` command on your
PATH, on macOS, Linux and Windows alike.

```bash
uv tool install --python 3.12 "roomkit-assistant[all]"
roomkit-assistant
```

- `[all]` brings every AI backend. Without it you get the core alone (the window, the
  microphone pipeline, MCP and CLI tools), and add the backends you use, for example
  `"roomkit-assistant[anthropic,meta-stt,elevenlabs]"`; `roomkit-assistant --doctor` lists
  what this install carries.
- Four extras stay out of `all`: `qwen3-tts` and `smart-turn` pin conflicting
  `transformers` versions, so take at most one of them (`"roomkit-assistant[all,smart-turn]"`),
  and `pocket-tts` and `vui` pull in torch. `vui` installs on Python 3.12 only:
  `uv tool install --python 3.12 "roomkit-assistant[all,vui]"`.
- Upgrade from the app (it tells you when a release is out; Settings → About) or with
  `uv tool upgrade roomkit-assistant`; remove with `uv tool uninstall roomkit-assistant`. A
  backend the app installs (Settings → Models & components → Components) is recorded in the tool's
  receipt, so upgrades keep it. One installed by an earlier version is recorded on the
  next component install or update from the app.
- To try the `main` branch before it is released:
  `uv tool install --python 3.12 "roomkit-assistant[all] @ git+https://github.com/roomkit-live/roomkit-assistant"`.
- On macOS, the microphone permission goes to the terminal you start `roomkit-assistant` from.

Each release tag publishes the package to [PyPI](https://pypi.org/project/roomkit-assistant/).

## Moving from RoomKit UI

roomkit assistant was called RoomKit UI until 0.5.0. Its first start keeps what RoomKit UI
kept: settings, API keys and other secrets, conversations, models, skills and voices move
to the new name once, and RoomKit UI's settings file stays where it was.

- **uv tool, pipx or pip** — update as usual (Settings → About, or `uv tool upgrade
  roomkit-ui`): the last `roomkit-ui` release only installs `roomkit-assistant`, and the
  `roomkit-ui` command starts it. To install it under its new name, quit the app, then
  (Settings → About shows these commands with your extras):

  ```bash
  uv tool uninstall roomkit-ui
  uv tool install --python 3.12 "roomkit-assistant[all]"
  ```

  With pipx: `pipx uninstall roomkit-ui`, then `pipx install "roomkit-assistant[all]"`.
  Uninstall first: both packages install the `roomkit-ui` command, which the new one keeps
  for now beside `roomkit-assistant`.
- **Homebrew** — `brew upgrade` moves the `roomkit-ui` cask to `roomkit-assistant`.
- **Downloaded app** — download roomkit assistant from the
  [Releases](https://github.com/roomkit-live/roomkit-assistant/releases) page and start it
  once, then delete `RoomKit UI.app` (or the `RoomKit UI` folder).
- **On macOS**, the built app is a new app to the system: the keychain may ask once for
  each saved key ("roomkit assistant wants to use your confidential information stored in
  'RoomKit UI'"), and Allow keeps it. A refused key is asked again at the next start, three
  starts at most. Microphone, camera, Accessibility and screen recording are asked again.

## Download

Pre-built binaries are available for macOS, Linux, and Windows on the [Releases](https://github.com/roomkit-live/roomkit-assistant/releases) page.

### macOS

```bash
brew install --cask roomkit-live/tap/roomkit-assistant
```

Apple Silicon, macOS 13 (Ventura) or later. Grant microphone permission when
prompted on first launch.

The cask is only published for a release whose app is notarized: the build
workflow checks the DMG with `xcrun stapler validate` and leaves the tap
untouched otherwise. A release built without the Apple signing credentials
ships its DMG on the Releases page only.

Downloading the DMG by hand works too. If that build was produced without
signing credentials, macOS blocks it as unnotarized — clear the quarantine
attribute before opening it:

```bash
xattr -cr "roomkit assistant.app"
```

## Features

- **Join a call** (Apple silicon, macOS 14.2+) — both Live voice modes can hear you and the
  other participants and speak into the call. Install the
  [RoomKit Microphone driver](https://github.com/roomkit-live/roomkit-devices/blob/v0.2.0/README.md#installing-the-driver)
  once, enable **Settings → Audio & voice → Join a call**, and choose **RoomKit Microphone**
  in Zoom, Meet or Teams. Start **Live** while the call is using that microphone. Wear
  headphones and allow system audio recording when macOS asks. GPT-Live’s **While speaking**
  setting defaults to **Automatic**. In a joined call it pauses the assistant’s listening
  during audible replies. With headphones, choose **Keep listening** to speak over it.
  Voice Channel transcribes the microphone and call application on separate streams.
  Enable **Transcribe call audio only** in **Audio & voice** to keep the
  application's words in the displayed transcript and send only microphone turns to the
  language model. A backend with a single mixed input transcribes the entire mix in this mode.
  “The first voice is me” applies to the local microphone. Realtime
  uses one mixed stream. A voice heard through the local microphone may be anyone in the room.
- **Text and images** — streaming replies, an input that grows to eight lines, image files, camera capture, clipboard paste and drag-and-drop; review attachments before sending
- **Dictate a message** — speak into the input, edit the transcript, then send when ready
- **Two conversation modes** — Speech-to-Speech (realtime) or Voice Channel (STT → LLM → TTS)
- **Realtime providers** — Gemini Live (Gemini 3.8 Live options follow the selected model), OpenAI Realtime, OpenAI GPT-Live (full-duplex), Deepgram Voice Agent, ElevenLabs Conversational AI, xAI Grok
- **Voice Channel providers** — LLM: Anthropic (Claude Sonnet 5.5 by default), OpenAI, Gemini, local vLLM / Ollama, or llama.cpp; STT: local sherpa-onnx, Deepgram, Gradium, Azure MAI-Transcribe, Meta Muse Voice Transcribe; TTS: Pocket TTS, Vui, Qwen3-TTS, ElevenLabs, Gradium, Azure MAI-Voice. Model lists come from roomkit's catalogs
- **Local LLM with nothing to install** — llama.cpp: roomkit downloads a pinned `llama-server` and the GGUF model at first use
- **Local TTS** — offline text-to-speech with Pocket TTS (seven languages, voice clone), Vui (English, NVIDIA GPU, replies inside the conversation, voice clone), and Qwen3-TTS (voice clone)
- **Who is speaking** — with Meta Muse as the STT, the voices are told apart live, no enrolment: click a speaker in the chat to name them, the assistant names those who introduce themselves, and "Listen only to primary speaker" follows your name. With local STT, enrolled voices are recognised offline
- **Wake word** — type a phrase in French, say it to open a session; detection runs locally and nothing leaves the machine until it fires. Optional hang-up once the conversation goes quiet
- **Conversation history** — separate threads with automatic titles, 30 recent conversations, title search, rename and delete; reopen a thread with its own context, images and saved tool results
- **Real-time voice** — full-duplex voice conversation with interruption support; in Voice Channel mode, barge-in can be off, on any speech, or on words only (an "ok" or "mm-hmm" lets the assistant go on)
- **Clean speech** — the Voice Channel voice skips emoji, tool JSON and stage directions
- **Animated VU meter** — ambient glow visualization for mic and speaker audio levels
- **Chat transcript** — the assistant's text rolls out with its voice, markdown rendered; streaming transcriptions
- **Session usage** — token counts in the session panel, with a cost estimate in Voice Channel mode
- **System-wide dictation** — global hotkey triggers STT and pastes text into the focused app (macOS, Linux, Windows)
- **Desktop tools** — the assistant can look at your screen, name the window in front, read your selection and the clipboard, paste where you type, set the volume, play or pause, run timers and open applications (roomkit-tools)
- **Local STT models** — offline dictation with downloadable sherpa-onnx models (Whisper, Parakeet, Zipformer)
- **MCP tool support** — stdio, SSE and streamable HTTP, with Bearer, raw API key, Basic or OAuth 2.0 authentication
- **MCP Apps** — interactive tool UIs inline in the chat; saved results reopen with the conversation without running tools again
- **CLI tools** — declare a local command-line binary and the assistant can run it
- **Echo cancellation** — WebRTC or Speex AEC for hands-free use
- **Noise suppression** — RNNoise, GTCRN or DPDFNet denoiser for noisy environments
- **GPU inference** — optional CUDA (NVIDIA) or CoreML (Apple) acceleration for local STT models
- **Audio device selection** — pick your microphone and speaker from settings
- **Dark & Light themes** — Apple-inspired UI with theme switcher
- **System tray** — tray icon with dictation status, quick toggle, and notifications
- **Multi-language STT** — 14+ languages for dictation (auto-detect, English, French, Spanish, etc.)
- **Whisper translation** — translate speech to English using Whisper models

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/) (recommended) or pip
- An API key for your chosen provider — none for an all-local Voice Channel (local STT, a local LLM, Pocket TTS)
- PortAudio (`libportaudio2` on Linux, included on macOS)
- **Linux dictation deps** — `xclip` + `xdotool` (X11) or `wl-clipboard` (Wayland) for the system-wide STT dictation feature; on Wayland, GNOME and KDE press the paste keys through the desktop's remote-interaction permission (asked once), and Sway or Hyprland need `wtype`. macOS and Windows need no extra program: Windows pastes through the Win32 API

## Run from source

```bash
git clone https://github.com/roomkit-live/roomkit-assistant.git
cd roomkit-assistant
uv sync --extra all
uv run python -m roomkit_assistant
```

A bare `uv sync` installs the core only — the window, the microphone pipeline
with WebRTC echo cancellation, MCP and CLI tools. Every AI backend arrives
through an extra, so you install what you use.

On macOS, **+ → Take a photo** opens an isolated camera window with the app bundle
declaration required by the system. The main application keeps its original Python
executable and Keychain access; the camera helper never loads API keys. A reviewed
photo returns directly to your draft, without a temporary photo file. Camera access
is requested on opening the camera, not at startup. If you previously refused it,
the dialog links to **System Settings → Privacy & Security → Camera**.

## Optional features

| Extra | What it adds |
| --- | --- |
| `anthropic` | Claude, as the Voice Channel LLM |
| `openai` | OpenAI Realtime, OpenAI GPT-Live, xAI Grok, the OpenAI LLM, and local vLLM / Ollama |
| `gemini` | Gemini Live and the Gemini LLM |
| `deepgram` | Deepgram Voice Agent, transcription and dictation |
| `elevenlabs` | ElevenLabs Conversational AI and TTS |
| `gradium` | Gradium STT and TTS |
| `azure-speech` | Microsoft Foundry speech: Azure MAI-Transcribe (STT) and Azure Speech TTS with MAI-Voice |
| `meta-stt` | Meta's Muse Voice Transcribe (STT) |
| `typesafe` | TypeSafe's Jev, one of the classifiers that decide when the Voice Channel assistant speaks |
| `local-voice` | Offline speech: sherpa-onnx STT, VAD, speaker diarization |
| `llamacpp` | llama.cpp, a local GGUF model; roomkit fetches `llama-server` and the model at first use |
| `dictation` | Global-hotkey dictation (implies `local-voice`) |
| `wakeword` | Wake word detection (same packages as `local-voice`) |
| `mcp-apps` | Embedded MCP App web UIs, notification sounds, audio preview |
| `camera` | Camera capture and review for image attachments |
| `telemetry` | OpenTelemetry / OTLP trace export |
| `qwen3-tts` | Qwen3-TTS voice cloning — see the note below |
| `pocket-tts` | Kyutai's Pocket TTS: local, CPU-friendly, seven languages, voice cloning from a clip |
| `vui` | Vui Nano (fluxions.ai): local, English, an NVIDIA GPU, Python 3.12 only; replies generated inside the conversation, your voice included |
| `smart-turn` | Smart Turn detector for the Voice Channel (end-of-turn from the audio) |
| `cloud` | All eight cloud backends at once (`anthropic` to `typesafe`) |
| `all` | Everything above except `qwen3-tts`, `pocket-tts`, `vui` and `smart-turn` |

```bash
pip install 'roomkit-assistant[gemini,local-voice]'   # pick what you need
pip install 'roomkit-assistant[all]'                  # or take the lot
```

A plain `pip install roomkit-assistant` installs the core only, with no AI backend.

`qwen3-tts` and `smart-turn` **cannot be installed together** — they pin conflicting
`transformers` versions (qwen-tts `4.57.3`, Smart Turn `>=5.5`): pick at most one.
`qwen3-tts`, `pocket-tts` and `vui` also pull torch, several GB (Pocket TTS and Vui take
the CUDA build on Linux). None of the four is in `all`, so the pre-built binaries carry
none of them. `vui` installs on Python 3.12
only (vui-tts refuses 3.13): on another Python, `--doctor` and Settings say so.

To see what the current install carries and what completes it:

```bash
roomkit-assistant --doctor
```

The app never fails silently on a missing backend: unavailable providers are
marked in Settings, and starting a session with one says so in the chat. In a pip,
pipx or uv tool install, **Settings → Models & components → Components** installs them (as does the
Install button next to a provider marked "not installed", or in the chat); in a
source checkout it gives the `uv sync --inexact --extra …` command to run.

### GPU acceleration (optional)

Local STT models can run on GPU for faster inference. The inference device can be selected in Settings > Audio & voice > Devices & processing.

**NVIDIA CUDA** (Linux):

Requires cuDNN 9 and the sherpa-onnx CUDA wheel:

```bash
# Install cuDNN 9
sudo apt-get install cudnn9-cuda-12

# Install the CUDA wheel of the locked sherpa-onnx version (after uv sync)
uv pip install "sherpa-onnx==2.0.4+cuda12.cudnn9" \
    -f https://k2-fsa.github.io/sherpa/onnx/cuda.html
```

Match the version to what `uv pip show sherpa-onnx` reports (2.0.4 in the current
lock). Since 1.13 the CPU build keeps its native libraries in a separate
`sherpa-onnx-core` package, at the same paths the self-contained CUDA wheel
writes, so a CUDA wheel of another version mixes two builds' libraries.

> **Note:** `uv sync` and `uv run` will reinstall the CPU wheel from PyPI. Use `uv run --no-sync` to preserve the CUDA wheel, or reinstall after syncing.

**CoreML** (macOS): Available automatically with the standard sherpa-onnx package.

## Usage

1. Open **Conversations** with the top-left icon, then click **Settings** at the bottom
2. Add your provider's API key in **Providers & keys**, or configure a local model.
   For text and images, select your LLM under **Conversation → Voice Channel → Think · LLM**;
   for Live, choose **Realtime** or your **Voice Channel** pipeline
3. Close **Settings** to save, Esc included; the light/dark theme applies immediately
4. Type a message and press **Enter** or the send arrow. **Shift+Enter** adds a line;
   the input grows to eight visual lines, then scrolls. Use **+** to choose images or
   take a photo, paste a copied image, or drop image files into the input. Review up to
   four attachments and send with or without text. Image understanding needs a model
   that supports vision
5. With an empty draft, press the **Live waveform icon** to start talking. The red
   hang-up icon ends Live while keeping the conversation on screen

The compact home has one input row: **+** for images and camera photos, text, a dictation
microphone, and the Live icon. Configure a chat model to send text and images. Click the
small microphone to dictate with the provider and language in **Settings → Dictation**;
click it again to finish. The transcription is inserted at the cursor for review before
sending. The cross cancels dictation and keeps the existing draft and images. This works
independently of the global dictation shortcut and needs no clipboard or Accessibility
access. Missing speech configuration is explained in the microphone tooltip.

During Live, the microphone and hang-up controls stay below the transcript.
The violet waveform follows voice activity; muting the microphone keeps playback
audible. The **information icon** opens a sliding panel with active models by role and voice,
personality, tools, skills and reported usage. Search tools and skills by name or
description, then expand an entry to read it. Usage updates while the panel is open;
the conversation continues. Close it with Escape, the cross or **Back to conversation**.
Settings is available in the conversation panel once the session ends.
Home, startup and conversation share the same background. Startup progress appears
in the conversation area with Cancel below it; speaking decisions stay in the logs.

The **top-left history icon** opens a sliding panel with **Recent** (the 30 most recently
active conversations), search across all conversation titles, and **New conversation**.
Titles start with your first message, then the configured text model summarizes the
subject when available. Use **⋯ → Rename** or **F2** to choose your own title.
**⋯ → Delete…** removes a conversation and its locally saved content after confirmation.
Hanging up keeps the transcript on screen. Open a saved
conversation to read it, then press Live to continue that thread; the microphone stays
off while browsing. End Live before switching conversations. Earlier shared history
appears as **Earlier history**. With **Remember conversations** off, new exchanges
remain available only until the application closes.

Search Settings with **Ctrl/Cmd+K** or **Ctrl/Cmd+F**. Results open the matching
page and focus its control; Escape clears the search.

**Conversation** uses two large cards to choose **Realtime** or **Voice Channel**.
The Voice Channel overview shows the selected transcription, reasoning and speech
providers, with detailed controls below. Arrow keys switch between the mode cards;
pending settings remain intact when switching modes or themes.

**Models & components** groups downloadable model files and optional components in two
tabs. Filter models by use or download status, and components by installation status.
Downloads continue when you close Settings; reopening shows their current progress.
Use downloaded files in Conversation, Dictation, Audio & voice or Wake Word.

**Integrations** groups **MCP servers**, **CLI tools**, **Skills**, **Tools** and
**ACP agents**. Search each list by name, use **Manage** on an entry to edit it, or add a new one. Skills shows installed
skills with a **Browse skills.sh** button at the top and a **Manage sources** link for
folders/repositories. MCP and CLI editors keep
environment variables and other advanced options in a disclosure below the main fields.
An MCP server's page also says whether its skills and the instructions it publishes on
using its tools reach the assistant (both on by default).

**Desktop context** on macOS is off by default. In **Settings → Integrations → Tools → Desktop context**,
turn on **Share desktop context** and choose apps from **Add an app…** or enter their
bundle IDs. For example, add iTerm2 and Chrome, enter `google.com, www.google.com` under
**Sites**, and enable **Browser keyboard activity**. **Terminal keyboard activity** is
a separate choice. Leave **Sites** empty to skip browser automation. Chrome, Chromium,
Edge and Brave can share exact hostnames after macOS grants Automation access.
Private windows and denied access share no site.

Start **Live** or send a first text message. Once **Stop desktop sharing** appears,
bring Google to the front, let the tab settle, type, then return to iTerm2.
Ask “Where was I typing?” The assistant can distinguish your current app from
the last shared keyboard activity within two minutes. It cannot tell what you typed,
which field received it or whether you submitted a search. Brief transitions can be missed.

Text and Voice Channel include the current observation in the next model request.
Realtime can call `get_desktop_context` when needed if **Read context in Realtime** is on.
Changes alone never start a reply. The selected model, including a cloud provider, can
receive this information. The assistant keeps no event log of desktop context. A reply
that mentions a site can still appear in conversation history. Screen capture, window
titles and clipboard access are separate tools with their own switches.

Sharing continues between text messages. **Stop desktop sharing** clears local observations
and stops the source for the rest of the session. Ending the session also clears them.
Turn sharing off in Settings to disable it for future sessions. Joined calls and
background tasks receive no desktop context.

In **ACP agents**, add a project name, its local folder and its coding agent. Install and
configure `roomkit-code` for the project (use `/setup` in RoomKit Code), or select **Codex** or **Claude Code** and click **Install adapter**.
The dialog detects existing adapters. If Node.js and npm are missing, **Get Node.js…**
opens the download page. After installing Node.js, return to the project to install the
adapter. RoomKit shares it across your projects for that agent. Model and reasoning
effort choices load automatically when the agent is installed and the working folder
is set. Choose a model to refresh its effort levels, then **Save**. Use
**Test connection** to retry if the agent is unavailable. The next conversation uses these settings
when it delegates a task. **Agent default** follows the agent’s own configuration.
Choose **Mode** per project. RoomKit Code offers **Ask** for approval before actions,
**Plan** for exploration and **YOLO** to run tools without routine approvals.
Other adapters list the modes they support. Codex exposes **Access mode** and
**Collaboration** separately, so you can choose Plan with the access level you want.
For RoomKit Code versions that manage the model in their own settings, **Choose model
in RoomKit Code…** opens the workspace. Under **Settings → Agents**, select the profile
and save its model, or use **/agents → Change model** in the terminal. In a text
or voice conversation, ask the assistant to delegate a task for that project. Permission
requests show the action, with the full command or details available before you choose
**Deny** or **Allow once**.
Click the activity strip above the message box or open **Conversations → Agent activity**
to follow tasks across conversations during this app session. Select a task to see its
model at startup and latest reported action, review a pending request or read its result. You can also ask
the assistant to cancel a task.
In an open conversation, the assistant summarizes the findings in chat or by voice.
The full report is available in **Agent activity**. Work continues after hangup while the
app stays open. When you return to the original conversation, you can ask about the result.

For an SSE or streamable HTTP server, select **Authentication** explicitly:

| Method | What to enter |
| --- | --- |
| None | No Authorization header |
| API token (Bearer) | Your token; the Bearer prefix is added automatically |
| API key (raw Authorization) | The exact value the server expects in Authorization |
| Username & password (Basic) | Separate username and password fields |
| OAuth 2.0 | Connect through the browser; optional client details under Advanced options |

Tokens and passwords are masked. Additional headers, such as `X-Workspace`, belong
under **Advanced options**; every header value uses the existing secret store.
Older `Authorization` headers are recognized and moved into the matching form fields.
Choosing None removes manual Authorization; OAuth manages its own authorization.

**Diagnostics** groups **Recorded audio**, **Pipeline capture** and **Telemetry**.
Filter WAV files by name or source, play them, or open either output folder. Deletion
asks you to confirm the displayed files; files outside the selection remain untouched.
Capture and trace-export changes apply to the next session. **About** includes the
installed version, a copy-version-info action, the full MIT license, the licenses of the
local models and the third-party notices.

### Local STT dictation

1. Go to **Settings > Models & components > Local models** and download a speech-to-text model
2. Go to **Settings > Dictation**, enable dictation, choose your shortcut, and set
   **Speech recognition provider** to **Local**, then select your model
3. Press the global hotkey to record, then press it again to finish and paste

Streaming models, including Kroko, transcribe during recording. The local model loads
before recording starts and stays warm for the next dictation; batch models transcribe
after capture stops. The input microphone uses the same settings but inserts the result
into your draft instead of another app. On macOS, if automatic paste is blocked, the
transcript remains on the clipboard for manual ⌘V; check Accessibility and Automation
permissions for the app or terminal that launched it.

### Wake word

1. Go to **Settings > Wake Word** and type your phrase, in French and in two words or
   more. Separate several with commas ("Hey Nova, OK Nova"). There is nothing to record
2. Download the model that recognizes it (~57 MB). It is free for noncommercial use only.
   The download goes on if you close Settings
3. Switch on **Listen for the wake word**, then close Settings. Saying the phrase opens a
   session, and what you say right after it reaches the assistant. **Automatic hangup**
   ends that session after the configured quiet period and returns to listening; a
   session you start yourself stays open until you end it

The wake word stands down during a session, during dictation and while Settings
is open.

## Documentation

- [Onboarding](docs/onboarding.md) — dev setup in under 30 minutes
- [Architecture](docs/architecture.md) — components, data flow, security model
- [Features](docs/features.md) — what the app does, workflows, limitations
- [Technical reference](docs/technical.md) — stack, patterns, testing, tech debt

## Project Structure

```
src/roomkit_assistant/
├── app.py, features.py         # Startup; optional-backend registry behind --doctor
├── engine*.py                  # Voice session: lifecycle, Voice Channel and realtime modes,
│                               #  audio pipeline, provider callbacks, tool dispatch
├── realtime_providers.py       # Realtime provider builders and per-provider audio wiring
├── live_backend.py             # What GPT-Live is told of the tools its backend holds
├── hooks.py, watchdog.py, session_ending.py, cleanup.py   # UI events, stall nudge, auto-hangup, loop cleanup
├── builtin_tools.py, toolset.py, memory.py             # Built-in tools, tool grouping, conversation memory
├── mcp_*.py, url_policy.py     # MCP client, HTTP authentication, MCP Apps bridge and URL policy
├── cli_*.py, env_config.py     # CLI tools
├── skill_*.py, skills_sh_client.py                      # Agent Skills sources and skills.sh
├── stt_*.py, dictation_stream.py, hotkey.py, front_app.py, tray.py  # Composer and global dictation
├── desktop_tools.py     # roomkit-tools' desktop tools (and dictation's paste)
├── model_*.py, download_flight.py                       # Local model catalog and downloads
├── speaker_manager.py, enrollment.py                    # Speaker profiles for diarization
├── speaker_roster.py, speaker_naming.py                 # Voices Meta Muse tells apart, and their names
├── settings*.py, secret_store.py                        # QSettings + keyring
├── theme.py, icons.py, sounds.py, constants.py, aec_dump.py
├── providers/, tts/            # LLM and TTS factories (lazy registries)
├── wakeword/                   # Wake word: shared microphone, listener, typed phrase
└── widgets/                    # Main window, chat, MCP App views,
                                #  settings workspace with grouped navigation
```

Every module is described in the Architecture section of [CLAUDE.md](CLAUDE.md).

### Interface screenshots

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/screenshots/settings-dark.png">
  <img src="assets/screenshots/settings-light.png" alt="Conversation settings with Realtime and Voice Channel cards, and the transcription, reasoning and speech pipeline" width="960">
</picture>

The [screenshot gallery](assets/screenshots/README.md) contains real widgets with demo
content in both themes. Regenerate it without connecting providers or opening devices:

```bash
.venv/bin/python scripts/capture_screenshots.py
```

## Building

```bash
./scripts/build_app.sh
```

The script is the reference build. It installs `--extra all` and carries the
PyInstaller flags a working bundle needs: `--collect-submodules=roomkit,roomkit_assistant`
(the backends load through string-keyed registries PyInstaller cannot follow), the
hidden imports and the native libraries. The release workflow
(`.github/workflows/build.yml`) passes the same flags, and
`tests/test_build_flags.py` fails when they differ — a bare `pyinstaller` call
produces an app without its backends. The app icon is used when present: generate
it first with `python scripts/generate_icons.py` (needs Pillow and cairosvg; use
`--force` after changing the logo). The generator also syncs the packaged icons;
macOS uses a padded version for both the Dock and the app bundle. On
macOS, the script signs and notarizes when the environment variables listed at
its top are set.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Run the quality checks before opening a PR:

```bash
uv run ruff check . && uv run ruff format --check . && uv run mypy src/ && uv run pytest
```

## License

MIT License — Copyright (c) 2026 Sylvain Boily
