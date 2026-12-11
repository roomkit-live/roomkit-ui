# roomkit assistant 0.6.0 release plan

**Hold the tag.** The previous release was RoomKit UI 0.5.0. Version 0.6.0
introduces the new package name and a one-time upgrade package for existing
installs. The two outstanding dependency decisions below apply to this release.
[Draft changelog](../CHANGELOG.md#unreleased) · [Previous release](https://github.com/roomkit-live/roomkit-assistant/releases/tag/v0.5.0)

## Upstream work

| Dependency | Required for | Before tagging |
| --- | --- | --- |
| roomkit | Core and providers | Keep the verified 0.121.0 minimum. This release is already on PyPI. |
| roomkit-tools | Every install | The maintainer is publishing Python distributions separately. Verify a version containing `aa0643be`, including scoped file and camera tools, the folder event source and `reported_events`. The pinned commit is 2 commits beyond GitHub v0.3.0. Then drop its Git source and raise the `roomkit-tools` minimum to that version. 0.3.0 on PyPI lacks the event sources: an install resolving it does not start, and the release's `--doctor` check fails on it. |
| roomkit-auth | OpenAI, cloud and both aggregate installs (all and dev) | The maintainer is publishing Python distributions separately. Verify a version containing `44c4e55d`, including Python sign-in and keychain support. The pinned commit is 19 commits beyond GitHub v0.1.0. Then drop its Git source and raise the `roomkit-auth` minimum of the `openai` extra to that version. |
| roomkit-devices | Apple silicon call audio | The maintainer is handling publication of the 0.2.0 wheel separately. Match the GitHub wheel digest `08854bd8aea79d66b26f788d527dc0322fe06f4332beca28ba436eb5f0ab51db` and install the `call` extra. The system microphone driver is a separate install. |
| qwen-tts | Optional Qwen3-TTS voice | Keep the feature and wait for upstream to support a patched dependency set. Version 0.1.1 pins Transformers 4.57.3 and Accelerate 1.12.0, and pulls in Gradio. Recheck both this extra and Smart Turn after the upstream change. |

## Candidate checks

- Desktop event reports now come from roomkit-tools' folder event source,
  which samples only regular files directly in the chosen directory. The app
  reads a notification's text from one regular file, never through a link,
  checked on its open descriptor against the observed size, within a bounded
  buffer. Delivery logs omit filenames and notification text.
- The assistant requires MCP 2.2.0 or later and currently locks 2.3.0. The lock
  includes the desktop build tools. The 2026-12-11 OSV audit returned 79 raw
  records across Accelerate, orjson, Pillow and Transformers on the Qwen path.
  The locked core, `all` and desktop build profiles had zero matching records by
  package and version. Rerun `uv audit --locked` when the upstream wheels land.
  [MCP redirect advisory](https://osv.dev/vulnerability/GHSA-5h93-6whr-6q8j) · [OAuth advisory](https://osv.dev/vulnerability/GHSA-qx49-fqc8-xw99)
- The project dialog installs Codex ACP 2.13.0 and Claude Code ACP 0.117.0.
  Both negotiated ACP in a disposable project and returned their version,
  model, effort and mode choices. The adapter install smoke test and npm audit
  used these exact versions.
- The app and migration wheel and sdist pass strict Twine checks. The core
  upgrade from the public `roomkit-ui==0.5.0` to the candidate bridge and the
  assistant's `[all]` install were exercised outside the checkout using local
  candidate wheels and the three pinned upstream sources. The former command
  reports 0.6.0 and RoomKit 0.121.0. The `[all]` wheel imports Qt WebEngine
  with PySide6 6.12.1.
- On Apple silicon with Python 3.12.14, 2,066 tests passed and two were
  skipped. The optional weights module passed all ten tests when rerun with
  Hugging Face Hub installed. The other skip targets an older RoomKit API.
  Ruff, mypy and Bandit passed. A local ad hoc signed Mac bundle ran
  `--doctor` with Smart Turn and MCP Apps available. The signature and DMG
  checksum verified. The Developer ID upgrade and live call checks remain
  part of the final smoke test.

## Final release steps

1. Once the maintainer publishes the three upstream distributions, use their
   verified versions in `pyproject.toml`, remove `[tool.uv.sources]`, and
   regenerate the lock. Once the Qwen fix is available, test a local voice
   turn and rerun the full audit. Keep the changelog under Unreleased until
   these checks pass.
2. Rebuild the app and migration wheels and sdists. Install core and `[all]`
   into clean Python 3.12 environments on macOS arm64, Linux and Windows
   against public PyPI, with the candidate wheel as the only local input.
   Run `roomkit-assistant --doctor` and repeat the old-name bridge upgrade.
   Run the full Qt suite, Ruff, mypy, Bandit and the desktop Build workflow
   on the final candidate.
3. Test the signed Mac app upgrading an old profile with keychain consent
   granted and refused. With the RoomKit Microphone driver installed, exercise
   both voice modes, microphone and meeting audio, captions, interruption and
   echo. Delegate from text and voice, handle an ACP approval while talking
   and verify the summary returns to the originating conversation after hangup.
4. Date the changelog, add its version comparison and confirm Trusted
   Publishing for the renamed project and publishing access for the old
   name. The tag starts separate PyPI and desktop workflows. Verify the
   assistant installs publicly before uploading the one-time bridge.
   Check the GitHub release notes and all three assets, the macOS notarization
   ticket, the cask rename and an upgrade through the old cask.
   [PyPI workflow](../.github/workflows/release.yml) · [Desktop and Homebrew workflow](../.github/workflows/build.yml) · [Migration package](../packaging/roomkit-ui/pyproject.toml)
