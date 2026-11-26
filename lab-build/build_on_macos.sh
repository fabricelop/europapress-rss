#!/bin/bash
# Local, isolated build; does not push, sign, install or publish.
set -euo pipefail
if [[ $# != 2 ]]; then echo 'Usage: build_on_macos.sh <build117 ios/ttactualidad tree> <new output directory>' >&2; exit 2; fi
command -v xcodebuild >/dev/null
command -v xcodegen >/dev/null
command -v rsvg-convert >/dev/null
HERE=$(cd -- "$(dirname -- "$0")" && pwd)
python3 "$HERE/prepare_lab.py" "$1" "$2"
cd "$2"
mkdir -p TTActualidad/Assets.xcassets/AppIcon.appiconset
rsvg-convert --width 1024 --height 1024 --format png --output TTActualidad/Assets.xcassets/AppIcon.appiconset/AppIcon-1024.png art/AppIcon.svg
xcodegen generate
xcodebuild -project TTActualidad.xcodeproj -scheme TTActualidad -configuration Release -sdk iphoneos -destination 'generic/platform=iOS' -derivedDataPath .build CODE_SIGNING_ALLOWED=NO build
APP='.build/Build/Products/Release-iphoneos/TTActualidad.app'
mkdir -p dist/Payload
cp -R "$APP" dist/Payload/
(cd dist && zip -qr TTActualidad-0.4.94-build119-Supabase-LAB-PlumeImpactor-unsigned.ipa Payload)
python3 "$HERE/verify_ipa.py" dist/TTActualidad-0.4.94-build119-Supabase-LAB-PlumeImpactor-unsigned.ipa
