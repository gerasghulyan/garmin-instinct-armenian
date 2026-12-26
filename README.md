# Armenian for Garmin Instinct 3 Solar

Garmin Instinct 3 Solar watches show Armenian text in phone notifications as `?`, because none
of their fonts has Armenian letters. This adds them, so notifications show `Բարև, ինչպե՞ս ես`.

<p align="center">
  <img src="docs/armenian-notification.png" alt="An Armenian message in a notification on an Instinct 3 Solar" width="320">
</p>
<p align="center"><sub>A notification rendered with the Armenian letters this tool installs (the same pixels as on the watch).</sub></p>

The letters next to Garmin's own Latin, enlarged 4×:

![Armenian drawn in the watch's 13 px and 16 px fonts next to Garmin's own Latin letters, enlarged 4×](docs/armenian-preview.png)

Tested on an Instinct 3 Solar 45mm (`006-B4585-00`, software 15.19 and 16.12) from macOS.
Nothing here modifies firmware, and Garmin's original fonts can be restored with one command.

> **Unofficial.** Not affiliated with or endorsed by Garmin. You change font files on your own
> watch at your own risk; keep the backups the tool makes.

## Why this exists

Garmin's firmware for the Instinct 3 includes no Armenian letters, so every Armenian message,
name or chat in a notification shows up as `?????`. The usual workaround, transliterating to
Latin on the phone, is hard to read. Only Garmin can add Armenian to the firmware, but the
watch also loads optional fonts for other scripts from its own storage, and adding letters to
those fonts makes notifications show them. This project does that for Armenian on the
Instinct 3 Solar, whose fonts are 1-bit.

## Getting started

Needs macOS, Python 3, Rust (`brew install rustup`) and the watch connected by USB.

```sh
git clone https://github.com/gerasghulyan/garmin-instinct-armenian.git
cd garmin-instinct-armenian
./armenian-for-garmin.sh build-probe   # once: builds the installer (also fetches Noto Sans Armenian)
./armenian-for-garmin.sh backup        # copies your watch's own fonts (kept in work/watch-stock)
./armenian-for-garmin.sh build-full    # adds Armenian to them
./armenian-for-garmin.sh install       # copies them to the watch
```

Then unplug the watch and restart it.

## Everyday use

After a Garmin software update Armenian may turn back into `?`: Garmin can replace the font
files. Plug in the watch and run:

```sh
./armenian-for-garmin.sh refresh      # backup + build-full + install
```

Then unplug the watch and restart it (hold LIGHT, Power Off, turn on). The first start after an
install can sit on a frozen or blank screen for a few minutes while it loads ~13 MB of fonts.

To undo everything: `./armenian-for-garmin.sh restore`, then unplug and restart.

All commands: `./armenian-for-garmin.sh` (no arguments) lists them.

## How it works

- The watch draws notification text with its main font. Letters that font lacks are looked up
  in optional script fonts in the hidden folder `GARMIN/ExtData` (listed in
  `GARMIN/GarminDevice.xml` as `UpdateFile` entries). The Instinct 3 Solar lists 21: Chinese
  `006-D8448`, Japanese `006-D8944`, Korean `006-D8945`, Vietnamese `006-D8946` and Thai
  `006-D8947` at 13/14/16/18 px, and Emoji `006-D8952-00`. None has Armenian.
- We add the 91 Armenian characters (U+0531-U+058F) from Noto Sans Armenian (OFL, pinned by
  Google Fonts commit and SHA-256 in the script) to all 21, keeping every original glyph, and
  copy them as `<part>.tmp` to `GARMIN/ExtData`, the way Garmin's updater delivers fonts. The
  watch imports them at the next restart.
- A test build (`build-probe`) draws `Ֆ` as the font's family digit and pixel size (`4-18`:
  Vietnamese, 18 px), to find which font the watch looks Armenian up in. A first version drew
  only the family digit, and the digit seen turned out to be part of the message, so the full
  build covers all six families.

## What we changed in the builder (`builder/garmin_fonts/`)

- `codec.py`: the Instinct 3 Solar's fonts are **1-bit** (header flags `0x0003`; colour watches
  use 2-bit `0x0403`/`0x0603`): one pixel per bit, least significant first, rows
  padded to whole bytes. Newer Vietnamese releases pad the glyph data to 4 bytes
  (`trailing_padding`). Every font round-trips byte for byte.
- `armenian.py`: draws Noto Sans Armenian, antialiased then thresholded at coverage 96/255
  (thin strokes stay whole on the 1-bit screen); descenders squashed into the 2-3 rows CJK
  fonts leave below the baseline. Each glyph is trimmed to its ink plus 1 blank column a side
  (`SIDE_GAP`): Garmin's tiles have no side bearings, so Noto's own spread Armenian out.
- `armenian_build.py`: **wght 800** (3 px strokes, as thick as the watch's own notification
  Latin; 700 gave 2 px and read thin) at **x-height 9 px** (`X_HEIGHT`, Noto size 17) in every
  font and size, chosen on the watch against its own notification Latin (software 16.12; 10 px
  read large and crowded). Sizing to the ExtData fonts' Latin made Armenian change size when
  16.12 started drawing notifications from a different part. Commands `fetch`, `describe`,
  `merge-backup`, `build`.

## Files

| Path | What |
|---|---|
| `work/watch-stock/` | The watch's original fonts, copied off the watch (build input, restore source) |
| `work/assets-installed/` | The fonts currently installed (lets the next build replace them) |
| `work/assets-full/`, `work/assets-probe/` | Built font sets |
| `work/stock/` | Garmin's catalog copies (only for names; can be older than the watch's) |
| `work/bin/armenian-for-garmin` | The installer (`crates/`), with the Armenian fonts embedded. Some of its messages say "Georgian" (e.g. "Georgian on the watch: installed"); read that as Armenian |
| `work/bin/assets/` | The fonts embedded in that installer |

`work/` is git-ignored; rebuild it from scratch with `backup` then `build-full` (needs the watch
plugged in, Rust via `brew install rustup`, Python 3).

## Safety rules the tools follow

- Install and restore only replace a file they recognise by SHA-256: Garmin's original, the
  installed build, or an earlier build. Anything else stops the install with nothing changed.
- Build from the watch's own fonts, never from Garmin's catalog: the watch held newer releases
  than the catalog served for 10 of 21 parts.
- `backup` (and `refresh`) keep the stored original for any font that still holds our build,
  and take Garmin's file only for fonts Garmin actually updated (`merge-backup`).

## Tests

```sh
cd builder && .venv/bin/python -m pytest tests/test_armenian.py -q
```

The rest of `builder/tests` needs pinned inputs provided by `nix develop` (`flake.nix`).

## Other watches

Only the Instinct 3 Solar is tested. Other monochrome Garmin watches with the same 1-bit APAC
fonts may work with their own part list (`INSTINCT_3_SOLAR_PARTS` in
`builder/garmin_fonts/armenian.py`). Reports are welcome.

## Support

This tool is free and open source. If it brought Armenian back to your watch, you can say thanks
with a coffee: [ko-fi.com/gerasghulyan](https://ko-fi.com/gerasghulyan). A ⭐ on GitHub helps
others find it too.

## Licence and credits

- MIT licence ([LICENSE](LICENSE)).
- Garmin's font files are never redistributed: they are copied from your own watch, changed on
  your Mac and copied back. Garmin is a trademark of Garmin Ltd.; this project isn't affiliated.
- Armenian glyphs are drawn from [Noto Sans Armenian](https://fonts.google.com/noto/specimen/Noto+Sans+Armenian)
  (SIL Open Font License 1.1, © The Noto Project Authors), downloaded at build time and pinned
  by checksum; its licence text is copied into every build (`LICENSES/OFL.txt`).
