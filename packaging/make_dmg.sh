#!/bin/bash
# Build dist/FootageSorter-<version>-Mac-<arch>.dmg from dist/Footage Sorter.app
set -euo pipefail
VERSION="$1"
ARCH_LABEL="$2"   # AppleSilicon | Intel
APP="dist/Footage Sorter.app"

# Ad-hoc sign the whole app (incl. bundled ffmpeg/ffprobe) so Apple Silicon Macs will run it.
codesign --force --deep --sign - "$APP"
codesign --verify --deep "$APP"

STAGE="$(mktemp -d)"
cp -R "$APP" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
cat > "$STAGE/FIRST TIME - how to open.txt" <<'TXT'
1. Drag "Footage Sorter" onto "Applications".
2. Open Applications and double-click Footage Sorter.
3. If macOS says it "cannot be opened" or "cannot verify the developer":
   open System Settings > Privacy & Security, scroll down, click "Open Anyway", then confirm.
   (Only needed once. The app is safe, it is just not registered with Apple.)
4. When you first sort footage from an external drive, click "Allow" when macOS asks.
TXT
hdiutil create -volname "Footage Sorter" -srcfolder "$STAGE" -ov -format UDZO "dist/FootageSorter-${VERSION}-Mac-${ARCH_LABEL}.dmg"
rm -rf "$STAGE"
ls -la dist/*.dmg
