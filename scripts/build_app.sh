#!/usr/bin/env bash
# Build a distributable app with PyInstaller.
# Usage: bash scripts/build_app.sh
#
# Produces:
#   macOS  → dist/roomkit assistant.app  (signed + notarized if env vars set)
#   Linux  → dist/roomkit assistant/  (one-dir bundle)
#
# Environment variables (macOS code signing & notarization):
#   CODESIGN_IDENTITY  — e.g. "Developer ID Application: Your Name (TEAMID)"
#   APPLE_ID           — Apple ID email for notarization
#   APPLE_PASSWORD     — App-specific password for notarization
#   APPLE_TEAM_ID      — 10-char Apple Developer Team ID
set -euo pipefail

cd "$(dirname "$0")/.."

# `--extra all` is load-bearing: the base install is core-only, and a bare
# `uv sync` would bundle an app with no AI backend at all.  smart-turn is
# added on top (onnxruntime + transformers, no torch); it excludes qwen3-tts
# (conflicting transformers pins), which stays out with pocket-tts — the two
# pull GBs of torch.  transformers loads WhisperFeatureExtractor
# lazily, hence its modules among the hidden imports below.
echo "==> Installing dependencies..."
uv sync --locked --group desktop-build --extra all --extra smart-turn

# OS-specific separator for --add-data
SEP=":"
if [[ "$OSTYPE" == "msys" || "$OSTYPE" == "cygwin" || "$OSTYPE" == "win32" ]]; then
    SEP=";"
fi

EXTRA_ARGS=()
if [[ "$OSTYPE" == "darwin"* ]]; then
    EXTRA_ARGS+=(--windowed)  # .app bundle on macOS
    [[ -f assets/icon.icns ]] && EXTRA_ARGS+=(--icon=assets/icon.icns)
elif [[ "$OSTYPE" == "linux"* ]]; then
    [[ -f assets/icon.png ]] && EXTRA_ARGS+=(--icon=assets/icon.png)
fi

echo "==> Collecting third-party notices..."
uv run --no-sync python scripts/write_notices.py

echo "==> Running PyInstaller..."
# The same flags as both build steps of .github/workflows/build.yml — the
# release builds; tests/test_build_flags.py fails when they drift.
uv run --no-sync pyinstaller \
    --name "roomkit assistant" \
    --noconfirm \
    --clean \
    "${EXTRA_ARGS[@]}" \
    --collect-submodules=roomkit \
    --collect-submodules=roomkit_assistant \
    --copy-metadata=roomkit-assistant \
    --copy-metadata=roomkit \
    --hidden-import=google.genai \
    --hidden-import=google.genai.live \
    --hidden-import=openai \
    --hidden-import=anthropic \
    --hidden-import=deepgram \
    --hidden-import=elevenlabs \
    --hidden-import=gradium \
    --hidden-import=websockets \
    --hidden-import=tiktoken_ext \
    --hidden-import=tiktoken_ext.openai_public \
    --hidden-import=sounddevice \
    --hidden-import=_sounddevice_data \
    --hidden-import=certifi \
    --hidden-import=aec_audio_processing \
    --collect-binaries=aec_audio_processing \
    --collect-binaries=sherpa_onnx \
    --hidden-import=sherpa_onnx \
    --collect-binaries=onnxruntime \
    --hidden-import=onnxruntime \
    --hidden-import=onnxruntime.capi._pybind_state \
    --hidden-import=transformers.models.whisper.feature_extraction_whisper \
    --hidden-import=transformers.feature_extraction_sequence_utils \
    --hidden-import=transformers.audio_utils \
    --hidden-import=pynput \
    --hidden-import=pynput.keyboard \
    --hidden-import=pynput.keyboard._darwin \
    --add-data "src/roomkit_assistant${SEP}roomkit_assistant" \
    src/roomkit_assistant/__main__.py

# macOS: patch Info.plist, sign, and optionally notarize
APP="dist/roomkit assistant.app"
APP_PLIST="$APP/Contents/Info.plist"
if [ -f "$APP_PLIST" ]; then
    /usr/libexec/PlistBuddy -c \
        "Set :CFBundleIdentifier com.roomkit.assistant" \
        "$APP_PLIST" 2>/dev/null || true
    /usr/libexec/PlistBuddy -c \
        "Add :NSMicrophoneUsageDescription string 'roomkit assistant needs microphone access for voice conversations.'" \
        "$APP_PLIST" 2>/dev/null || true
    /usr/bin/plutil -replace NSAudioCaptureUsageDescription -string \
        "roomkit assistant captures audio from your call application when you start Live with Join a call enabled." "$APP_PLIST"
    /usr/libexec/PlistBuddy -c \
        "Add :NSCameraUsageDescription string 'roomkit assistant uses your camera to take a photo you attach to a message, or one you ask the assistant to take.'" \
        "$APP_PLIST" 2>/dev/null || true
    /usr/bin/plutil -replace NSAppleEventsUsageDescription -string \
        "roomkit assistant checks the active browser tab to share only the sites you select in Desktop context." "$APP_PLIST"
    echo "==> Patched Info.plist (bundle ID, microphone, camera and Automation permissions)"

    if [ -n "${CODESIGN_IDENTITY:-}" ]; then
        echo "==> Signing with: $CODESIGN_IDENTITY"

        # Sign all bundled shared libraries first
        find "$APP/Contents/Frameworks" -type f \( -name '*.so' -o -name '*.dylib' \) | while read -r lib; do
            codesign --force --options runtime --entitlements entitlements.plist \
                --sign "$CODESIGN_IDENTITY" "$lib"
        done
        echo "==> Signed shared libraries"

        # Sign the main executable
        codesign --force --options runtime --entitlements entitlements.plist \
            --sign "$CODESIGN_IDENTITY" "$APP/Contents/MacOS/roomkit assistant"
        echo "==> Signed main executable"

        # Sign the app bundle
        codesign --force --options runtime --entitlements entitlements.plist \
            --sign "$CODESIGN_IDENTITY" "$APP"
        echo "==> Signed app bundle"

        # Verify signature
        codesign --verify --deep --strict "$APP"
        echo "==> Signature verified"

        # Notarize if Apple credentials are provided
        if [ -n "${APPLE_ID:-}" ] && [ -n "${APPLE_PASSWORD:-}" ] && [ -n "${APPLE_TEAM_ID:-}" ]; then
            echo "==> Notarizing..."
            ZIP_PATH="dist/roomkit-assistant-notarize.zip"
            ditto -c -k --keepParent "$APP" "$ZIP_PATH"
            xcrun notarytool submit "$ZIP_PATH" \
                --apple-id "$APPLE_ID" \
                --password "$APPLE_PASSWORD" \
                --team-id "$APPLE_TEAM_ID" \
                --wait
            rm -f "$ZIP_PATH"
            xcrun stapler staple "$APP"
            echo "==> Notarization complete"
        else
            echo "==> Skipping notarization (APPLE_ID/APPLE_PASSWORD/APPLE_TEAM_ID not set)"
        fi
    else
        echo "==> Ad-hoc signing (no CODESIGN_IDENTITY set)"
        codesign --force --deep --entitlements entitlements.plist --sign - "$APP"
    fi

    echo "==> Re-signed app bundle"
fi

# Create DMG (drag-to-Applications disk image)
if [[ "$OSTYPE" == "darwin"* ]] && [ -d "$APP" ]; then
    DMG_PATH="dist/roomkit-assistant.dmg"
    echo "==> Creating DMG..."
    hdiutil create -volname "roomkit assistant" -srcfolder "$APP" \
        -ov -format UDZO "$DMG_PATH"

    # Staple notarization ticket to DMG if available
    if [ -n "${CODESIGN_IDENTITY:-}" ] && [ -n "${APPLE_ID:-}" ]; then
        xcrun stapler staple "$DMG_PATH" || true
    fi

    echo "==> DMG ready: $DMG_PATH"
fi

echo "==> Build complete: dist/roomkit assistant"
