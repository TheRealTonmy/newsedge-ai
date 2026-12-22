#!/usr/bin/env bash
# Validates an unsigned iOS .ipa archive for physical iPhone sideloading
# and AppForShare upload compatibility (8 automated checks).
set -euo pipefail

IPA_PATH="${1:-}"
EXPECTED_BUNDLE_ID="${2:-ai.newsedge.ios}"

if [ -z "$IPA_PATH" ] || [ ! -f "$IPA_PATH" ]; then
  echo "ERROR: IPA file not found: ${IPA_PATH:-<empty>}" >&2
  exit 1
fi

WORK_DIR="$(mktemp -d)"
trap 'rm -rf "$WORK_DIR"' EXIT

echo "=== Validating IPA: $IPA_PATH ==="
ls -lh "$IPA_PATH"

# Check 1: Archive is readable and not truncated/corrupted
echo "[1/8] Testing ZIP/IPA archive integrity..."
unzip -tq "$IPA_PATH"
echo "  PASS: Archive integrity OK."

# Check 7 (structure before extraction): Verify Payload/*.app layout
echo "[2/8] Extracting IPA to verify contents..."
unzip -q "$IPA_PATH" -d "$WORK_DIR/extract"
echo "  PASS: IPA extracted cleanly."

echo "[3/8] Checking Payload/ directory structure..."
if [ ! -d "$WORK_DIR/extract/Payload" ]; then
  echo "ERROR: Missing top-level Payload/ directory." >&2
  exit 1
fi
echo "  PASS: Top-level Payload/ directory exists."

# Check 2: Exactly one top-level .app bundle inside Payload/
APP_COUNT="$(find "$WORK_DIR/extract/Payload" -maxdepth 1 -type d -name '*.app' | wc -l | tr -d ' ')"
echo "[4/8] Checking main .app bundle count (found: $APP_COUNT)..."
if [ "$APP_COUNT" -ne 1 ]; then
  echo "ERROR: Expected exactly 1 .app bundle in Payload/, found $APP_COUNT." >&2
  find "$WORK_DIR/extract/Payload" -maxdepth 1 -type d -name '*.app' >&2 || true
  exit 1
fi
APP_DIR="$(find "$WORK_DIR/extract/Payload" -maxdepth 1 -type d -name '*.app' | head -n 1)"
echo "  PASS: Single app bundle found: $(basename "$APP_DIR")"

# Reject any stray source-code / APK markers at root
if find "$WORK_DIR/extract" -maxdepth 2 -name '*.apk' | grep -q .; then
  echo "ERROR: Unexpected Android APK detected inside IPA." >&2
  exit 1
fi

# Check 3: Info.plist present, readable, and valid
INFO_PLIST="$APP_DIR/Info.plist"
echo "[5/8] Checking Info.plist..."
if [ ! -f "$INFO_PLIST" ]; then
  echo "ERROR: Missing Info.plist at $INFO_PLIST" >&2
  exit 1
fi

if command -v plutil >/dev/null 2>&1; then
  plutil -lint "$INFO_PLIST"
  BUNDLE_ID="$(plutil -extract CFBundleIdentifier raw "$INFO_PLIST")"
  PLATFORM_NAME="$(plutil -extract DTPlatformName raw "$INFO_PLIST")"
  MIN_OS="$(plutil -extract MinimumOSVersion raw "$INFO_PLIST")"
  EXECUTABLE_NAME="$(plutil -extract CFBundleExecutable raw "$INFO_PLIST")"
else
  # Fallback parser for Linux validation (supports XML and binary plists)
  read -r BUNDLE_ID PLATFORM_NAME MIN_OS EXECUTABLE_NAME < <(
    python3 - "$INFO_PLIST" <<'PY'
import plistlib, sys
with open(sys.argv[1], "rb") as f:
    p = plistlib.load(f)
print(
    p.get("CFBundleIdentifier", ""),
    p.get("DTPlatformName", ""),
    p.get("MinimumOSVersion", ""),
    p.get("CFBundleExecutable", ""),
)
PY
  )
fi

echo "  CFBundleIdentifier: $BUNDLE_ID"
echo "  DTPlatformName:     $PLATFORM_NAME"
echo "  MinimumOSVersion:   $MIN_OS"
echo "  CFBundleExecutable: $EXECUTABLE_NAME"

if [ -n "$EXPECTED_BUNDLE_ID" ] && [ "$BUNDLE_ID" != "$EXPECTED_BUNDLE_ID" ]; then
  echo "ERROR: Expected CFBundleIdentifier '$EXPECTED_BUNDLE_ID', got '$BUNDLE_ID'." >&2
  exit 1
fi
echo "  PASS: Info.plist is present and valid."

# Check 4: Executable exists
BIN_PATH="$APP_DIR/$EXECUTABLE_NAME"
echo "[6/8] Checking executable binary..."
if [ -z "$EXECUTABLE_NAME" ] || [ ! -f "$BIN_PATH" ]; then
  echo "ERROR: Executable missing at $BIN_PATH" >&2
  exit 1
fi
echo "  PASS: Executable exists ($(wc -c < "$BIN_PATH") bytes)."

# Check 5: Binary targets ARM64
echo "[7/8] Checking ARM64 architecture..."
if command -v lipo >/dev/null 2>&1; then
  LIPO_OUT="$(lipo -info "$BIN_PATH")"
  echo "  lipo: $LIPO_OUT"
  if ! echo "$LIPO_OUT" | grep -q 'arm64'; then
    echo "ERROR: arm64 slice missing in $BIN_PATH" >&2
    exit 1
  fi
fi
if command -v file >/dev/null 2>&1; then
  FILE_OUT="$(file "$BIN_PATH")"
  echo "  file: $FILE_OUT"
  if ! echo "$FILE_OUT" | grep -qi 'arm64'; then
    echo "ERROR: arm64 architecture not detected in $BIN_PATH" >&2
    exit 1
  fi
fi
echo "  PASS: ARM64 device architecture verified."

# Check 6: Targets physical iOS device (iphoneos), NOT simulator
echo "[8/9] Verifying physical iOS device target (not simulator)..."
if [ "$PLATFORM_NAME" != "iphoneos" ]; then
  echo "ERROR: DTPlatformName is '$PLATFORM_NAME' (expected 'iphoneos', not simulator)." >&2
  exit 1
fi
if echo "$APP_DIR" | grep -qi 'simulator'; then
  echo "ERROR: Simulator path detected." >&2
  exit 1
fi
echo "  PASS: Targets physical iOS device (iphoneos)."

# Check 9: All embedded framework binaries are complete and arm64 Mach-O
echo "[9/9] Verifying all embedded framework binaries..."
FW_DIR="$APP_DIR/Frameworks"
if [ -d "$FW_DIR" ]; then
  FW_COUNT=0
  while IFS= read -r fw; do
    fw_name="$(basename "$fw" .framework)"
    fw_bin="$fw/$fw_name"
    if [ ! -f "$fw_bin" ]; then
      echo "ERROR: Missing framework binary: $fw_bin" >&2
      exit 1
    fi
    fw_size="$(wc -c < "$fw_bin" | tr -d ' ')"
    if [ "$fw_size" -le 0 ]; then
      echo "ERROR: Empty framework binary: $fw_bin" >&2
      exit 1
    fi
    if command -v file >/dev/null 2>&1; then
      fw_file="$(file -b "$fw_bin")"
      if ! echo "$fw_file" | grep -qi 'Mach-O.*arm64'; then
        echo "ERROR: Invalid framework binary ($fw_bin): $fw_file" >&2
        exit 1
      fi
    fi
    echo "  OK: ${fw_name}.framework/${fw_name} (${fw_size} bytes)"
    FW_COUNT=$((FW_COUNT + 1))
  done < <(find "$FW_DIR" -maxdepth 1 -type d -name '*.framework' | sort)
  echo "  PASS: Verified $FW_COUNT embedded framework binaries."
else
  echo "  PASS: No embedded Frameworks directory."
fi

echo "=== ALL 9 IPA VALIDATION CHECKS PASSED ==="
