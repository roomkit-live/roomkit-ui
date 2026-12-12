# roomkit assistant 0.6.0 release checks

Version 0.6.0
introduces the new package name and a one-time upgrade package for existing
RoomKit UI installations. The Qwen3-TTS dependency update can ship separately.

[Changelog](../CHANGELOG.md#060---2026-12-11) · [Previous release](https://github.com/roomkit-live/roomkit-assistant/releases/tag/v0.5.0)

## Audio ducking

- **Lower other apps** in Settings → Audio & voice → Devices uses RoomKit's
  audio focus and the
  [SystemDucking provider](https://github.com/roomkit-live/roomkit-devices/blob/v0.3.0/python/roomkit_devices/focus.py)
  (`audio_focus.py`). The app requires RoomKit 0.122.0 and RoomKit Devices
  0.3.0 (`[call,focus]`), both on PyPI, and `uv.lock` resolves them.
- Play music and start each Live mode. Check that the music gets quieter,
  the assistant stays at full volume and the music returns to its original
  level after hangup or a failed start. Repeat with audio capture permission
  denied and after switching outputs. Check that typing and joining a call
  leave the other apps at their original volume.

## Upstream work

| Dependency | Required for | Release status |
| --- | --- | --- |
| roomkit | Core and providers | [0.122.0 on PyPI](https://pypi.org/project/roomkit/0.122.0/) adds the audio focus (RFC §12.13). |
| roomkit-tools | Every install | [0.4.0 on PyPI](https://pypi.org/project/roomkit-tools/0.4.0/) is the first release with the folder event source and `reported_events`. |
| roomkit-auth | OpenAI, cloud, all and dev | [0.2.0 on PyPI](https://pypi.org/project/roomkit-auth/0.2.0/) includes Python sign-in and keychain support. |
| roomkit-devices | Apple silicon call audio and lowering other apps | [0.3.0 on PyPI](https://pypi.org/project/roomkit-devices/0.3.0/) matches both GitHub release files. The wheel digest is `2906fa80b7b7903ab434e75e835353cc8ad70743043548e2542ed23f8bf24376`. A fresh installation with the `call` and `focus` extras and RoomKit 0.122.0 passed 67 tests. Install the virtual microphone driver separately; the one from 0.1.0 still works. |
| qwen-tts | Optional Qwen3-TTS voice | Only an explicit `qwen3-tts` install pulls in this package. The core, `[all]` and desktop builds exclude it. Version 0.1.1 pins Transformers 4.57.3 and Accelerate 1.12.0 and requires Gradio. |

## Candidate checks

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
- The [candidate with audio ducking](https://github.com/roomkit-live/roomkit-assistant/commit/41bbd7738f97a31735e6d60fdd69c18d38aa0593)
  passed 2,102 tests on Apple silicon with Python 3.12.14 and
  [2,087 on Linux](https://github.com/roomkit-live/roomkit-assistant/actions/runs/48922386025).
  Two tests were skipped on macOS and 17 on Linux. The optional weights module
  passed all ten tests with Hugging Face Hub installed separately. The other
  macOS skip targets an older RoomKit API. Ruff, mypy and Bandit passed.
- Both wheels and both source archives passed `twine check --strict`. On
  Apple silicon, `uv tool upgrade roomkit-ui` with the candidate wheels
  upgraded 0.5.0 and preserved the `[all]` components and original command.
  The upgraded tool loaded the audio focus with Devices 0.3.0.
- The [installation checks](https://github.com/roomkit-live/roomkit-assistant/actions/runs/48926014535)
  cover the upgrade, core and `[all]` with public dependencies on macOS,
  Linux and Windows. The [desktop builds](https://github.com/roomkit-live/roomkit-assistant/actions/runs/48926014155)
  use the locked `[all]` and `smart-turn` extras.

## Manual checks

Test the Mac app upgrading an old profile with keychain consent granted and
refused. With the RoomKit Microphone driver installed, exercise both voice
modes, microphone and meeting audio, captions, interruption and echo.
Delegate from text and voice, handle an ACP approval while talking and
verify the summary returns to the original conversation after hangup.

## Publication order

1. Tag `v0.6.0` to start the [PyPI workflow](../.github/workflows/release.yml)
   and [desktop workflow](../.github/workflows/build.yml).
2. Check that `roomkit-assistant==0.6.0` installs from PyPI before publishing
   the one-time [migration package](../packaging/roomkit-ui/pyproject.toml).
   Verify an upgrade from `roomkit-ui==0.5.0` using the public packages.
3. Check the GitHub release notes and the three downloads. Verify the macOS
   disk image and the app's ad hoc signature. Homebrew publication requires
   notarization and is outside this release.

## Qwen3-TTS follow-up

The optional voice depends on versions affected by advisories for model
checkpoint handling. [Transformers](https://osv.dev/vulnerability/PYSEC-2025-217)
· [Accelerate](https://osv.dev/vulnerability/PYSEC-2026-3804)

When upstream supports patched dependencies, refresh the lock and rerun
`uv audit --locked`. Check the Qwen3-TTS and Smart Turn installations in
separate environments and test a local voice turn with each. Keep the
dependency conflict until their Transformers requirements are compatible.
