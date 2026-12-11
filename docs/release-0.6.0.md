# roomkit assistant 0.6.0 release plan

**Hold the tag.** The previous release was RoomKit UI 0.5.0. Version 0.6.0
introduces the new package name and a one-time upgrade package for existing
installs. The Qwen3-TTS dependency fix is still outstanding.
[Draft changelog](../CHANGELOG.md#unreleased) · [Previous release](https://github.com/roomkit-live/roomkit-assistant/releases/tag/v0.5.0)

## Upstream work

| Dependency | Required for | Before tagging |
| --- | --- | --- |
| roomkit | Core and providers | Keep the verified 0.121.0 minimum. This release is already on PyPI. |
| roomkit-tools | Every install | [0.4.0 on PyPI](https://pypi.org/project/roomkit-tools/0.4.0/) is the first release with the folder event source and `reported_events`. |
| roomkit-auth | OpenAI, cloud, all and dev | [0.2.0 on PyPI](https://pypi.org/project/roomkit-auth/0.2.0/) includes Python sign-in and keychain support. |
| roomkit-devices | Apple silicon call audio | [0.2.0 on PyPI](https://pypi.org/project/roomkit-devices/0.2.0/) matches both GitHub release files. The wheel digest is `08854bd8aea79d66b26f788d527dc0322fe06f4332beca28ba436eb5f0ab51db`. A fresh installation with the `call` extra and RoomKit 0.121.0 passed 43 tests. Install the virtual microphone driver separately. |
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
  package and version after switching the three RoomKit packages to PyPI.
  Recheck the audit when Qwen releases compatible pins.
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
  [Candidate verification](https://github.com/roomkit-live/roomkit-assistant/actions/runs/48867942895)
- On Apple silicon with Python 3.12.14, 2,067 tests passed and two were
  skipped. On Linux, 2,052 passed and 17 were skipped. The optional weights module passed all ten tests when rerun with
  Hugging Face Hub installed. The other skip targets an older RoomKit API.
  Ruff, mypy and Bandit passed. A local ad hoc signed Mac bundle ran
  `--doctor` with Smart Turn and MCP Apps available. The signature and DMG
  checksum verified. The Developer ID upgrade and live call checks remain
  part of the final smoke test.

## Final release steps

1. When the Qwen fix is available, update the lock, test a local voice
   turn and rerun the full audit. Keep the changelog under Unreleased until
   these checks pass.
2. Rebuild the app and migration wheels and sdists. Install core and `[all]`
   into clean Python 3.12 environments on macOS arm64, Linux and Windows
   against public PyPI, with the candidate wheel as the only local input.
   Use the PyPI workflow’s `verify-only` mode to run `--doctor` and repeat the
   old-name bridge upgrade on all three operating systems.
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
