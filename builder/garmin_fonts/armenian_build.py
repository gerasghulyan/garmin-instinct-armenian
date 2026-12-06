"""Build the Armenian asset directory the installer embeds (GEORGIAN_FOR_GARMIN_FONTS).

    python -m garmin_fonts.armenian_build fetch --out STOCK
    python -m garmin_fonts.armenian_build build --stock STOCK --noto TTF --license OFL --out ASSETS [--probe] [--families korean,thai]

`fetch` downloads the Instinct 3 Solar's stock fonts from Garmin's catalog (checked against its
size and MD5) and records each part's version and catalog name in STOCK/catalog.json.

`build` writes one pack per font family, all with the same host so the installer writes every
family at once. `--probe` draws MARKER as the family's digit, so a test notification shows
which font the watch looked Armenian up in. `--families` limits the build to those families.
"""

import argparse
import hashlib
import json
import sys
from pathlib import Path

from . import armenian, catalog
from .codec import bits_per_pixel, decode

HOST = "armenian"
# Noto Sans Armenian's weight for every size: Garmin's 1-bit Roboto reads as bold, and lighter
# Armenian strokes break up on the watch.
WEIGHT = 700
# The family whose Latin letters (Garmin's Roboto Condensed) Armenian is sized to everywhere, so
# it looks the same whichever font the watch looks Armenian up in.
REFERENCE_FAMILY = "vietnamese"
# Pixels below the reference x-height: Armenian letters are wider and rounder than Latin ones,
# so at the same x-height they read bigger.
X_HEIGHT_OFFSET = 1


def fetch(out, parts=armenian.INSTINCT_3_SOLAR_PARTS):
    """Download `parts` into `out` as `<part>.fnt`; return {part: catalog details}."""
    out.mkdir(parents=True, exist_ok=True)
    details = {}
    for part in parts:
        entry = catalog.catalog_entry(part)
        deliverable = entry["deliverable"]
        data = catalog._download(deliverable["secureDownloadUrl"])
        if not catalog._matches(data, deliverable):
            raise ValueError(f"{part}: the download doesn't match the catalog's size and MD5")
        (out / f"{part}.fnt").write_bytes(data)
        details[part] = {"version": entry["version"], "name": entry["productName"],
                         "sha256": hashlib.sha256(data).hexdigest()}
    (out / "catalog.json").write_text(json.dumps(details, indent=2, sort_keys=True) + "\n")
    return details


def describe(folder, names):
    """Write `folder`/catalog.json for fonts copied off a watch: each part's release version
    from its footer, its catalog name from `names` (a fetch's catalog.json), its SHA-256."""
    catalog_names = json.loads(Path(names).read_text())
    details = {}
    for part, info in catalog_names.items():
        data = (folder / f"{part}.fnt").read_bytes()
        details[part] = {"version": decode(data).version, "name": info["name"],
                         "sha256": hashlib.sha256(data).hexdigest()}
    (folder / "catalog.json").write_text(json.dumps(details, indent=2, sort_keys=True) + "\n")
    return details


def merge_backup(fresh, previous, installed_manifest):
    """Turn `fresh` (fonts just copied off the watch, with catalog.json) into the originals to
    build from. A part whose file is one of our builds (the installed one or an earlier one in
    `installed_manifest`) was not updated by Garmin, so its original comes from `previous` (the
    last originals); any other file is Garmin's and stays. A file with Armenian letters that is
    none of our known builds is refused: storing it as an original would lose the real one.
    Returns the parts Garmin updated."""
    ours = {}
    if installed_manifest is not None:
        if not Path(installed_manifest).is_file():
            raise ValueError(f"{installed_manifest} is missing: can't tell our fonts from Garmin's")
        for font in json.loads(Path(installed_manifest).read_text())["fonts"]:
            ours.setdefault(font["part"], set()).add(font["georgian_sha256"])
            ours[font["part"]].update(e["sha256"] for e in font.get("earlier_georgian", []))
    fresh_details = json.loads((fresh / "catalog.json").read_text())
    previous_details = json.loads((previous / "catalog.json").read_text()) if (previous / "catalog.json").is_file() else {}
    updated = []
    for part, info in fresh_details.items():
        if info["sha256"] in ours.get(part, ()):
            if part not in previous_details:
                raise ValueError(f"{part} holds our build, but no original of it is kept")
            (fresh / f"{part}.fnt").write_bytes((previous / f"{part}.fnt").read_bytes())
            fresh_details[part] = previous_details[part]
            continue
        _, _, cmap = decode((fresh / f"{part}.fnt").read_bytes())
        if any(cp in cmap for cp in armenian.ARMENIAN):
            raise ValueError(f"{part} on the watch has Armenian but is none of our known builds; "
                             "restore Garmin's fonts first")
        if previous_details.get(part, {}).get("sha256") != info["sha256"]:
            updated.append(part)
    (fresh / "catalog.json").write_text(json.dumps(fresh_details, indent=2, sort_keys=True) + "\n")
    return updated


def reference_x_heights(stock, details):
    """{nominal px: x-height for Armenian}: the Latin x-height of the REFERENCE_FAMILY parts in
    `stock`, less X_HEIGHT_OFFSET."""
    heights = {}
    for part, info in details.items():
        if armenian.family_of(part).name == REFERENCE_FAMILY:
            header, _, cmap = decode((stock / f"{part}.fnt").read_bytes())
            nominal, _ = armenian.nominal_size(info["name"])
            heights[nominal] = armenian.host_x_height(cmap, header.height, bits_per_pixel(header),
                                                      nominal) - X_HEIGHT_OFFSET
    return heights


def earlier_builds(manifest_path):
    """{part: earlier_georgian entries} for the fonts of an earlier build's manifest, so the
    installer recognizes them on the watch and may replace them."""
    if manifest_path is None:
        return {}
    earlier = json.loads(Path(manifest_path).read_text())
    name = "probe" if earlier.get("probe") else "earlier"
    folder = Path(manifest_path).parent
    return {
        font["part"]: [{"build": name, "sha256": font["georgian_sha256"],
                        "bytes": (folder / font["georgian"]).stat().st_size}]
        for font in earlier["fonts"]
    }


def build(stock, noto, license_file, out, probe=False, families=None, earlier=None):
    """Write the asset directory `out` (which must not exist) and return its manifest.
    `earlier` is the manifest.json of a build already installed on the watch."""
    details = json.loads((stock / "catalog.json").read_text())
    references = reference_x_heights(stock, details)
    previous = earlier_builds(earlier)
    wanted = [f for f in armenian.FAMILIES if families is None or f.name in families]
    unknown = set(families or ()) - {f.name for f in armenian.FAMILIES}
    if unknown:
        raise ValueError(f"unknown families: {', '.join(sorted(unknown))}")
    outlines = {}
    out.mkdir(parents=False)
    for sub in ("stock", "georgian", "LICENSES"):
        (out / sub).mkdir()
    (out / "LICENSES" / "OFL.txt").write_bytes(license_file.read_bytes())
    fonts, packs = [], []
    for family in wanted:
        parts = sorted(p for p in details if armenian.family_of(p) == family)
        if not parts:
            continue
        for part in parts:
            data = (stock / f"{part}.fnt").read_bytes()
            if hashlib.sha256(data).hexdigest() != details[part]["sha256"]:
                raise ValueError(f"{part}.fnt doesn't match catalog.json")
            nominal, _ = armenian.nominal_size(details[part]["name"])
            if WEIGHT not in outlines:
                outlines[WEIGHT] = armenian.Outlines(noto, WEIGHT)
            size = armenian.choose_size(data, outlines[WEIGHT], nominal, target=references.get(nominal))
            built = armenian.with_armenian(data, outlines[WEIGHT], size,
                                           marker=family.marker if probe else None)
            entry = {"part": part, "pack": f"armenian-in-{family.name}",
                     "version": details[part]["version"], "size_px": nominal,
                     "armenian_size_px": size, "earlier_georgian": previous.get(part, [])}
            for kind, payload in (("stock", data), ("georgian", built)):
                path = f"{kind}/{part}.fnt"
                (out / path).write_bytes(payload)
                entry[kind] = path
                entry[f"{kind}_sha256"] = hashlib.sha256(payload).hexdigest()
            fonts.append(entry)
        packs.append({
            "id": f"armenian-in-{family.name}",
            "name": f"Armenian in Garmin's {family.name} font",
            "kind": "bitmap",
            "host": HOST,
            "weight": WEIGHT,
            "install": True,
            "parts": parts,
            "tested": [],
        })
    manifest = {"test_marks": False, "probe": probe, "fonts": fonts, "packs": packs, "watches": []}
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return manifest


def main(argv=None):
    parser = argparse.ArgumentParser(prog="armenian_build")
    sub = parser.add_subparsers(dest="command", required=True)
    fetch_cmd = sub.add_parser("fetch", help="download the watch's stock fonts")
    fetch_cmd.add_argument("--out", type=Path, required=True)
    describe_cmd = sub.add_parser("describe", help="write catalog.json for fonts copied off a watch")
    describe_cmd.add_argument("--folder", type=Path, required=True)
    describe_cmd.add_argument("--names", type=Path, required=True)
    merge_cmd = sub.add_parser("merge-backup", help="keep the originals of fonts that hold our build")
    merge_cmd.add_argument("--fresh", type=Path, required=True)
    merge_cmd.add_argument("--previous", type=Path, required=True)
    merge_cmd.add_argument("--installed", type=Path)
    build_cmd = sub.add_parser("build", help="write the installer's asset directory")
    build_cmd.add_argument("--stock", type=Path, required=True)
    build_cmd.add_argument("--noto", type=Path, required=True)
    build_cmd.add_argument("--license", type=Path, required=True)
    build_cmd.add_argument("--out", type=Path, required=True)
    build_cmd.add_argument("--probe", action="store_true")
    build_cmd.add_argument("--families", type=lambda v: v.split(","))
    build_cmd.add_argument("--earlier", type=Path,
                           help="manifest.json of the build installed on the watch now")
    args = parser.parse_args(argv)
    try:
        if args.command == "fetch":
            result = fetch(args.out)
        elif args.command == "describe":
            result = describe(args.folder, args.names)
        elif args.command == "merge-backup":
            result = {"updated_by_garmin": merge_backup(args.fresh, args.previous, args.installed)}
        else:
            manifest = build(args.stock, args.noto, args.license, args.out, args.probe, args.families,
                             args.earlier)
            result = {f["part"]: f["armenian_size_px"] for f in manifest["fonts"]}
    except (ValueError, OSError, catalog.CatalogError) as error:
        print(f"armenian_build: error: {error}", file=sys.stderr)
        return 1
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
