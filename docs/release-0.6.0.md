# roomkit assistant 0.6.0 release plan

**Hold the tag until audio ducking is integrated and tested.** Version 0.6.0
introduces the new package name and a one-time upgrade package for existing
RoomKit UI installations. The Qwen3-TTS dependency update can ship separately.

[Draft changelog](../CHANGELOG.md#unreleased) · [Previous release](https://github.com/roomkit-live/roomkit-assistant/releases/tag/v0.5.0)

## Audio ducking before release

- The integration is in: **Lower other apps** in Settings → Audio & voice →
  Devices, through RoomKit's audio focus and the
  [SystemDucking provider](https://github.com/roomkit-live/roomkit-devices/blob/162f30b340202c918aeb12823afdb5d4ece035ff/python/roomkit_devices/focus.py)
  (`audio_focus.py`). Its tests pass against the locked RoomKit 0.121, where the
  switch says what is missing, and against RoomKit and RoomKit Devices main.
- Publish RoomKit 0.122 and a RoomKit Devices release with `SystemDucking`
  (`roomkit-devices[call]==0.2.0` lacks `OutputDucker`). Then raise the
  constraints to `roomkit>=0.122` and `roomkit-devices[call,focus]` at that
  release, and refresh `uv.lock` with them. Verify the public wheels on Apple
  silicon and record the final behavior in the changelog.
- Play music and start each Live mode. Check that the music gets quieter,
  the assistant stays at full volume and the music returns to its original
  level after hangup or a failed start. Repeat with audio capture permission
  denied and after switching outputs. Check that typing and joining a call
  leave the other apps at their original volume.

## Upstream work

| Dependency | Required for | Release status |
| --- | --- | --- |
| roomkit | Core and providers | The candidate before ducking uses [0.121.0 on PyPI](https://pypi.org/project/roomkit/0.121.0/). |
| roomkit-tools | Every install | [0.4.0 on PyPI](https://pypi.org/project/roomkit-tools/0.4.0/) is the first release with the folder event source and `reported_events`. |
| roomkit-auth | OpenAI, cloud, all and dev | [0.2.0 on PyPI](https://pypi.org/project/roomkit-auth/0.2.0/) includes Python sign-in and keychain support. |
| roomkit-devices | Apple silicon call audio | [0.2.0 on PyPI](https://pypi.org/project/roomkit-devices/0.2.0/) matches both GitHub release files. The wheel digest is `08854bd8aea79d66b26f788d527dc0322fe06f4332beca28ba436eb5f0ab51db`. A fresh installation with the `call` extra and RoomKit 0.121.0 passed 43 tests. Install the virtual microphone driver separately. |
| qwen-tts | Optional Qwen3-TTS voice | Only an explicit `qwen3-tts` install pulls in this package. The core, `[all]` and desktop builds exclude it. Version 0.1.1 pins Transformers 4.57.3 and Accelerate 1.12.0 and requires Gradio. |

## Candidate checks before audio ducking

- Desktop event reports now come from roomkit-tools' folder event source,
  which samples only regular files directly in the chosen directory. The app
  reads a notification's text from one regular file, never through a link,
  checked on its open descriptor against the observed size, within a bounded
  buffer. Delivery logs omit filenames and notification text.
- The assistant requires MCP 2.2.0 or later and currently locks 2.3.0. The lock
  includes the desktop build tools. The 2026-12-11 OSV audit returned 79 raw
  records across Accelerate, orjson, Pillow and Transformers on the Qwen path.
  None matched the package versions exported for core, `[all]` or desktop.
  Use `uv export --locked` for each profile when comparing with the full
  audit. Even with `--no-extra qwen3-tts`, the audit reports Transformers
  4.57.3 through Vui's conditional dependency. Both Vui alone and the
  desktop build resolve to 5.27.0.
  [MCP redirect advisory](https://osv.dev/vulnerability/GHSA-5h93-6whr-6q8j) · [OAuth advisory](https://osv.dev/vulnerability/GHSA-qx49-fqc8-xw99)
- The project dialog installs Codex ACP 2.13.0 and Claude Code ACP 0.117.0.
  Both negotiated ACP in a disposable project and returned their version,
  model, effort and mode choices. The adapter install smoke test and npm audit
  used these exact versions.
- The assistant and migration wheels and source archives passed strict Twine
  checks. With public PyPI dependencies, the upgrade from `roomkit-ui==0.5.0`
  and the core and `[all]` installs passed on Apple silicon, Windows x86_64
  and Linux x86_64. Both command names report 0.6.0 with RoomKit 0.121.0.
  The complete install imports Qt WebEngine and the OpenAI sign-in bindings.
  On macOS, `uv tool upgrade roomkit-ui` with both candidate wheels available
  locally also preserved `[all]` and the old command.
  [Initial verification](https://github.com/roomkit-live/roomkit-assistant/actions/runs/48867942895)
  · [Verification after desktop context](https://github.com/roomkit-live/roomkit-assistant/actions/runs/48892836339)
- On [be2ce24](https://github.com/roomkit-live/roomkit-assistant/commit/be2ce245c30e8f930131c7300ac92e642cf72c54),
  2,084 tests passed and two were skipped on Apple silicon with Python 3.12.14.
  On Linux, 2,069 passed and 17 were skipped. The optional weights module
  passed all ten tests when rerun with Hugging Face Hub installed. The other
  macOS skip targets an older RoomKit API.
  Ruff, mypy and Bandit passed.
  [Tests and desktop builds](https://github.com/roomkit-live/roomkit-assistant/actions/runs/48892235253)
- The earlier local Mac build ran `--doctor` with Smart Turn and MCP Apps
  available. The ad hoc signature and DMG checksum verified.

## Final release steps

1. After ducking lands, rebuild both Python packages and check the wheels
   and source archives with `twine check --strict`. Run the PyPI workflow
   in `verify-only` mode on the final candidate. It checks the old-name
   upgrade, core, `[all]` and `--doctor` with public dependencies on macOS
   arm64, Linux and Windows. Repeat the full Qt suite, Ruff, mypy, Bandit,
   the dependency audit and the desktop Build workflow.
2. Test the Mac app upgrading an old profile with keychain consent
   granted and refused. With the RoomKit Microphone driver installed, exercise
   both voice modes, microphone and meeting audio, captions, interruption and
   echo. Delegate from text and voice, handle an ACP approval while talking
   and verify the summary returns to the originating conversation after hangup.
3. Date the changelog, add its version comparison and confirm Trusted
   Publishing for the renamed project and publishing access for the old
   name. The tag starts separate PyPI and desktop workflows. Verify the
   assistant installs publicly before uploading the one-time bridge.
   Check the GitHub release notes and all three assets. The macOS build uses
   an ad hoc signature. Homebrew publication requires a notarized app.
   [PyPI workflow](../.github/workflows/release.yml) · [Desktop and Homebrew workflow](../.github/workflows/build.yml) · [Migration package](../packaging/roomkit-ui/pyproject.toml)

## Qwen3-TTS follow-up

The optional voice depends on versions affected by advisories for model
checkpoint handling. [Transformers](https://osv.dev/vulnerability/PYSEC-2025-217)
· [Accelerate](https://osv.dev/vulnerability/PYSEC-2026-3804)

When upstream supports patched dependencies, refresh the lock and rerun
`uv audit --locked`. Check the Qwen3-TTS and Smart Turn installations in
separate environments and test a local voice turn with each. Keep the
dependency conflict until their Transformers requirements are compatible.
