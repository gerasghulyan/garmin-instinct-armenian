#!/bin/sh
# Armenian letters for Garmin notifications on an Instinct 3 Solar, from macOS.
#
#   ./armenian-for-garmin.sh refresh       after a Garmin update: backup, build-full, install
#   ./armenian-for-garmin.sh backup        copy the watch's own fonts to work/watch-stock
#   ./armenian-for-garmin.sh build-probe   test fonts: Ֆ shows the font's family and size (4-18)
#   ./armenian-for-garmin.sh build-full    Armenian in every font family the watch lists
#   ./armenian-for-garmin.sh inspect       what the watch lists and has staged (read-only)
#   ./armenian-for-garmin.sh install       copy the last built fonts to the watch
#   ./armenian-for-garmin.sh restore       copy the watch's original fonts back
#
# After install or restore: unplug the watch and restart it; it loads the fonts at startup.
set -eu

ROOT=$(cd "$(dirname "$0")" && pwd)
WORK="$ROOT/work"
BUILDER="$ROOT/builder"
PYTHON="$BUILDER/.venv/bin/python"
NOTO="$WORK/noto/NotoSansArmenian[wdth,wght].ttf"
OFL="$WORK/noto/OFL.txt"
TOOL="$WORK/bin/armenian-for-garmin"
# The fonts last installed, kept whole so the next build can name them as replaceable.
INSTALLED="$WORK/assets-installed"
# Google Fonts commit and SHA-256 of the Noto Sans Armenian release the fonts are drawn from.
NOTO_COMMIT=8b0a1d0f5983c89bc2b93f1b5fb55f9e252744b5
NOTO_SHA256=0870908d8318435a5daf1cd280ae15063f990cd9ad60f3e94c734ce9e1ffef71
OFL_SHA256=0468358b316f69f405b55cadf8a8314e16e3610b8feaad96772bd5d968112d02
export PATH="/opt/homebrew/opt/rustup/bin:$PATH"

die() { echo "armenian-for-garmin: $*" >&2; exit 1; }

sha256_of() { shasum -a 256 "$1" | cut -d' ' -f1; }

builder() { (cd "$BUILDER" && "$PYTHON" -m garmin_fonts.armenian_build "$@"); }

# Downloads $2 to $1 unless present, keeping it only if its SHA-256 is $3.
fetch_pinned() {
    if [ ! -f "$1" ]; then
        curl -sSfL -o "$1.part" "$2"
        mv "$1.part" "$1"
    fi
    [ "$(sha256_of "$1")" = "$3" ] || { rm -f "$1"; die "$1 did not match its pinned SHA-256; run again"; }
}

setup() {
    for needed in python3 curl shasum cargo; do
        command -v "$needed" >/dev/null 2>&1 || die "$needed is missing (Rust: brew install rustup; then rustup-init)"
    done
    if [ ! -x "$PYTHON" ]; then
        python3 -m venv "$BUILDER/.venv"
        "$PYTHON" -m pip install -q "fonttools==4.63.0" "jsonschema>=4.20" "pillow==12.3.0" pytest
    fi
    mkdir -p "$WORK/noto" "$WORK/bin"
    base="https://raw.githubusercontent.com/google/fonts/$NOTO_COMMIT/ofl/notosansarmenian"
    fetch_pinned "$NOTO" "$base/NotoSansArmenian%5Bwdth%2Cwght%5D.ttf" "$NOTO_SHA256"
    fetch_pinned "$OFL" "$base/OFL.txt" "$OFL_SHA256"
    # Garmin's catalog gives the part list and the names that carry each font's pixel size.
    [ -f "$WORK/stock/catalog.json" ] || builder fetch --out "$WORK/stock" >/dev/null
}

# macOS' camera import services open MTP devices as soon as they appear; while they hold the
# watch, nothing else can. They restart on their own when needed.
release_watch() {
    killall ptpcamerad mscamerad-xpc icdd 2>/dev/null || true
    sleep 1
}

# Builds the installer embedding the asset directory $1, and keeps a copy of those fonts next
# to it (work/bin/assets): install records exactly what the installer wrote, even if a later
# build fails halfway.
compile() {
    (cd "$ROOT" && GEORGIAN_FOR_GARMIN_FONTS="$1" cargo build --release -q -p georgian-for-garmin)
    rm -rf "$WORK/bin/assets.new"
    cp -R "$1" "$WORK/bin/assets.new"
    cp "$ROOT/target/release/georgian-for-garmin" "$TOOL"
    rm -rf "$WORK/bin/assets"
    mv "$WORK/bin/assets.new" "$WORK/bin/assets"
}

# Builds from the watch's own fonts (`backup`): a watch can hold newer releases than Garmin's
# catalog serves, and the installer only replaces files it recognizes. Fonts installed earlier
# are recorded so the new build may replace them.
build() {
    assets="$1"; shift
    setup
    [ -f "$WORK/watch-stock/catalog.json" ] || die "copy the watch's fonts first: $0 backup"
    rm -rf "$assets"
    if [ -f "$INSTALLED/manifest.json" ]; then
        set -- "$@" --earlier "$INSTALLED/manifest.json"
    fi
    builder build --stock "$WORK/watch-stock" --noto "$NOTO" --license "$OFL" --out "$assets" "$@" >/dev/null
    compile "$assets"
    echo "Built $(basename "$assets"). Next: plug in the watch and run: $0 install"
}

# Copies every font the watch lists, with the installer's development read (a debug build). On
# a fresh checkout that build embeds fonts made from Garmin's catalog copies; they are never
# installed, the installer just needs some to compile.
backup() {
    setup
    reader_assets="$WORK/bin/assets"
    if [ ! -f "$reader_assets/manifest.json" ]; then
        reader_assets="$WORK/assets-bootstrap"
        rm -rf "$reader_assets"
        builder build --stock "$WORK/stock" --noto "$NOTO" --license "$OFL" --out "$reader_assets" >/dev/null
    fi
    (cd "$ROOT" && GEORGIAN_FOR_GARMIN_FONTS="$reader_assets" \
        cargo build -q -p georgian-for-garmin --features dev)
    out="$WORK/watch-stock.new"
    rm -rf "$out"
    mkdir -p "$out"
    release_watch
    for font in "$WORK"/stock/*.fnt; do
        name=$(basename "$font")
        "$ROOT/target/debug/georgian-for-garmin" read-file --name "$name" --path "$out/$name" --json >/dev/null
    done
    builder describe --folder "$out" --names "$WORK/stock/catalog.json" >/dev/null
    # Fonts that still hold one of our builds keep their stored original; an Armenian font we
    # don't recognise stops the backup before anything is replaced.
    mkdir -p "$WORK/watch-stock"
    if [ -f "$INSTALLED/manifest.json" ]; then
        builder merge-backup --fresh "$out" --previous "$WORK/watch-stock" --installed "$INSTALLED/manifest.json"
    else
        builder merge-backup --fresh "$out" --previous "$WORK/watch-stock"
    fi
    rm -rf "$WORK/watch-stock.old"
    mv "$WORK/watch-stock" "$WORK/watch-stock.old"
    mv "$out" "$WORK/watch-stock"
    rm -rf "$WORK/watch-stock.old"
    echo "Copied the watch's fonts to $WORK/watch-stock"
}

install() {
    tool install
    rm -rf "$INSTALLED"
    cp -R "$WORK/bin/assets" "$INSTALLED"
}

tool() {
    [ -x "$TOOL" ] || die "build first: $0 build-full"
    release_watch
    "$TOOL" "$@"
}

case "${1:-}" in
    backup) backup ;;
    build-probe) build "$WORK/assets-probe" --probe ;;
    build-full) build "$WORK/assets-full" ;;
    inspect) tool inspect ;;
    install) install ;;
    refresh)
        backup
        build "$WORK/assets-full"
        install
        echo "Done. Unplug the watch and restart it."
        ;;
    restore) tool restore-stock ;;
    *) sed -n '2,12p' "$0"; exit 2 ;;
esac
