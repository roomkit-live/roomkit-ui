# Changelog

All notable changes to roomkit assistant (RoomKit UI until 0.5.0) are recorded here.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and
this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
While the major version is 0, a minor bump carries features and behaviour changes
and a patch carries fixes.

Each released section is the source for that version's GitHub release notes.

## [Unreleased]

### Added
- **Lower other apps** in **Settings → Audio & voice → Devices** plays music and videos
  from other apps quieter during Live, from the wake word on, and brings them back when
  you hang up or a start fails. Choose how much quieter. Typing, dictation and a joined
  call leave them as they are. It needs Apple silicon with macOS 14.2 or later, and
  macOS asks once to let the app record system audio.
- **Continue with ChatGPT** in Settings → Providers & keys signs in through the
  browser. Choose an account model for text chat, Voice Channel reasoning or
  background tasks and use the ChatGPT plan for those requests.
- **Coding projects** let you delegate work from text or voice to roomkit-code,
  Claude Code or Codex. Settings can install the Codex and Claude Code adapters
  and discover the model, reasoning effort and modes each agent offers. RoomKit
  Code also offers Ask, Plan and YOLO and can open its own model settings.
  Project settings show the agent version when it reports one.
  **Agent activity** shows the project,
  model when available, progress and pending approvals. The requesting assistant
  summarizes the result in the original conversation, including after hangup.
- **Settings → Integrations → Tools** lets you choose individual tools, grant
  access to folders to read text and PDFs, move or copy files, create folders
  or send files to the Trash. It also offers web search and public page reading.
  You can ask the assistant to list cameras or take a photo. The photo appears
  in the conversation.
- **Desktop context** on macOS can share selected apps, exact browser sites and
  recent keyboard activity with a conversation. Enable it in **Integrations → Tools**
  and stop sharing from the conversation header. Changes alone never start a reply.
- **Desktop events** can notify a Live conversation when a download finishes or
  a file arrives in a folder you choose. Both sources start off. Downloads are
  reported by name and path. The event folder can also send small text files'
  contents to the assistant.
- The conversation's info panel remembers the last session's models, usage,
  tools and skills. Tool calls show a readable description, links in replies
  open in the browser, and voice cues appear as stage directions in chat.
- Voice Channel distinguishes the local microphone from the meeting application's audio.
  Enable **Transcribe call audio only** under **Audio & voice** to display meeting speech
  and send only microphone turns to the conversation model.
- GPT-Live pauses listening during audible replies by default when it joins a call.
  Its live captions follow speaker playback. A quiet turn can stay quiet while a
  coding agent waits for approval.
  Voice transcripts display spoken headings at conversation size and distinguish
  overlapping speech from an interrupted reply.
- **Licenses of the local models and of third-party software** — each model shows its
  author and license before you download it, and what restricts its use. Settings → About
  lists them all, with the licenses of the libraries roomkit assistant runs on. The built
  apps now carry those notices.
- **The assistant can use your desktop when you ask** — look at your screen, name the
  window in front, read your selection and the clipboard, paste where you type, set the
  volume, play or pause, start, list and cancel timers, and open an application or a web
  page. Only the tools your system can serve are offered, and background tasks get none.
  Dictation pastes through the same tools.

### Changed
- The app requires RoomKit 0.122 and, on Apple silicon, RoomKit Devices 0.3.0, which
  lower the other apps during Live.
- OpenAI drawings use GPT Image 2.6 Sunburst by default. GPT Image 2 shuts down on
  2027-02-10, and GPT Image 1, 1 mini, 1.5 and ChatGPT Image are no longer offered:
  OpenAI shut them down.
- Text chat and voice sessions now share one RoomKit instance for the lifetime of
  the app. Dictation captures speech without starting a second instance.
- Apple silicon installs now include the RoomKit Devices call backend. Install the
  RoomKit Microphone system driver once to use **Settings → Audio & voice → Join a call**
  with either Live voice mode on macOS 14.2 or later.
- **RoomKit UI is now roomkit assistant** — the app shows the name "roomkit assistant" and
  writes the brand in lowercase. The package is `roomkit-assistant` on PyPI, its command
  `roomkit-assistant` (`roomkit-ui` still starts it for now), the module
  `roomkit_assistant`, the built app
  `roomkit assistant.app` (`com.roomkit.assistant`), and the repository
  [roomkit-live/roomkit-assistant](https://github.com/roomkit-live/roomkit-assistant).
  The first start moves what RoomKit UI kept, once: its folder (models, skills, speakers,
  conversations, recordings) becomes `~/Library/Application Support/roomkit assistant`
  (macOS) or `~/.local/share/roomkit-assistant` (Linux, Windows), its settings are copied,
  and each API key and other secret moves to the keychain service "roomkit assistant". The
  built macOS app is a new app to macOS: the keychain may ask once for each saved key
  (“roomkit assistant wants to use your confidential information stored in ‘RoomKit UI’”),
  and Allow keeps it; a refused key is asked again at the next start, three starts at
  most, then stays where it was. macOS also asks again for the microphone, the camera,
  Accessibility and screen recording. An install made as `roomkit-ui` (uv tool, pipx,
  pip) moves with its next update, and Settings → About shows the two commands that
  reinstall it under the new name. See "Moving from RoomKit UI" in the README.
- **The wake phrase is typed, no longer recorded** — write one or more French phrases
  in Settings → Wake Word ("Hey Nova, OK Nova"), download their model (~57 MB, free for
  noncommercial use only) and say one. It replaces the recorded phrase, which is deleted
  with its model: type a phrase to use the wake word again. Phrases in other languages are
  no longer recognized. When the wake word is on and cannot listen, a notification says
  what is missing.
- The assistant and all optional backends now require **roomkit 0.121.0 or later** from PyPI.
  Desktop tools and folder notifications require roomkit-tools 0.4.0 or later.
  OpenAI sign-in uses roomkit-auth 0.2.0 or later. On Apple silicon, call audio
  installs roomkit-devices 0.2.0. The virtual microphone driver is installed separately.
- Smart Turn now waits for the end of an unfinished sentence. Its probability was misread,
  and at the default threshold every pause ended the turn. Set a Turn Threshold you had
  raised to compensate back to 0.5.
- **GPT-Live's default tools model is GPT-6.1 Terra**. A setting left on
  GPT-5.6 Terra moves to the new default once, with a notice. Other choices are kept.
- **Local speech runs on sherpa-onnx 2.0.4 or later**, which no longer embeds espeak-ng,
  a GPL library: its notice leaves Settings → About → Third-party licenses.
- **Automatic hangup only ends conversations the wake phrase opened** — a conversation you
  start yourself stays open however long you stay quiet, until you end it or ask the
  assistant to hang up. The quiet period is set with the wake word, in Settings → Wake Word.

### Removed
- **Piper and Kokoro, the local voices that ran through sherpa-onnx** — their French needs
  espeak-ng to turn text into sounds, and espeak-ng is GPL-3.0: sherpa-onnx 2 no longer
  carries it, and without it these voices make no sound, with no error. Local
  transcription, voice detection, speaker recognition, the GTCRN and DPDFNet noise
  filters, the wake word and Smart Turn stay. A Voice Channel set to Piper or Kokoro now
  uses Pocket TTS, with a notice; pick another voice in Settings → Conversation → Voice
  setup → Speak · TTS. The built apps carry no local voice: choose a cloud one there.
  Downloaded voices stay on disk: delete the `models/tts` and `models/kokoro` folders in
  `~/Library/Application Support/roomkit assistant` (macOS) or
  `~/.local/share/roomkit-assistant` (Linux, Windows) to free the space.
- **NeuTTS, a voice-cloning voice** — it turns text into sounds through phonemizer and
  espeak-ng, both GPL-3.0. Qwen3-TTS, Pocket TTS and Vui still clone a voice from a clip.
  A Voice Channel set to NeuTTS now uses Pocket TTS, with a notice. The `neutts` extra is
  gone: `qwen3-tts` and `smart-turn` are now the only extras that cannot be installed
  together. Its downloaded weights stay in the Hugging Face cache: delete the
  `models--neuphonic--*` folders in `~/.cache/huggingface/hub` to free the space.

### Fixed
- Installing the MCP Apps component or `[all]` includes Qt WebEngine on
  PySide6 6.12, so embedded tool views can open.
- Desktop event notifications read small regular files from the selected
  folder and skip links. Notification contents stay out of the delivery log.
- Remote MCP connections now require Python SDK 2.2.0 or later, which includes
  fixes for HTTP redirect handling and OAuth credential routing.
- Deleting a conversation also writes the compacted history back to disk while
  the app is still running.
- **Agent activity** and **Settings** now have matching icon and label spacing
  in the conversation drawer.
- **"C'est bon, on va redescendre" no longer hangs up** — GPT-Live and its backend read
  "is done" in thanks before a request, and ended about 1 call in 5. Thanks or "that's
  good" followed by another request is now that request.
- **Saving Settings no longer deletes a key macOS refused to give** — when you denied the
  app access to the keychain, its keys showed as empty, and saving Settings deleted them
  for good. They are now kept, and Providers & keys says why they show as empty.
- **What you ask right after the wake phrase is answered** — the assistant received only the
  end of it, often silence, and you had to ask again.
- **The wake phrase opens a session faster** — it waited for the MCP servers to connect and
  for libraries to load, over two seconds the first time, before it called the voice
  provider. With the wake word on, roomkit assistant does both while it listens: the MCP servers
  you enabled then run between sessions too. The voice provider still opens only once the
  phrase is heard.
- **GPT-Live hangs up, and uses its tools, when you ask** — the model you talk to holds no
  tools: another one does, and it was never told what that one can do. It could say it was
  hanging up, and stay. It now knows every tool, those of your MCP servers included.
- **The assistant finishes its goodbye** — when you ask it to hang up, the session closes
  once it has spoken, within 5 seconds. It closed after 3 seconds, whatever was left to say.
- **Noise no longer keeps a quiet session open** — with Automatic hangup on, any loud sound
  in the room started the delay again. Only speech does now. A change to the delay applies
  from the next session.
- **The assistant cuts its own replies less often** — Python's memory clean-up could hold
  the microphone for 40 to 70 ms in mid-session. The sound lost there threw the echo
  canceller off, and the assistant heard itself, stopped, and at times answered itself.
  Decoding an image, generated or shared, held it for about 30 ms too, and on macOS the
  larger view of an image, a skill's question and the camera for about 270 ms.
- **The assistant corrects a call it guessed wrong** — with Tool Search on, a model told by
  an MCP server to use a tool it had not looked up made up its arguments, and tried again
  without ever seeing the real ones ("Unexpected keyword argument"). The call is now
  refused before it reaches the server, with the names the tool takes, and the model is
  shown the tool for its next try.
- **Claude no longer mentions a search result you never sent** — with Tool Search on, it
  could answer that "the search result you just sent" held no instructions (roomkit 0.119).
- **Listen only to primary speaker holds when nobody can be recognized** — with a local
  speaker model missing, no voice detection or no primary speaker enrolled, the assistant
  answered every voice in the room. It now answers nobody, and the chat says what to
  change. A voice sample made with another speaker model is no longer compared.
- **Authorize in browser works again for MCP servers** — every attempt failed since
  mcp 2.0. A session no longer opens a sign-in page it could not wait for: the chat says
  which server to authorize in Settings → Integrations. It also says why a server failed
  to connect, where it said "connection aborted".
- **Skills installed from skills.sh reach the assistant** — they showed as installed and
  enabled, and no session loaded them. A skill that cannot be read is named in the chat.
- **Two MCP servers with the same name no longer answer for each other.**
- **Lists in Settings show their last choice on macOS** — a third of them opened too short,
  and "Never: every tool in the prompt" (Tool search) could not be seen.
- **Quitting ends the session properly** — its servers, devices and models are closed
  first, also when Ctrl+C or Quit comes a second time meanwhile. "Restart now" could start
  the app twice.
- **Dictation works with the window closed to the tray**, and after it is opened again.
- **A realtime session whose connection is lost ends**, where it stayed "live" and silent.
- **Cancelling a Live session that is about to start cancels it**, also right after a
  written reply.
- **The wake word listens again** after a start that opened no session, and once a
  microphone that could not be opened is replaced in Settings.
- **Settings keeps what you change on a provider before choosing another** (Think · LLM,
  Text chat, background tasks, Images). Renaming the default personality no longer sets
  it back to None, and entries added and left blank are not saved.
- **A conversation that could not be saved is tried again**, where one busy moment of the
  database left it out of the history for good.
- **Typed conversations are titled by the model that answers them**: with Text chat on a
  local model, the title request went to Think · LLM's.
- **Secrets go with what used them** — removing an MCP server, a CLI tool, a header or a
  variable now deletes its secret from the keychain. Providers & keys says when the
  keychain cannot be used and keys are saved unencrypted.
- **Text in angle brackets shows in replies** ("<ctrl>", "List<T>"), where it vanished.
- **Cancelling a voice enrolment stops the recording**, which went on for its 10 seconds.
- **On macOS, switching a global shortcut off then on** no longer risks a crash.
- **Join a call relays the microphone chosen in Settings**, not the system's default.
- A llama.cpp model no longer used is unloaded when Settings closes. A voice model is
  unloaded when its start is cancelled.
- Stop, in a written conversation, also stops the command the reply was running. A
  command that prints without end no longer fills the memory.
- MCP Apps cannot reach this computer through an IPv4 address written as IPv6
  (`[::127.0.0.1]`), and one app no longer keeps another from loading.
- Typing in the recordings search no longer stops the playback.

### Known limitations
- The optional `qwen3-tts` extra currently requires dependencies with known
  security advisories. The core, `[all]` and desktop downloads exclude this extra.
- The macOS DMG uses an ad hoc signature and lacks Apple notarization.
  macOS may block the first launch. The Homebrew cask requires notarization.

## [0.5.0] - 2026-11-29

### Added
- **Error messages in traces, on request** (Diagnostics → Telemetry → Include error
  messages) — since roomkit 0.112 a trace names an error's type only, and leaves out the
  addresses messages came from and went to, as either can quote personal data. The switch
  records them again; off by default.
- **GPT-Live 1.1** (Settings → Conversation → Voice setup, OpenAI GPT-Live) — OpenAI's
  newer live model is now the default: same session, same price, its concurrent sessions
  counted apart from GPT-Live 1's. A GPT-Live 1 saved as the old default moves to it, and
  the chat says so once; GPT-Live 1 stays in the list. Nine voices come with it, for
  French (Brise, Sillage), German, Hindi, Japanese and Korean.
- **A light "Interrupted" mark** — a raised hand and one word under a reply you cut or,
  with GPT-Live, spoke over. It replaces the "— interrupted" text.

### Changed
- **OpenAI's conversation model is GPT-6 Luna by default** (Think · LLM), where it was
  GPT-4o, which OpenAI shuts down on 2027-01-14. A GPT-4o saved as the old default moves
  to it, and the chat says so once.
- **RoomKit UI now requires roomkit 0.116.** The conversation history migrates to
  roomkit's new database schema the first time it opens; an earlier RoomKit UI release
  can no longer open it afterwards.
- **The model lists follow roomkit's catalogs** (Think · LLM, Text chat, background tasks)
  — Gemini 4 Neon and Gemini 4 Hydrogen join the Gemini list. Models their vendor is
  shutting down leave the lists: GPT-4o, GPT-4.1 and GPT-4.1 mini (2027-01-14), GPT-5.1 and
  GPT-5.4 nano (2027-04-01), Gemini 2.5 Flash, 3.1 Flash-Lite, 3.5 Flash and 3.7 Flash;
  GPT-4.1 nano is gone, as OpenAI shut it down. A saved one is kept, and a Voice Channel
  session on a deprecated model says it will stop answering.
- **Nemotron 3.5 Streaming is told the spoken language** (Settings → General) and detects
  it only on Auto-detect; it detected the language on every utterance whatever you chose.
- **A Meta Muse session starts without notes in the chat.** "Muse tells the voices
  apart…" and "The first voice heard is taken as yours…" came back at every start; the
  labels say it already (your name over your first turn, "Click to say who this is" on
  the others). The note that remains is the one you must act on: with Listen only to
  primary speaker on and the first voice not taken as yours, nothing reaches the
  assistant until you name yours.
- RoomKit UI imports roomkit only through its public API (each package's `__all__`): a
  module path inside roomkit can move in any release.

### Fixed
- **Models download again in the macOS app** (Models & components) — they failed with
  `CERTIFICATE_VERIFY_FAILED`: the Python the app is built with finds no root
  certificates on a Mac, and the downloads relied on them. When it finds none, the app
  verifies against the certificates it ships (certifi), as its other connections already
  did; the realtime voices' and streaming TTS's connections rely on them too. A
  `SSL_CERT_FILE` or `SSL_CERT_DIR` you set is kept ([#3](https://github.com/roomkit-live/roomkit-ui/issues/3)).
- **GPT-Live's words come after yours when you speak over it** — it answers within the
  reply it was saying, and the chat kept writing that answer into the reply's entry,
  above what you had said. The entry now ends where you started speaking, and what it
  says next follows your words.
- **A tool called in the middle of a spoken sentence no longer splits it** (GPT-Live
  speaks on while its tools run): the sentence ends above the tool's row, where "je mets",
  the row, then "la fiche à jour." showed.
- **The assistant reads who said what again when several people speak** (Voice Channel,
  with Meta Muse or the enrolled-voice identification) — roomkit 0.112 counts a
  conversation's speakers by participant, so every voice of the microphone read as one
  person and the turns lost their "Alice: …" labels. Each voice is now a participant of
  the conversation: its turns carry its name, the assistant is told who takes part, and
  two voices the user gave one name are one person.
- **A local llama.cpp model's conversation is held to its context window** — roomkit
  0.112 replays every earlier tool call of the session in full, which a 32k window
  could not hold for long; the oldest turns now give way first.
- **Opening Settings no longer flashes small windows** when you have enrolled voices:
  each one's "Primary" badge or "Set primary" button opened as a window of its own for
  an instant, before its row held it.
- **A recordings or debug-audio folder written with `..` or `~`** no longer stops a
  session from starting (debug audio) or from being recorded (recordings).
- **Stopping a typed reply never shows an error**, and a noise-suppression model roomkit
  refuses leaves the session without noise suppression instead of failing it.
- **A message typed with images is remembered** — its text was left out of the recap a
  resumed conversation starts from and of the assistant's search through earlier
  conversations; an image now shows there as `[image]`.

## [0.4.0] - 2026-10-14

### Added
- **DPDFNet noise reduction** (Audio & voice → Denoise, Voice Channel) — a streaming
  speech enhancer that removes more noise than GTCRN: on speech mixed with recorded noise
  it scored 10.8 dB SI-SDR against GTCRN's 7.3 dB, for 2.4 ms of CPU per 20 ms of audio.
  Its output trails the microphone by 50 ms. Download it once in Models & components
  (10 MB, checked against the sha256 GitHub publishes). RoomKit UI now requires roomkit
  0.103.
- **Nemotron 3.5 Streaming** (Models & components → Transcription) — NVIDIA's multilingual
  streaming model (35 languages, French and English included), sherpa-onnx's int8 export
  with 560 ms chunks. It finds the language itself and transcribes while you speak, about
  five times faster than real time on four CPU threads. 475 MB, downloaded from
  sherpa-onnx's release and checked against the sha256 GitHub publishes.
- **Kroko Streaming (EN)** (Models & components → Transcription) — the English Kroko,
  streaming like the French one: it transcribes while you speak, on the CPU. 154 MB.
- **Vui and Pocket TTS download ahead of a conversation** (Models & components → Speech
  & voices) — their weights came at the first session start: 2.2 GB for Vui (2.5 GB more
  to clone a clip), about 230 MB per Pocket language, while you waited to talk. Download
  them beforehand; a session then starts from the cache, offline included.
- **Kokoro, a local voice in five languages** (Conversation → Speak) — Kokoro-82M through
  sherpa-onnx, on the CPU, with nothing to install beyond the core. Download it once in
  Models & components (126 MB, checked against the sha256 GitHub publishes before it is
  unpacked). 37 voices in American and British English, French, Spanish, Italian and
  Brazilian Portuguese; by default it speaks the speech-recognition language. First audio
  about 0.7 s on a desktop CPU.
- **Update check** — shortly after startup, then at most once a day, RoomKit UI looks up
  the latest release (PyPI for a Python install, GitHub for the built app). A newer one
  shows one line on the home screen, never during a session: Update, or Dismiss to keep
  that version quiet. Settings → About shows it with the release notes and Check now, and
  turns the check off. Update runs `uv tool upgrade`, `pipx upgrade` or pip in the app's
  own environment, then offers a restart; a source checkout and Homebrew get the command
  to copy, the built app the release page. On Windows, copy the command and run it in
  PowerShell once the app has quit.
- **Vui, a local voice that answers inside the conversation** (Conversation → Speak) —
  Vui Nano by fluxions.ai, on an NVIDIA GPU, in English. It hears the dialogue, your
  voice included, so a reply sounds like an answer to how you said it, and a barge-in
  cuts it to what you heard. One of four voices (Maeve, Abraham, Rhian, Harry) or your
  clip in Ref Audio and Ref Text. The session asks the model to answer in English; with
  audio tags on, it hands it Vui's sounds (`[laugh]`, `[sigh]`, `[breath]`…), and any
  other bracketed word is kept from the voice. The `vui` component installs on Python
  3.12 only: on another Python, Settings and `--doctor` say so instead of offering it.
  Measured on an RTX 4070: first audio after 0.3 s, a reply rendered in under half its
  spoken length.

### Changed
- **The button that ends a live conversation shows a hang-up handset** — its phone with a
  cross sat off centre in the red circle; it is now the flat handset calls use, centred.
- **A local voice replaced by another frees its model first** — changing the voice of a
  cached local TTS (Pocket, Vui, Qwen3-TTS, NeuTTS) closed nothing: the previous model
  stayed loaded until garbage collection, beside the new one on the same GPU.
- **Asking what you talked about searches every conversation** — the assistant's
  conversation search looked only in the open conversation, and found the question just
  asked. It now searches your past conversations (earlier sessions of this one included),
  never what was said in this session, and names each result's conversation; when nothing
  matches, it gets your most recent conversations instead. The context replayed when you
  reopen a conversation still covers that conversation only.

### Fixed
- **Quitting during an install waits for it** — the tray's Quit stopped a component
  install midway, which can leave the app's environment half installed. It now quits once
  the install is done, and says so.
- **Pasting works on GNOME under Wayland** — dictation and the assistant's paste copied
  the text but never pasted it: GNOME refuses wtype ("Compositor does not support the
  virtual keyboard protocol"), and the message only said "Auto-paste failed", so the
  assistant told the user wtype was missing. GNOME and KDE now take Ctrl+V through the
  desktop's remote-interaction permission: the first paste asks once, later ones paste
  at once (60 ms). Sway and Hyprland keep wtype, and a refused keystroke now says why. A
  missing helper names its package: `wl-clipboard`, not `wl-copy`.
- **The denoiser and the speaker models are checked when downloaded** — GTCRN and the
  three speaker-recognition models were held to their size alone; they are now held to
  the sha256 sherpa-onnx publishes for them, as the other models are.
- **Kroko no longer drops the last words** — the French Kroko was given roomkit's default
  0.66 s of trailing silence and cut sentences short ("demain à ne" for "demain à neuf
  heures", "de la" for "de la cuisine"). Both Kroko models now get the 1.5 s roomkit's
  example measured for it; three test sentences in each language come out whole.
- **Vui starts on a machine with the system's cuDNN** — with torch 2.13 and its cuDNN
  9.20, which lacks one engine library, cuDNN loaded that library from a system install
  (9.27, as the sherpa-onnx CUDA guide sets up) and Vui failed with
  `CUDNN_STATUS_SUBLIBRARY_VERSION_MISMATCH`. The lock moves to torch 2.14.1, whose
  cuDNN 9.24 carries it.
- **Components installed from the app survive `uv tool upgrade`** — in a uv tool install
  they were added with `uv pip install`, outside the tool's receipt, and the next upgrade
  removed them. They now go through `uv tool install`, so the receipt records them.
  Components an earlier version installed are recorded on the next install or update.
- **Images shared during a Gemini Live conversation are seen** — with Gemini 3.8 Live the
  assistant answered that it saw no picture (roomkit 0.102 sends it as a video frame).
- **Times the assistant reads from past conversations are on your clock** — recalled
  exchanges and the resumed-conversation recap gave unlabelled UTC times; they now carry
  your local time and its UTC offset.

## [0.3.1] - 2026-10-13

### Fixed
- **Taking a photo no longer crashes the app on Linux** — the camera stopped while Qt's
  camera backend was still delivering the photo, and the app quit with a segmentation
  fault as soon as "Take photo" was pressed.

## [0.3.0] - 2026-10-13

### Added
- **Join a call** (preview, macOS, Settings → Audio & voice → Devices) — with
  roomkit-devices and its RoomKit Microphone driver (not published yet: a run overlays
  its checkout), choose RoomKit Microphone as the microphone in a call app: Live then
  joins that call. The assistant hears the call and you, speaks into it, and you hear it
  too. Your voice is relayed into the call while it uses RoomKit Microphone, Live or
  not; without a call, Live is a conversation here as usual. The microphone button mutes
  you for the assistant only, and a call button mutes you in the call only, the
  assistant still speaking there. Off by default, and greyed out without
  roomkit-devices; RoomKit Microphone never shows among the app's own microphones. Wear
  headphones: on speakers, the call hears the assistant twice.
- **A role for the speaking decision, and what it is asked** (Voice Channel → Agent) —
  the Role says what the assistant is there for and for whom; the model deciding when it
  speaks (Jev, OpenAI or the conversation model) reads it with every turn. "What it is
  asked…" shows what that model reads on a turn and each question it answers, word for
  word, written out from roomkit's own policy.
- **Local LLMs from Hugging Face** (Settings → Models & components → LLMs) — download
  GGUF models for llama.cpp: seven recommended models checked for conversation and tool
  calls, from LFM2.5 1.2B (0.7 GB) to Qwen3 30B-A3B, a search of the models llama.cpp
  runs (by default only those this computer can run), and the models already on this
  computer, those llama.cpp downloaded itself included. Each size says whether it runs
  well here, is tight on memory or is too big, from its file, the conversation's memory
  and a margin against this computer's memory; it warns and never blocks. Downloads show
  their progress, can be cancelled and resume, continue when Settings closes, and are
  checked against their SHA-256. They go to the Hugging Face cache llama.cpp reads, and a
  session starts a downloaded model from its file, offline included. The GGUF field of
  Think · LLM, the Agent tab's tasks and Text chat lists the downloaded models and says
  whether the chosen one is here and fits. Providers & keys gains Hugging Face: an
  optional access token for gated models (Llama, Gemma), used only for downloads.
- **The same LLM rows in every place a model is chosen** — Think · LLM, the Agent tab's
  background tasks and the Text chat tab now build one component: the provider, its model,
  its reasoning (Claude's thinking and effort, Gemini's thinking level, with what the model
  does differently) and a local server's or a GGUF's fields. The tasks and typed messages
  gain the reasoning settings only Think · LLM had, each saved under its own keys; left at
  Model default, they reason as their model does, never as Think · LLM's spoken replies.
- **The assistant draws images** (Settings → Conversation → Images) — pick OpenAI, Google
  Gemini, xAI Grok or Meta Muse and a model from roomkit's catalog, and the assistant
  gets a `generate_image` tool, by voice or in writing. The image shows in the chat as
  its entry and stays in the conversation's history; `edit` changes the latest image,
  one you shared or one it drew. A provider not installed or without its key leaves the
  tool out, and the chat says why. A paid generation is never retried; an image billed
  before a failure is still shown. The session's cost counts images roomkit can price.
- **Share an image during a live conversation** — while Live, an image button beside the
  mic adds one from a file or the camera, as in a typed conversation. It shows in the
  chat as yours and the assistant answers aloud: on the Voice Channel it is your turn in
  the conversation, which a model that sees reads; on a realtime voice it goes into the
  session (Gemini Live, OpenAI Realtime). A model or voice that cannot see images keeps
  the button greyed, with the reason.
- **The assistant sees what it drew** — `generate_image` gives the conversation model the
  image's id, size and dominant colours (so "set my lights to its colours" needs no
  guess), and a copy at most 768 px long to look at; roomkit keeps the latest two in view
  on the next turns. `edit` can name the drawing it changes by its id.
- **Image model settings** (Settings → Conversation → Images) — under the model, the
  settings that model takes, as roomkit's catalog declares them: the size and quality of
  GPT Image, the shape, resolution and thinking of Gemini's Nano Banana, Grok Imagine's
  resolution and quality, Muse's size and thinking. Each starts at Model default; a size
  the assistant asks for wins over the size, shape and resolution, and a setting the
  model does not take is never sent.
- **Save an image from the chat** — the enlarged view has a Save… button, and a right-click
  on any image in the chat offers Save image…. The file is the image as the chat keeps
  it, PNG or JPEG, never encoded again.
- **A model of its own for typed messages** (Settings → Conversation → Text chat) — typed
  messages run on the Voice Channel's model (Think · LLM) as before, or on any other LLM
  the app offers: Anthropic, OpenAI, Gemini, a local vLLM/Ollama server or llama.cpp, with
  the same instructions, tools and memory. A local model has its own tool-use and
  thinking switches; empty fields take Think · LLM's values.
- **Background tasks on any LLM** (Voice Channel → Agent → Tasks run on) — not only the
  conversation model or llama.cpp: a stronger cloud model can do the work while a quick
  one talks. A task on a cloud model of its own reasons as that model does by default,
  and its tokens are priced as that model in the session's cost (they were left out).
- **Explicit authentication for MCP HTTP servers** — choose None, Bearer token,
  raw Authorization API key, Basic credentials or OAuth 2.0, with masked secret fields.
  Existing Authorization headers populate the matching fields automatically. Additional
  headers live under Advanced options (`Name: value` or a pasted JSON line) and reach
  both SSE and streamable HTTP. Header values use the secret store; malformed lines are
  counted without logging their contents. None removes manual Authorization, and OAuth
  supplies its own. The form explains when a plain HTTP connection is unencrypted.
- **Updated interface documentation** — real application screenshots in both themes,
  a reproducible capture script using isolated demo data, and refreshed guides for text,
  images, Live, conversation history, dictation and authentication.
- **Dictation in the message input** — the small microphone uses Settings → Dictation
  to capture speech, then inserts the transcript at the cursor for review before sending.
  Draft text and images survive cancellation; missing configuration and microphone errors
  have feedback. It shares capture with the global shortcut, waits for cleanup before Live
  or navigation, and does not paste, change application focus or send automatically.
- **Images in conversations** — choose files or take a photo from the composer's `+`,
  paste a copied image directly into the input, or drop local images onto it. Preview,
  open or remove up to four images before sending them with or without text. The camera
  offers capture, retake and review, and stops on capture or dismissal. Images travel
  through RoomKit's multimodal AI channel and stay with saved conversations; private
  conversations keep them in memory. The new `camera` extra is included in `all`.
- **Typed conversations** — send from the composer with Enter or the arrow;
  responses stream through RoomKit's AI channel into the selected conversation. Stop
  keeps the text already received. The composer is greyed out with a setup hint until
  the selected conversation LLM has its required configuration and backend installed;
  closing Settings immediately refreshes availability. Text uses the Voice Channel's
  LLM, tools and instructions independently of the Live mode, without starting audio.
  The draft grows from one to eight visual lines, then scrolls; Shift+Enter adds a line.
  Finishing or stopping a response keeps the conversation's MCP connections and apps
  open, so interactive output such as dice stays usable between messages. Switching
  threads, opening Settings, starting Live or closing the app releases them. Timer
  cleanup now preserves active anyio deadlines and cancellation callbacks.
- **Live session details panel** — the information icon opens a sliding panel matching
  conversation history, with STT/LLM/TTS models, voice, speaking decision, thinker,
  Realtime audio and delegated models, personality, reported usage and searchable
  tools/skills. Descriptions expand on demand; live updates retain the search and reading
  state. The conversation keeps running behind it. Shared panel navigation replaces the
  old inline details area and duplicate slide/focus code. The Live header keeps only
  navigation and information actions; RoomKit branding stays in the panels.
- **Conversation titles and recent history** — the configured text model summarizes
  the first exchanges into a short title when available; Rename lets you keep your own
  name, and Delete (⋯ or the Delete key, after a confirmation) removes a conversation
  from this computer: its messages, what the assistant can recall of it and its
  background tasks. The drawer shows 30 recent conversations and searches titles across
  all history.
  Settings moves to its footer, clearing space in the main conversation header.
  The drawer follows the Settings sidebar's palette, shared RoomKit wordmark, outlined
  search and compact navigation rows, with a soft violet selection in both themes.
- **Separate conversations and sliding history** — the top-left icon opens a searchable
  list with New conversation. Hanging up keeps the transcript; reopen a thread to read
  it, then press Live to continue with only its context. Each thread has its own RoomKit
  room and saves text, interrupted replies, speaker names and tool results. The former
  shared timeline appears as Earlier history without altering its source. History saving
  off keeps new exchanges in memory, leaving existing saved conversations intact.
- **Skills from MCP servers** (MCP Skills extension, SEP-2640) — a server that publishes
  skills brings them beside its tools, named after it (`hugging_face:hf-cli`). The
  assistant sees each one's name and description; a skill's text is read from its server
  only when the assistant uses it, checked against what the server listed, and handed to
  the model as that server's content, never as the app's instructions. While such a skill
  is active, a CLI tool runs only once you allow it for the conversation (no answer within
  60 s refuses). Settings → Integrations → MCP servers → "Use its skills" turns a server's
  skills off.
- **Instructions from MCP servers** — what a server publishes on using its tools when it
  connects (resolve the dice rolls itself, the names it accepts, which skill unlocks which
  tools) now reaches the model, in the Voice Channel, its background tasks, typed turns
  and realtime sessions. They come after your own prompt, under the server's name and set
  apart as that server's content, and stay there once through an attitude change, the
  memory recap and Tool Search. A server's text past 8192 characters is cut, and the log
  says so. Settings → Integrations → MCP servers → "Pass its instructions to the model"
  turns them off for a server.
- **Spoken language in General** — the language you speak is set once, in Settings →
  General, for every conversation's transcription; Listen · STT links to it. Dictation
  follows it, or sets its own (another language or Auto-detect). A language chosen before
  on the Dictation page keeps applying to both.
- **Tool search settings** (Settings → Integrations → Tool search) — when the assistant
  sees its tools in the prompt and when it finds them with `find_tools`. Automatic
  keeps roomkit's thresholds, each editable: the tool count a realtime model searches
  above (20), and the schema-token budget (8000) and context-window share (10 %) past
  which the Voice Channel's model searches. Automatic never searches with a local model
  (Ollama, vLLM, llama.cpp), which may not look its tools up. Always search and Never
  force it.
- **Google Gemini STT and TTS in the Voice Channel** (Listen · STT and Speak · TTS), on
  the Gemini key the LLM and Gemini Live already use. The STT is Google's live
  recogniser: words while the user speaks, its own end of turn, an optional vocabulary.
  The TTS defaults to Flash Lite, built for voice agents, with a voice and an optional
  delivery style.
- **Audio tags** (Speak · TTS → "Let the assistant direct its voice") — on a voice that
  performs them (Google Gemini, ElevenLabs v3/v4), the model is handed the tags it may
  use, such as [whispers], [laughs] or [sighs], to vary its delivery. Off by default.
- **Compact home and Live conversation redesign** — one input row with an icon to
  start Live, a shared violet background, quieter conversation text, and large mute
  and hang-up controls. Session details open on demand; startup progress stays inside
  the conversation area. The old control bar, loading overlay and redundant activity labels
  are removed. macOS Dock and bundle icons now share balanced transparent margins.
- **Tool activity during Live conversations** — compact rows show readable tool names
  and real execution states, with input and results available on click. Interactive
  MCP output shares the same row; concurrent calls to one tool keep separate results,
  and late results cannot reappear after a session ends.
- **Thinking and effort for the Voice Channel LLM** (Conversation → Voice Channel →
  Think · LLM) — Claude takes Thinking (on/off) and Effort (low to max) apart, Gemini a
  thinking level, Off included; each defaults to the model's own. A note under them says
  what the selected model does differently (one that always thinks, one that takes no
  effort). Thinking on and Extra high/Max give the reply room under `max_tokens`. OpenAI
  has none: a voice turn carries tools, and with tools GPT-5.4 and later take no
  reasoning. Claude's Off goes as each model turns its reasoning off, and an effort as
  the nearest level the model takes (roomkit 0.98).
- **Providers and Integrations alignment** — provider credentials use grouped cloud/local
  cards with status and Manage actions; key fields open on demand. Integrations follows
  MCP servers, CLI tools, Skills with large empty states and actions on each entry.
  Browse skills.sh stays visible above installed skills, including at the minimum window
  size. Source management and the online catalogue open without nested tabs.
  Settings search includes a theme-aware magnifying glass. Dropdown lists follow the
  Settings palette, including their frames on macOS, with roomier rows and violet selection.
- **Settings prototype alignment** — Conversation uses large Realtime / Voice Channel
  radio cards and a live three-step provider summary. Provider fields are grouped in
  cards with labels above controls. Shared underlined tabs, roomier setting rows and
  larger appearance previews restore the prototype's hierarchy across Settings.
  The old mode dropdown and four duplicate realtime disclosure implementations are
  removed. Mode changes preserve missing local model selections until explicitly replaced.
- **Diagnostics and About settings** — Recorded audio, Pipeline capture and Telemetry
  share one destination. Audio files can be filtered by name and source, with explicit
  playback and folder actions. Deletion confirms only the displayed selection, preserves
  files modified since listing and reports failures. Empty custom stage selections turn
  capture off instead of recording every stage. OTLP setup shows protocol-specific defaults
  and component installation guidance. About displays the installed version, copyable
  support information and the complete MIT license. The old Audio Debug page and its
  nested file scroller are removed; search, contextual links and live themes use the
  shared Settings controls.
- **Dictation and Wake Word settings** — clearer activation, shortcut, transcription
  and phrase setup sections use the shared Settings controls. Unavailable local dictation
  models remain selected until the user replaces them. Missing components offer the
  existing install/copy-command action. Wake-word files share the model library's download
  progress and retry state across Settings windows; the old page-owned download task is
  removed. Recording a wake phrase uses pending microphone/provider choices. Search
  explains prerequisites without enabling a feature or changing its provider.
- **Integrations workspace** — Skills, MCP servers and CLI tools share one Settings
  destination, with searchable lists, explicit add/edit/remove actions and setup status.
  Skills separates Installed, Marketplace and Sources; MCP and CLI forms keep advanced
  options folded away. Shared controls replace custom card layouts, duplicate styles
  and source editors. Edits survive navigation and live theme changes. OAuth captures
  the selected server's credentials before starting and keeps its result with that
  server and URL; a public HTTP response alone no longer claims a token was stored.
  Skill source downloads keep their feedback with the source that started them, and
  marketplace installation status checks that its configured source exists on disk.
- **Models & components library** — one Settings destination separates local model
  files from feature dependencies. Search and filters narrow the lists; global search
  opens a specific model or component. Download progress survives closing and reopening
  Settings, with one operation per model and a retry after failure. Component installation
  keeps its outcome and restart action when reopened, with output behind Installation details.
  Shared catalogue rows replace repeated model forms and unused radio controls.
- **Redesigned Settings workspace** — a resizable window remembers its size, with
  pages grouped into Workspace, Capabilities and System. General has visual light/dark
  theme choices, keyboard-accessible switches and clearer shortcut controls. Theme changes
  apply and persist immediately; the footer explains that other edits save on close.
- **Search Settings** — Ctrl/Cmd+K or Ctrl/Cmd+F searches setting names, English/French
  aliases and old destinations such as Attitudes. Results open the right page, tab and
  advanced section, then focus and highlight the control. Search never indexes entered
  values or changes a provider or mode to reveal a dependent setting. Escape clears the
  search before closing.
- **Live appearance** — switching light/dark updates existing Settings controls, navigation
  icons and chat messages without rebuilding forms, losing edits or restarting work.
  Palette bindings replace fixed color snapshots and disconnect with their widgets.
- **Settings organized by task** — Audio & voice groups devices, processing and speaker
  recognition; Conversation groups voice setup and personality; Privacy & memory owns
  history and session recording. Providers & keys edits each provider credential once,
  with search and masked fields. The duplicated key controls, mirroring and temporary
  secret aliases are removed. Existing saved keys and settings remain compatible.
  Missing audio devices or models retain their selected value when Settings closes.
- **Optional backends that report themselves** — `roomkit-ui --doctor` lists what an
  install carries and the command that completes it, on any console (a Windows cp1252 one
  included) and without touching a running app's log. Settings marks a provider whose
  backend is missing, and a session started with one names the install command in the
  chat.
- **Install optional backends from the app** — Settings → Components lists every
  optional backend, whether this install has it, and installs it (pip, pipx and uv tool
  installs: uv when it is there, else pip, pinned to the running version), with its
  output live, Cancel, and Restart when one needs it. A provider marked "not installed"
  and a session that could not start offer the same Install. A source checkout gets the
  `uv sync --inexact --extra …` command to copy; a frozen build installs nothing.
- **PyPI and Homebrew** — a version tag publishes the wheel to PyPI (Trusted Publishing)
  and, for a notarized macOS build only, a cask:
  `brew install --cask roomkit-live/tap/roomkit-ui`.
- **Wake word** — say an enrolled phrase to open a session. Detection runs locally and
  compares sound to sound (whisper-tiny's encoder, DTW), so the phrase works in any
  language, and nothing leaves the machine until it fires. A guided wizard records the
  phrase normally, quietly and from a distance, then decoys that must not wake it;
  sensitivity is Cautious, Balanced or Responsive; the encoder (~12 MB) downloads from
  Settings → Wake Word. What is said right after the phrase reaches the provider. The
  listener stands down during sessions, dictation and while Settings is open, and the
  microphone is released when the wake word is off. New `wakeword` extra (in `all`).
- **The assistant decides when to speak** (Voice Channel, Settings → AI → Agent) — on
  each turn a classifier judges whether you finished, put it off, asked for quiet or
  spoke to it, and the assistant answers, offers one short sentence or stays quiet; the
  chat says why it stayed quiet. "Just listen" keeps it listening until spoken to by its
  name. The judgments come from OpenAI Decisions, TypeSafe Jev (new `typesafe` extra,
  in `all`) or the conversation model; one that cannot run leaves the assistant
  answering every turn and says so. Off by default: each reply waits for the decision.
- **The assistant thinks while it listens** (Voice Channel, with a speaking decision) — on
  the turns it stays quiet, the conversation model keeps a thought of what is said and
  what the assistant could add; with something worth saying it offers it. Its thoughts
  go to the log.
- **Background work** (Voice Channel, Settings → AI → Agent) — the assistant can hand a
  long request to a task that runs with the same tools while the conversation goes on,
  then speaks its result. "Tasks run on" picks the model: the conversation's, or a
  llama.cpp model set right there (its GGUF and context, Think · LLM's when left empty,
  and thinking, on by default), which keeps the work on this computer while a cloud
  model talks; it loads while the session opens, and the session details list it. A
  task is not given the tools that act on the live conversation or the desktop (hang
  up, the assistant's manner, voices' names, paste). The chat shows when a task starts
  and ends, and an idle session is not hung up while one runs.
- **Hang up when the conversation goes quiet** — optional, after a set delay (15 s by
  default), never during a tool call or while the assistant speaks; the chat says why
  the session closed.
- **Conversation memory** — sessions share a persistent history (roomkit's SQLite
  store, readable by its owner only). The Voice Channel's AI reads it as context,
  realtime providers get a recap of recent exchanges (fenced as a record, unheard answers
  left out), and a `recall_conversations` tool searches all of it. Settings → General →
  "Remember conversations across sessions", on by default.
- **Realtime: Deepgram Voice Agent, ElevenLabs Conversational AI and xAI Grok.**
  Deepgram exposes its STT model, a language picker, the think model, the TTS vendor it
  hosts (Aura, ElevenLabs, OpenAI) with voice and speed, and an opt-in half-duplex mode;
  xAI its server-VAD tuning.
- **Realtime: OpenAI GPT-Live** — a full-duplex voice that listens while it speaks and
  hands reasoning and tool calls to a backend model OpenAI hosts (gpt-5.6-terra by
  default). It uses the OpenAI key.
- **Gemini 3.8 Live options** — a thinking level for
  `gemini-3.8-live-extended-thinking`, transcription options for the family (language
  may change, language hints, custom vocabulary); options a 3.8 model refuses are
  disabled with the reason.
- **OpenAI Realtime reasoning effort and voice speed** in Advanced settings.
- **Agent Skills in realtime sessions**, as in the Voice Channel.
- **Usage in the session bar** — token counts in both modes, with a cost estimate in
  Voice Channel mode from roomkit's model pricing.
- **llama.cpp** as a Voice Channel LLM — a Hugging Face `repo:quant` or a `.gguf` file;
  roomkit downloads a pinned `llama-server` (SHA-256 checked) and the model at first use,
  and the server outlives sessions. New `llamacpp` extra (in `all`).
- **Pocket TTS** — Kyutai's local, CPU-friendly voice in seven languages, with voice
  cloning from a clip. New `pocket-tts` extra (outside `all`: it pulls torch).
- **Azure MAI-Transcribe and MAI-Voice** in the Voice Channel — Microsoft Foundry
  speech, one resource and one key for both. New `azure-speech` extra (in `cloud`).
- **Meta Muse Voice Transcribe** in the Voice Channel — streaming STT that ends each
  turn itself; the speech-recognition language becomes a bias, and optional keywords
  steer it toward names. New `meta-stt` extra (in `cloud`).
- **Who is speaking, with Meta Muse** — with speaker identification on, Muse tells the
  voices apart live, with no enrolment. Click a speaker in the chat to name them; the
  assistant names those who introduce themselves; the first voice of a session is taken
  as yours ("Your name" in Settings → Speakers); "Listen only to primary speaker" lets
  through only the voice carrying your name, and nothing while none does.
- **Barge-in modes** (Voice Channel) — Off, Any speech, or Words only, where "ok",
  "mm-hmm" or "merci" let the assistant go on and other words stop it. The old checkbox
  migrates.
- **Clean speech** (Voice Channel) — the voice and the chat skip emoji, tool JSON the
  model wrote out, its notes to itself and stage directions; on an ElevenLabs model that
  performs audio tags, "[laughs]" still reaches it.
- **ElevenLabs streamed input** — each sentence is synthesized as soon as it is written
  (on by default; v4, v4 Turbo, v2 and v2.5). v4 and v4 Turbo join the model list, and
  v4 becomes the default model (v3 has no streaming; a saved v3 default moves to v4 and
  the chat says so once).
- **"Model thinking" for local LLMs** (vLLM / Ollama, llama.cpp), off by default, so a
  reasoning model no longer thinks for seconds before a spoken reply. On llama.cpp, a turn
  that thinks may fill the context window rather than stop at 1024 tokens, which the
  reasoning could use up before the reply.
- **`smart-turn` extra** — the Smart Turn detector's dependencies, outside `all` and
  shipped in the pre-built binaries. Without it the setting reads "not installed" and a
  session runs without the detector and says so. The detector stays loaded across sessions; "Unfinished Wait (ms)" sets how long an
  unfinished turn waits for more speech.
- **Voice failures in the chat** — a TTS or STT failure, and a turn the LLM could not
  answer (bad key, quota), say why in the chat instead of only in the log.
- **Loading curtain** — a full-window overlay with the current step and a Cancel button
  while a session connects.
- **AEC dump recorder** — `ROOMKIT_AEC_DUMP=<dir>` records what the realtime echo
  canceller sees, for roomkit's offline AEC bench.

### Changed
- **llama.cpp's context is 32,768 tokens by default** (roomkit's was 8,192) — the tool
  declarations alone can fill 23,000 tokens (sixty from one home-automation server), and
  Tool search stays off for a local model. Every recommended model takes it; on a small
  computer the GGUF field and the LLMs tab say when a model no longer fits with it. A
  context set by hand is kept. A prompt still too long now says so in the chat — how
  many tokens it needs and the context holds — and what to change (Context, or Tool
  search), instead of llama-server's raw error.
- **Popup menus** — image attachments, conversation actions and editor context menus
  share the Settings palette, rounded corners, spacious rows and violet selection in
  both themes. Attachment and conversation actions use matching outline icons; the
  composer's menu opens above its button.
- **Breaking: `pip install roomkit-ui` installs the core only** — the window, the
  microphone pipeline with WebRTC echo cancellation, MCP and CLI tools, and no AI
  backend. Each backend is an extra (`anthropic`, `openai`, `gemini`, `deepgram`,
  `elevenlabs`, `gradium`, `azure-speech`, `local-voice`, `llamacpp`, `dictation`,
  `wakeword`, `mcp-apps`, `telemetry`; `cloud` and `all` group them), and
  `pip install 'roomkit-ui[all]'` matches the pre-built binaries. `qwen3-tts`, `neutts`
  and `smart-turn` pin conflicting `transformers` versions and cannot share an
  environment; they and `pocket-tts` stay out of `all`. PySide6-Essentials replaces
  PySide6: QtWebEngine and QtMultimedia come with `mcp-apps`.
- **macOS: one data folder** — models, the wake word, recordings and debug audio join
  skills, speakers and conversations in `~/Library/Application Support/RoomKit UI`. What
  older versions left in `~/.local/share/roomkit-ui` moves there once at startup; a
  folder already at its new home is never overwritten.
- **roomkit `0.24.0` → `0.99.0`**, which brings the new providers, the model and voice
  catalogs, the conversation store, the shared microphone and the MCP servers' skills
  and instructions above. The app absorbs its
  behaviour changes: roomkit's own tool-call timeouts give way to the app's (MCP 60 s,
  each CLI tool its own), the built-ins stay declared when Tool Search activates, failed
  tool calls are raised so every provider reads them as failures (Gemini read a returned
  error as a success), an MCP tool whose name is taken or invalid is left out and named
  in the chat, and a Voice Channel turn the provider refuses transiently is retried twice.
- **mcp `1.x` → `2.0`.** A server is spoken to on the 2026 protocol when it offers it
  (`server/discover`), on the initialize handshake otherwise, as mcp's own client does:
  a server on the 2026 protocol declares its extensions there only. PyYAML, which roomkit
  reads a skill's frontmatter with, comes with roomkit's core.
- **Model lists from roomkit's catalogs** — the realtime model and voice dropdowns (every
  Gemini Live voice, OpenAI's marin and cedar, Aura-2) and the Voice Channel's Claude,
  OpenAI and Gemini lists. A saved id outside the list is kept, never replaced.
- **New defaults** — Claude Sonnet 5.5 (Sonnet 4.5 and 4 retire on 2026-11-30 on the
  Claude API), Gemini 3.8 Flash for the Voice Channel (2.0 Flash left roomkit's
  catalog), and gpt-realtime-2.1 for OpenAI Realtime. A stored retired Claude or Gemini
  default moves once and the chat says so; a deprecated model the user picked is kept
  and flagged at each session.
- **Speaker attribution per utterance** (Voice Channel) — each utterance carries the
  voice heard longest over it, so in primary-speaker mode an unknown voice no longer
  inherits the primary speaker's name and gets answered. The model reads the speakers'
  names once several people talk.
- **Chat** — the assistant's text is typeset without a bubble and rolls out with its
  voice whatever the provider's transcript cadence; a barge-in completes it at once with
  an "— interrupted" mark; realtime replies stream in as partial transcriptions; new rows
  fade in.
- **The watchdog nudges unanswered speech, not silence** — a user pausing to think no
  longer gets the model apologising for connection trouble.
- **`end_conversation` fires only on an explicit goodbye** — a user saying they are off
  to eat no longer has the session ended on them.
- **The microphone's DSP runs off the Qt thread** — AEC, denoiser, VAD and diarization
  run on a roomkit worker thread in both modes, so a slow stage no longer stalls the UI.
- **Settings say what they do** — recordings are unencrypted WAV files, and speaker
  identification works in Voice Channel mode only.
- **Faster CLI tool start** — `--help` probes are cached for the app's lifetime and stop
  spawning at the byte cap (`gh` at depth 3: 215 processes on the first session start,
  now 51, and none after).
- **The focus ring shows for keyboard navigation only**, drawn without clipping.
- **Releases run CI first** — a tag ships nothing until lint, bandit, mypy, the tests and
  the Windows import check pass on that commit, and a tag that disagrees with the project
  version is refused. CI runs the locked ruff and bandit, and mypy against the project
  environment.
- Oversized modules split by responsibility (realtime provider builders, settings
  secrets, skills, MCP App widget, model downloads, the engine's start and teardown
  steps), with no behaviour change.

### Removed
- **Speaker diarization and primary-speaker mode in realtime sessions** — under roomkit
  0.96.1 they never worked there (no speaker label reached the app, and the audio reached
  the provider at the wrong rate). A realtime session with diarization enabled runs
  without it and says so; Voice Channel mode is unchanged.

### Fixed
- **Voice fixes from roomkit 0.101** — on a Mac's speakers, the start of an answer no
  longer comes back through the microphone: the echo canceller is told the delay the
  devices' clocks give, as browsers tell it, where it was told 296 ms for 42. With Meta
  Muse telling voices apart, the assistant's own voice is no longer answered as someone
  else's. An answer no longer cuts the one playing: it waits for it, and words taken for
  an answer's echo no longer interrupt the next. The assistant no longer takes back a
  right answer because the tool digest showed too little of the result, and says once
  that background work is under way.
- **The assistant says RoomKit UI runs on Windows too** — `get_roomkit_info` said Linux
  and macOS only.
- **Checkboxes and number fields in Settings** — every plain checkbox (audio capture
  stages, barge-in, tool use, ElevenLabs streaming, the Agent tab, CLI tools) is now the
  same switch as the rest of Settings, dimmed when unavailable and ringed with the
  keyboard focus, instead of a bare square. Number fields (the idle hang-up delay,
  Tool search, CLI help depth and timeout) get their own up/down steppers inside the
  frame, no longer cut off on the right.
- **macOS dictation paste feedback** — a System Events timeout now explains that the
  transcript was copied and can be pasted manually, with the Accessibility and
  Automation settings to check. No automatic retry risks inserting it twice; an
  unsuccessful clipboard copy is reported separately and skips the paste entirely.
- **Streaming dictation latency** — Kroko, other local streaming models and Deepgram
  process speech during capture, then finalize the last words when recording stops.
  The message microphone no longer forces them into batch mode. Local models load
  before recording; streaming models stay warm between completed dictations with
  unchanged settings, avoiding a model reload for every message.
- **A dropped speech recognition stream is a notice, not an error** — when a streaming STT
  dropped (Meta's "backend temporarily unavailable"), the chat showed a raw error while
  roomkit retried the stream. It now says "Speech recognition dropped and is
  reconnecting", and once Meta's voice labels start over, that a click on a voice's name
  names it again.
- **The app no longer freezes as a Live session opens** — the session-start sound played
  through QtMultimedia, whose call held Python's lock down into CoreAudio while the
  session's audio callback held CoreAudio's lock and waited for Python's: the window
  stopped on "Getting ready" (seen going from a typed conversation to Live). The session
  and dictation sounds now play through PortAudio, as the session's audio does.
- **A spoken reply around a tool call shows each part once** — since the sentence said
  before a call is spoken before it, the chat showed it three times: in its own entry, again
  at the head of the words after the call, and once more in the reply's final, opened
  below a background-task notice. A tool row or a notice inside a reply now closes its
  entry, and the next one shows only the words that follow.
- **Background work is in the logs** — the session log says where the tasks run, and when
  each starts (on which channel, what it was asked) and how it ended.
- **Voice Channel fixes from roomkit 0.100** — the assistant's own voice, heard back while
  the echo canceller is still learning the room at the start of a session, no longer cuts
  its first reply or shows as your words. The sentence said before a tool call is spoken
  before the call, not joined to the next one. Acknowledgements such as "ouh", "ah bon" or
  "right" let the assistant go on under "Words only" barge-in. ElevenLabs v4 no longer
  fails a reply on an audio tag sent alone (`input_text_empty`).
- **MCP App output in conversation history** — preserve the tool's page alongside its
  input, result and the data fetched by the page itself. Restore them when reopening
  a conversation or restarting the app, including views that use `tools/call` to
  read display data such as `get_screen_data` for the dice tray.
  Ending a session keeps its output visible. History does not reconnect servers or
  rerun tools; private output stays in memory and navigation releases web resources.
- **Crash opening MCP App output** — menu styling now uses Qt's widget style hook
  instead of a Python application event filter that crashed while WebEngine created
  internal request objects. Rounded menus, editor actions and live themes are preserved.
- **Camera permission when running from source on macOS** — a camera-only helper
  uses a cached app bundle so Qt can ask macOS for access on the first photo request.
  The main app keeps its original executable and Keychain identity, avoiding repeated
  password prompts for saved API keys. The helper never reads settings or secrets.
  A launch problem is no longer presented as a permission refusal; genuine refusals
  show a compact explanation and a button opening the camera privacy settings.
- **Earlier history shows only conversation messages** — import uses RoomKit's
  `get_conversation()` instead of the raw event list. Existing imported snapshots
  are repaired once, retaining subsequent Live exchanges and tool results; source
  events remain intact. Lifecycle/system events also stay out of recall context.
- **The conversation area no longer goes blank or shows a shifted copy of the window**
  after a few MCP Apps (macOS) — the chat container was given a native window handle at
  startup, for Qt 5's native web view. Qt 6's web view renders through a QQuickWidget,
  which breaks under a native ancestor (QTBUG-40765). The chat now holds no native
  window.
- **A tool's interactive app no longer arrives under a fade** — an MCP App row faded in
  for 220 ms and its result usually arrives within 50, so its web view (a QQuickWidget,
  which Qt does not support under a graphics effect) was created under the fade. The row
  now appears at once when an app attaches to it.
- **Voice Channel replies and tool calls are no longer cut off** — every cloud LLM turn
  (Claude, Gemini, OpenAI) now gets 16k output tokens instead of roomkit's 1024. Claude
  5.x and Gemini 3.x reason when nothing is set, and their reasoning counts against that
  budget: replies stopped mid-sentence, a round of tool calls lost its last call
  ("Provider cut tool call"), and the assistant fell silent for 10 to 20 seconds while it
  ran out. Local models keep their server's budget.
- **Numeric fields in Settings on Linux** — spin boxes reserve enough height for
  their text and avoid applying input padding twice to their internal editor.
- **No more "Channel ai not found in registry" in realtime sessions** — the durable room
  kept the LLM channel a Voice Channel session had bound, and every realtime event was
  routed to it. A session now unbinds what it does not serve when it opens the room.
- **Realtime (Gemini, OpenAI Realtime, xAI, ElevenLabs): the assistant no longer cuts
  itself off** — roomkit's pipeline paused the echo canceller at the end of every reply;
  resumed at the next one, it took seconds to cancel again, and the provider heard its
  own voice as the user speaking. The canceller now stays on for the whole session, as
  the transport already keeps its own (Deepgram, GPT-Live, Voice Channel): roomkit 0.98
  keeps it running between replies itself.
- **A new session no longer takes up the last one** — the Voice Channel's AI read the
  durable room as its conversation, so at the first "hello" it went on with what the last
  session left open (an apology for ending it), and each such answer, stored, fed the next
  session. It now reads only the current session's turns and, as in realtime, gets past
  ones as a recap quoted as the past, to bring up only when the user does. The recap no
  longer drops out of a realtime prompt on an attitude change.
- **Realtime: a cut reply is no longer shown twice** — Gemini writes its reply ahead of
  its voice and sends the whole transcript after the barge-in, which opened a second
  entry repeating it. What a provider still sends of a cut reply stays out of the chat,
  and the cut entry keeps what the time spoken had said (roomkit reports no played
  position for realtime yet).
- **Voice Channel: a reply cut off by a barge-in is shown once, as far as it was heard**
  — speaking over the assistant marked its reply interrupted, then showed the whole
  reply again in a second entry. The cut now follows roomkit's barge-in, so speech it
  lets through leaves the reply whole. The entry keeps what had been said (estimated from
  the audio played), ends on a whole word and is marked "— interrupted". Barge-in moves
  to the Listen · STT tab: what it can do depends on the STT.
- **Voice Channel: every sentence no longer heard and answered twice** — attaching the
  voice channel opened a microphone session on its own, next to the app's, so each
  sentence went through two captures and two STT streams and every reply played twice.
  Dictation did the same. There is now one session, the app's.
- **Streaming STT streams close properly** — under the app's event loop, a stream left to
  drop an echo printed "async generator ignored GeneratorExit" and kept its websocket
  open; the loop now closes it.
- **A backend not installed is no longer logged as a crash** — a session started on one
  logged a traceback and an "Engine error"; it now logs one line and says in the chat
  what is missing. The GTCRN denoiser, diarization and a turnless STT's VAD no longer
  stop a session when local speech is missing: they are left out, and the chat says so.
- **A quieter start without the optional extras** — no ERROR lines for global hotkeys
  without pynput (one info line), no warning for MCP App views without QtWebEngine, and
  no font-alias warning on macOS: the window and the chat use the platform's UI font,
  code and logs its fixed-width font. "Not installed" now points to Settings →
  Components rather than a pip command that was wrong for uv tool and source installs.
- **An MCP server left blank no longer fails every session** — "Add server" then
  closing Settings saved an empty entry, launched as "" with a traceback. A blank entry
  is not saved; one without a command or URL, or whose command cannot run, is one line.
- **Less noise in the console** — no roomkit warning about the conversation store at
  every session, no "Not moving … cache" at every start on a Mac that had both caches,
  and the end-of-session cleanup detail at debug.
- **Anthropic, Gradium, Qwen3-TTS, NeuTTS and Deepgram transcription work** — v0.2.1
  declared no dependency for them, so they were dead in every install, the binaries
  included. Each now has its extra.
- **A session with MCP servers no longer hangs in "stopping"** — each server is closed
  in the task that opened it.
- **Stopping a session that is still connecting stops it** — the audio device is
  released, and a failed start finishes its teardown before reporting the error.
- **The mute button silences the microphone in Voice Channel mode**, and a mute pressed
  while connecting holds once the session opens.
- **A session's end no longer cuts the app's other connections** — an MCP OAuth login,
  a skill install or a model download in progress.
- **A second session with diarization no longer fails at start.**
- **Session recording writes its WAV files again.**
- **A WebRTC echo canceller that cannot load no longer ends every session** — the
  session runs half-duplex and says so.
- **Linux release: the WebRTC AEC library is bundled** — the v0.2.1 Linux build shipped
  without it.
- **The realtime retry without MCP tools runs only when the provider refused them**, on
  freshly built audio — a transient error no longer disables MCP, and the retried session
  keeps its echo canceller.
- **The session's own TTS and cloud STT are closed at its end** — after a Piper session,
  an ElevenLabs or Gradium TTS kept its client, and so did every Gradium or Deepgram STT.
- **A new reference voice reaches Qwen3-TTS and NeuTTS** without restarting the app.
- **`set_attitude` no longer blocks on the keyring mid-conversation**, nor raises a
  Keychain prompt there.
- **The hint for a local model without tool support shows again.**
- **Esc no longer discards every change in Settings.**
- **An API key edited on any tab is the one saved**, an emptied one included; the copies
  of a shared key stay in sync as you type.
- **Settings keep the Voice Channel models** after a visit in realtime mode, keep a pick
  when its tab is revisited, and keep a saved model the dropdown does not list.
- **The Settings dialog is destroyed when it closes** — each open leaked the previous
  dialog with its pages and its audio-preview player.
- **Dropdown arrows are visible again**, and the skills marketplace buttons keep their
  style.
- **Dictation: a press while starting or stopping no longer races it** — the microphone
  no longer keeps streaming to a billed session while the tray says idle.
- **Paste on Windows** — dictation and the paste tool write the clipboard and type
  Ctrl+V through the Win32 API; they failed asking for xclip.
- **Paste on X11 tells terminals apart** — every window was taken for a terminal and got
  Ctrl+Shift+V. A refused paste keystroke is reported instead of "ok".
- **A modifier hotkey used in a chord no longer toggles** (Right-Cmd+C copied and toggled
  dictation); an unparseable hotkey is reported instead of crashing at launch.
- **Speaker enrolment records on the configured microphone**, not the system default.
- **MCP stdio servers find `npx`, `uvx` and `node` on a macOS Dock launch.**
- **An MCP server that pages its tool listing keeps all its tools** — only the first page
  was read.
- **CLI tools survive non-UTF-8 output, and a timed-out call no longer hangs on a held
  pipe**; on Windows the process tree is killed.
- **An MCP App whose session ended while it loaded is dropped** instead of raising on a
  later result; tearing a widget down no longer warns about a released profile.
- **The latest skills.sh search wins**, and an install survives the grid re-rendering.
- **Skills with a list-valued `name` or `license`** load with text values.
- **A failed skill re-clone keeps the installed skills.**
- **Model downloads give up on a stalled connection** (30 s), espeak-ng data is no longer
  taken as complete after a partial download, and a model downloads once even when
  Settings is reopened mid-download.
- **macOS and Windows render on the GPU again** — the OpenGL probe disabled it outside
  Linux. Linux no longer forces software GL when OpenGL works.
- **The released macOS app carries the project version and a stable bundle identifier**
  instead of PyInstaller's defaults.
- **The VAD speech pad placeholder shows roomkit's 1000 ms default.**

### Security
- **MCP Apps can no longer read local and LAN services** — `--disable-web-security` is
  gone, so the same-origin policy applies again, and a request or an opened link is
  judged on the host as a browser reads it: numeric IPv4 forms, CGNAT and private
  addresses embedded in IPv6 count as private, and a name must resolve only to public
  addresses.
- **CLI tool env secrets go to the keyring**, as MCP servers' do. More secret names are
  recognised (APIKEY, PAT, BEARER, PWD, PASSPHRASE, DSN, DATABASE_URL…), and a URL that
  carries credentials is a secret whatever its variable is called. Plain-text values an
  older version saved migrate on load.
- **A secret saved while the keyring was locked stays saved** — it no longer reverts to
  the previous value once the keyring unlocks.
- **MCP OAuth tokens are bound to the server URL they were issued for** — changing a
  server's URL no longer hands its tokens to the new host.
- **Temporary API-key fields are never persisted** — saving Settings could leave a copy of
  a key in plaintext QSettings.
- **Skill git runs safely** — through the app's child-process runner, with `--` before
  the URL, bounded in time, never prompting, never acting on an enclosing or inherited
  repository (`GIT_DIR` and friends are dropped).
- **Well-known skills are fetched over https only**, redirects included, with the
  per-file and per-skill caps enforced while streaming.
- **Downloads are checked** — Smart Turn and the wake-word encoder are pinned to a commit
  and a SHA-256, and every download is held to its announced size.
- **The CLI Tools page says what declaring a CLI grants** — any arguments the assistant
  chooses, run with the user's permissions, without asking.
- **The Homebrew cask is published only for a notarized app** (`xcrun stapler validate`).

## [0.2.1] - 2026-07-15

### Fixed
- **Windows: crash on startup** with `ModuleNotFoundError: No module named
  'resource'`. `cleanup.py` imported the Unix-only `resource` module at module
  scope, and `engine` imports `cleanup` on the way up, so a CPU-logging
  diagnostic took the whole app down before a window opened. The import now
  lives in the one function that uses it. Thanks @GeneraI44 for the report and
  the diagnosis ([#2](https://github.com/roomkit-live/roomkit-ui/issues/2)).
- **Windows: `AttributeError` when a CLI tool is killed.** `os.killpg` and
  `os.getpgid` are POSIX-only, so the lookup raised `AttributeError`, which the
  `OSError` catch around the call never covered. A CLI tool timing out, or a
  session tearing down with a child still running, hit it. Windows has no
  process group to signal — `start_new_session` is ignored there — so the
  child is killed on its own.

### Changed
- CI runs an import smoke test on `windows-latest`. Every other job runs on
  Linux, where both APIs above resolve, and the Windows artifact shipped
  unexecuted.

## [0.2.0] - 2026-07-15

### Added
- **CLI tools** — declare a local binary once in Settings → CLI Tools and the voice
  agent can run it. One tool per binary rather than one per subcommand: the binary's
  `--help` is probed and seeded into the tool description, so the model composes the
  argv itself. Click/Typer, Rich boxes and Cobra help layouts are parsed; a CLI with
  bespoke help still works and the model explores it through `--help`.
- **Environment variables for CLI tools** — a dedicated `Env` field (`KEY=VALUE`, one
  per line) for a CLI that needs one set. The command field is not a shell, so the
  `FOO=1 mycli` spelling never worked there. Variables reach the `--help` probe as
  well as dispatch, and the field reports the names it will set and calls out any
  line it ignored.
- **skills.sh marketplace search** and well-known source installation.

### Changed
- **Skills marketplace is skills.sh**, replacing ClawHub.
- **roomkit `0.10.0` → `0.24.0`**, consumed from PyPI, with all private-API reaches
  dropped.
- Tool grouping derives from each tool's source instead of being inferred from tool
  counts.

### Fixed
- `ON_TRANSCRIPTION` crash and a silent twin regression left by the partial 0.10.0
  migration: transcription hooks receive an event object, not a string.
- Wrong realtime-session retry, caused by a `has_mcp` boolean that a third tool
  source made lie.
- Flaky `hdiutil` DMG creation ("Resource busy") on GitHub macOS runners.

### Security
- **Secrets in the platform keyring** — API keys and OAuth tokens move to macOS
  Keychain, Windows Credential Manager, or Linux Secret Service, with an encoded
  QSettings fallback when no backend is usable.
- MCP server secrets and routing protected.
- MCP stdio config parsing hardened.
- MCP app web sandbox hardened, and MCP app tool calls restricted.
- Reduced sensitive default logging.

## [0.1.6] - 2026-06-11

### Added
- pytest suite and a CI test job.
- Project docs, and `uv.lock` tracked.

### Changed
- **roomkit `0.7.0a16` → `0.10.0`**.
- Oversized modules split along responsibility seams.
- Control-bar buttons made keyboard-accessible.
- Silent `except: pass` replaced with debug logs; `EngineState` enum introduced.

### Fixed
- Realtime barge-in: pipeline-only AEC, and no denoiser on the realtime mic path.
- Chat auto-scroll lag; MCP servers connect in parallel with a 10s timeout.
- Re-entrancy races, event-loop blocking, memory leaks, and resource cleanup.
- Invalid `QSG_RHI_BACKEND=sw` removed.

### Security
- Skill, model and MCP input paths hardened.

## [0.1.5] - 2026-02-24

### Added
- **Voice Channel STT/LLM/TTS tabs** — dedicated settings pages for each pipeline
  stage, with OpenTelemetry log suppression.
- **VAD advanced settings** — smart-turn detector UI and telemetry page.
- **Audio Debug page** — pipeline taps, recording controls, and file browser.
- **Speaker diarization** — enrollment UI, primary speaker mode, pipeline refactor.
- **Deepgram STT** for voice channel and dictation modes.
- **ElevenLabs TTS** for voice channel mode.
- **Gradium STT/TTS** with streaming chat bubbles and voice error surfacing.
- **ClawHub skills** integration, and **Agent Skills** for voice channel.
- **OAuth2 authentication** for MCP HTTP servers.
- **Attitudes** — shown in the session header, preserved across reconnects, with a
  `list_attitudes` built-in tool.
- **Gemini advanced settings** panel with `provider_config` passthrough.
- **OpenAI advanced settings** with a transport-based sub-module refactor.
- **`paste_text` tool** for agent-initiated text insertion.
- **`end_conversation` tool**; `set_attitude` restricted to known names.
- **Dictation sounds**, red dot badge, and L/R hotkey distinction.
- **macOS code signing and notarization**; sherpa-onnx bundled in the DMG, with
  generic modifier hotkeys via NSEvent.

### Changed
- **roomkit `>=0.6.0`** from PyPI.
- Package `room_ui` renamed to `roomkit_ui`.
- `settings_panel.py` split into a `widgets/settings/` package; `ai_page.py`
  refactored into transport-based sub-modules.

### Fixed
- Chat bubble `RuntimeWarning` on deleted Qt objects.
- Security, bug and resource-leak issues from code review.
- Migration from the deleted `LocalAudioTransport` to `LocalAudioBackend`
  (roomkit 0.5.0+).
- Paste from the bundled app, using AppleScript instead of CGEventPost.
- Crash on settings close caused by a pynput CGEventTap restart on macOS.
- macOS Accessibility permission request and error messaging; Accessibility and
  Input Monitoring are prompted for only on first launch.
- Skills card layout, model caching across sessions, and event-loop freeze.

## [0.1.4] - 2026-02-12

### Added
- **MCP Apps** — embedded MCP App UIs via `QWebEngineView` with a pill-shaped control
  button, and a JSON-RPC bridge for app-initiated tool calls back through MCP.
- **Global hotkey** to toggle the assistant session (NSEvent on macOS, pynput
  fallback), plus a tray status dot and notification sounds.
- Loading status messages during voice channel startup (STT, TTS, MCP, connect).
- Unified VU meter via audio level hooks, for both voice modes.

### Changed
- `engine.py` split into focused modules (`cleanup.py`, `hooks.py`,
  `builtin_tools.py`).
- Friendly error messages instead of raw WebSocket error codes, and an actionable
  message for audio interruptions.
- CODE_OF_CONDUCT, CONTRIBUTING guide and LICENSE added.

### Fixed
- JS errors from MCP Apps shown inline in the widget.
- CORS blocking MCP App ES-module imports from esm.sh.
- mypy errors across `mcp_app_widget.py`, `main_window.py`, `hotkey.py`,
  `model_manager.py`.

## [0.1.3] - 2026-02-11

### Added
- **Voice Channel mode (STT → LLM → TTS)** — local sherpa-onnx STT and TTS with text
  LLM providers (Anthropic Claude, OpenAI GPT-4o, Google Gemini), full tool calling
  for built-in and MCP tools, and a barge-in toggle.
- **Local AI models** — model manager with downloadable STT, TTS and VAD models,
  GTCRN denoiser support, and GPU/CPU inference device selection.
- Session info bar showing the active provider, model and tools.
- MCP server enable/disable and list navigation.
- Separate AI Models catalog page; settings auto-save on close.

### Fixed
- 100% CPU spin after MCP server hangup, and MCP subprocess leak on hangup/Ctrl+C.
- AEC + denoiser pipeline configuration, passed to both backend and pipeline.
- Hook registration (SYNC execution + `HookResult.allow()`).
- STT language/translate parameter passthrough, and batch STT flush.
- Tray click behaviour, and CI quality checks.

## [0.1.2] - 2026-02-10

### Added
- **MCP tool support** — built-in date/time tools and an extensible tool framework.
- **System-wide STT dictation** from any app.
- **Markdown rendering** in chat bubbles, and **dark/light theme** support.
- **Redesigned control bar** with single-key hotkeys.
- **macOS support** — AEC, clipboard paste, hotkey, file logging, codesigning.

### Changed
- Redesigned settings panel layout on macOS, and wider chat bubbles.
- pynput replaced with CGEventTap / NSEvent monitor for more reliable macOS global
  hotkeys.
- Assets moved into the package for reliable path resolution.
- SIGINT handled for clean Ctrl+C shutdown.

### Fixed
- Paste going to the wrong app — own process is no longer saved as frontmost.
- STT toggle getting stuck, and STT session cleanup leaving ghost VAD events.
- Cleanup race condition with the NSEvent monitor.
- Missing `type` field for OpenAI Realtime API tool definitions.
- Build script now uses `uv run` for pyinstaller; certifi added for macOS packaging.
- Engine errors surfaced in the UI.

## [0.1.1] - 2026-02-10

### Added
- App icon, ad-hoc codesigning, and macOS Gatekeeper documentation.

## [0.1.0] - 2026-02-10

### Added
- Initial release: RoomKit UI desktop voice assistant, with a cross-platform build
  script and a GitHub Actions workflow.

[Unreleased]: https://github.com/roomkit-live/roomkit-assistant/compare/v0.5.0...HEAD
[0.5.0]: https://github.com/roomkit-live/roomkit-ui/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/roomkit-live/roomkit-ui/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/roomkit-live/roomkit-ui/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/roomkit-live/roomkit-ui/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/roomkit-live/roomkit-ui/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/roomkit-live/roomkit-ui/compare/v0.1.6...v0.2.0
[0.1.6]: https://github.com/roomkit-live/roomkit-ui/compare/v0.1.5...v0.1.6
[0.1.5]: https://github.com/roomkit-live/roomkit-ui/compare/v0.1.4...v0.1.5
[0.1.4]: https://github.com/roomkit-live/roomkit-ui/compare/v0.1.3...v0.1.4
[0.1.3]: https://github.com/roomkit-live/roomkit-ui/compare/v0.1.2...v0.1.3
[0.1.2]: https://github.com/roomkit-live/roomkit-ui/compare/v0.1.1...v0.1.2
[0.1.1]: https://github.com/roomkit-live/roomkit-ui/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/roomkit-live/roomkit-ui/releases/tag/v0.1.0
