import hashlib
import json
import os
from pathlib import Path

import pytest

from garmin_fonts import armenian, armenian_build
from garmin_fonts.codec import (FOOTER_SIZE, MONO, PLAIN, Header, bits_per_pixel, decode, encode,
                                round_trips, trailing_padding)

# Noto Sans Armenian as armenian-for-garmin.sh pins it; tests that draw glyphs need it.
NOTO = Path(os.environ.get(
    "ARMENIAN_NOTO", Path(__file__).parents[2] / "work" / "noto" / "NotoSansArmenian[wdth,wght].ttf"))
needs_noto = pytest.mark.skipif(not NOTO.is_file(), reason="Noto Sans Armenian not downloaded")

FOOTER = bytes.fromhex("e2ad4ef70100") + b"\xd0\x07006-D8945-43\x00"


def block(width, height, bits, rows):
    """A tile whose ink rows (0-based) are fully set."""
    stride = (width * bits + 7) // 8
    data = bytearray(stride * height)
    for y in rows:
        for x in range(width):
            data[y * stride + (x * bits) // 8] |= ((1 << bits) - 1) << ((x * bits) % 8)
    return width, bytes(data)


def font(flags=MONO, height=20, baseline=15, x_rows=range(7, 15)):
    """A small Garmin font with a missing glyph, Latin x-height letters and digits."""
    bits = 1 if flags == MONO else 2
    header = Header(36, flags, 0, 36, 0, 0, 0x7FFF, height, baseline, 3, 0, 1, 0x12345678)
    cmap = {None: block(6, height, bits, range(2, 15))}
    for letter in armenian.LATIN_X:
        cmap[ord(letter)] = block(7, height, bits, x_rows)
    for digit in "0123456789":
        cmap[ord(digit)] = block(7, height, bits, range(4, 15))
    return encode(header, FOOTER, cmap)


def test_mono_font_round_trips_byte_identically():
    data = font()
    assert round_trips(data)
    header, footer, cmap = decode(data)
    assert header.flags == MONO and bits_per_pixel(header) == 1
    assert cmap[ord("x")][1][7] == 0b1111111


def test_two_bit_font_still_decodes_at_two_bits():
    header, _, cmap = decode(font(flags=PLAIN))
    assert bits_per_pixel(header) == 2
    assert len(cmap[ord("x")][1]) == 2 * 20


def test_unknown_flags_are_rejected():
    data = bytearray(font())
    data[2] = 0x05
    with pytest.raises(ValueError, match="not a supported Garmin bitmap font"):
        decode(bytes(data))


@pytest.mark.parametrize("bits, expected", [(1, bytes([0b101])), (2, bytes([0b110011]))])
def test_pack_sets_pixels_least_significant_first(bits, expected):
    assert armenian.pack(bytes([1, 0, 1]), 3, 1, bits) == (3, expected)


def test_host_x_height_measures_latin_letters_or_falls_back_to_nominal():
    header, _, cmap = decode(font())
    assert armenian.host_x_height(cmap, header.height, 1, 13) == 8
    assert armenian.host_x_height({None: cmap[None]}, header.height, 1, 20) == 11


@pytest.mark.parametrize("name, expected", [
    ("APAC Font, Kosugi Bold 18px, JPN", (18, 700)),
    ("APAC Font, Nanum Gothic Medium 13px, KOR", (13, 500)),
])
def test_nominal_size_reads_catalog_names(name, expected):
    assert armenian.nominal_size(name) == expected


def test_nominal_size_rejects_names_without_a_size():
    with pytest.raises(ValueError):
        armenian.nominal_size("Emoji Font")


def test_family_of_maps_every_instinct_part_to_a_distinct_marker():
    families = {armenian.family_of(part) for part in armenian.INSTINCT_3_SOLAR_PARTS}
    assert len(families) == len(armenian.FAMILIES)
    assert len({f.marker for f in armenian.FAMILIES}) == len(armenian.FAMILIES)
    with pytest.raises(ValueError):
        armenian.family_of("006-D9035-03")


@needs_noto
def test_with_armenian_adds_every_letter_and_keeps_the_hosts():
    data = font()
    outlines = armenian.Outlines(NOTO, 500)
    size = armenian.choose_size(data, outlines, 13)
    built = armenian.with_armenian(data, outlines, size)
    header, _, cmap = decode(built)
    _, _, before = decode(data)
    assert all(cp in cmap and any(cmap[cp][1]) for cp in armenian.ARMENIAN)
    assert all(cmap[cp] == tile for cp, tile in before.items())
    assert round_trips(built)


@needs_noto
def test_choose_size_matches_the_host_x_height():
    data = font(x_rows=range(8, 15))
    outlines = armenian.Outlines(NOTO, 500)
    size = armenian.choose_size(data, outlines, 13)
    header, _, _ = decode(data)
    font_at = outlines.font(size)
    heights = [armenian.ink_rows(inside, width, header.height)
               for width, inside, _ in (armenian.draw(font_at, c, header.height, header.baseline)
                                        for c in armenian.ARMENIAN_X)]
    assert abs(sorted(heights)[len(heights) // 2] - 7) <= 1


def test_tighten_keeps_one_blank_column_on_each_side():
    # 6 wide, 2 tall: ink in columns 2-3 only.
    inside = bytes([0, 0, 1, 0, 0, 0,
                    0, 0, 0, 1, 0, 0])
    assert armenian.tighten(6, inside, 2) == (4, bytes([0, 1, 0, 0,
                                                        0, 0, 1, 0]))
    assert armenian.tighten(3, bytes(6), 2) == (3, bytes(6))


@needs_noto
def test_built_glyphs_carry_no_side_bearings():
    data = font()
    outlines = armenian.Outlines(NOTO, 800)
    header, _, cmap = decode(armenian.with_armenian(data, outlines, 15))
    for cp in armenian.ARMENIAN:
        width, bitmap = cmap[cp]
        stride = (width + 7) // 8
        columns = [x for x in range(width)
                   if any(bitmap[y * stride + x // 8] >> (x % 8) & 1 for y in range(header.height))]
        assert columns[0] == armenian.SIDE_GAP and columns[-1] == width - 1 - armenian.SIDE_GAP


@needs_noto
def test_descenders_are_squashed_into_the_rows_below_the_baseline():
    outlines = armenian.Outlines(NOTO, 500)
    width, inside, lost = armenian.draw(outlines.font(24), "ք", 20, 18)
    assert lost == 0
    assert any(inside[19 * width:20 * width])


@needs_noto
def test_probe_marker_draws_the_family_digit_and_size():
    data = font()
    outlines = armenian.Outlines(NOTO, 500)
    size = armenian.choose_size(data, outlines, 13)
    marked = decode(armenian.with_armenian(data, outlines, size, marker="3-13"))[2]
    plain = decode(armenian.with_armenian(data, outlines, size))[2]
    header = decode(data)[0]
    width, inside, _ = armenian.draw(outlines.font(size), "3-13", header.height, header.baseline)
    width, inside = armenian.tighten(width, inside, header.height)
    assert marked[ord(armenian.MARKER)] == armenian.pack(inside, width, header.height, 1)
    assert marked[ord(armenian.MARKER)] != plain[ord(armenian.MARKER)]


@needs_noto
def test_font_with_armenian_is_rejected():
    outlines = armenian.Outlines(NOTO, 500)
    once = armenian.with_armenian(font(), outlines, 14)
    with pytest.raises(ValueError, match="already maps Armenian"):
        armenian.with_armenian(once, outlines, 14)


def write_stock(folder, parts):
    folder.mkdir()
    details = {}
    for part, name in parts.items():
        data = font()
        (folder / f"{part}.fnt").write_bytes(data)
        details[part] = {"version": "2.20", "name": name, "sha256": hashlib.sha256(data).hexdigest()}
    (folder / "catalog.json").write_text(json.dumps(details))


@needs_noto
def test_build_writes_one_pack_per_family_with_a_shared_host(tmp_path):
    write_stock(tmp_path / "stock", {
        "006-D8945-42": "APAC Font, Nanum Gothic Medium 13px, KOR",
        "006-D8945-43": "APAC Font, Nanum Gothic Medium 16px, KOR",
        "006-D8947-42": "APAC Font, Pridi Medium 13px, THAI",
    })
    license_file = tmp_path / "OFL.txt"
    license_file.write_text("license")
    out = tmp_path / "assets"
    manifest = armenian_build.build(tmp_path / "stock", NOTO, license_file, out, probe=True)
    assert [p["id"] for p in manifest["packs"]] == ["armenian-in-korean", "armenian-in-thai"]
    assert {p["host"] for p in manifest["packs"]} == {armenian_build.HOST}
    assert manifest["packs"][0]["parts"] == ["006-D8945-42", "006-D8945-43"]
    for entry in manifest["fonts"]:
        for kind in ("stock", "georgian"):
            assert hashlib.sha256((out / entry[kind]).read_bytes()).hexdigest() == entry[f"{kind}_sha256"]
        assert entry["stock_sha256"] != entry["georgian_sha256"]
    assert json.loads((out / "manifest.json").read_text()) == manifest


@needs_noto
def test_build_limits_families_and_rejects_unknown_ones(tmp_path):
    write_stock(tmp_path / "stock", {
        "006-D8945-42": "APAC Font, Nanum Gothic Medium 13px, KOR",
        "006-D8947-42": "APAC Font, Pridi Medium 13px, THAI",
    })
    license_file = tmp_path / "OFL.txt"
    license_file.write_text("license")
    manifest = armenian_build.build(tmp_path / "stock", NOTO, license_file, tmp_path / "a",
                                    families=["thai"])
    assert [p["id"] for p in manifest["packs"]] == ["armenian-in-thai"]
    with pytest.raises(ValueError, match="unknown families"):
        armenian_build.build(tmp_path / "stock", NOTO, license_file, tmp_path / "b",
                             families=["klingon"])


@needs_noto
def test_build_refuses_a_stock_font_that_does_not_match_its_catalog_entry(tmp_path):
    write_stock(tmp_path / "stock", {"006-D8945-42": "APAC Font, Nanum Gothic Medium 13px, KOR"})
    (tmp_path / "stock" / "006-D8945-42.fnt").write_bytes(font(height=21))
    license_file = tmp_path / "OFL.txt"
    license_file.write_text("license")
    with pytest.raises(ValueError, match="doesn't match catalog.json"):
        armenian_build.build(tmp_path / "stock", NOTO, license_file, tmp_path / "assets")


def test_aligned_mono_font_keeps_its_padding_through_a_round_trip():
    # 21 rows: 21-byte glyphs, so 4-byte alignment needs padding.
    header, footer, cmap = decode(font(height=21, baseline=16))
    cmap[0x41] = block(3, header.height, 1, range(5, 15))
    aligned = encode(header, footer, cmap, align=4)
    pad = trailing_padding(aligned)
    assert 0 < pad < 4
    assert round_trips(aligned)
    assert decode(aligned)[2][0x41] == cmap[0x41]


def test_padding_with_ink_is_rejected():
    header, footer, cmap = decode(font(height=21, baseline=16))
    cmap[0x41] = block(3, header.height, 1, range(5, 15))
    aligned = bytearray(encode(header, footer, cmap, align=4))
    aligned[-FOOTER_SIZE - 1] = 1
    with pytest.raises(ValueError):
        decode(bytes(aligned))


def test_earlier_builds_lists_each_installed_font(tmp_path):
    (tmp_path / "georgian").mkdir()
    (tmp_path / "georgian" / "006-D8947-42.fnt").write_bytes(b"12345")
    (tmp_path / "manifest.json").write_text(json.dumps({"probe": True, "fonts": [
        {"part": "006-D8947-42", "georgian": "georgian/006-D8947-42.fnt", "georgian_sha256": "ab"}]}))
    assert armenian_build.earlier_builds(tmp_path / "manifest.json") == {
        "006-D8947-42": [{"build": "probe", "sha256": "ab", "bytes": 5}]}
    assert armenian_build.earlier_builds(None) == {}


def test_describe_records_version_name_and_checksum(tmp_path):
    folder = tmp_path / "watch"
    folder.mkdir()
    data = font()
    (folder / "006-D8945-43.fnt").write_bytes(data)
    names = tmp_path / "names.json"
    names.write_text(json.dumps({"006-D8945-43": {"name": "APAC Font, Nanum Gothic Medium 16px, KOR"}}))
    details = armenian_build.describe(folder, names)
    assert details == {"006-D8945-43": {"version": "20.00", "name": "APAC Font, Nanum Gothic Medium 16px, KOR",
                                        "sha256": hashlib.sha256(data).hexdigest()}}
    assert json.loads((folder / "catalog.json").read_text()) == details


@needs_noto
def test_every_part_gets_the_same_armenian_size(tmp_path):
    write_stock(tmp_path / "stock", {
        "006-D8946-31": "APAC Font, Roboto Condensed Medium 13px, VIET",
        "006-D8946-32": "APAC Font, Roboto Condensed Medium 16px, VIET",
        "006-D8945-44": "APAC Font, Nanum Gothic Bold 18px, KOR",
        "006-D8947-42": "APAC Font, Pridi Medium 13px, THAI",
    })
    license_file = tmp_path / "OFL.txt"
    license_file.write_text("license")
    manifest = armenian_build.build(tmp_path / "stock", NOTO, license_file, tmp_path / "assets")
    assert len({f["armenian_size_px"] for f in manifest["fonts"]}) == 1
    assert {p["weight"] for p in manifest["packs"]} == {armenian_build.WEIGHT}


def test_merge_backup_keeps_originals_of_fonts_that_hold_our_build(tmp_path):
    previous, fresh = tmp_path / "previous", tmp_path / "fresh"
    previous.mkdir()
    fresh.mkdir()
    original, ours, garmins_new = font(), font(height=21, baseline=16), font(height=22, baseline=17)
    sha = lambda data: hashlib.sha256(data).hexdigest()
    (previous / "006-D8947-42.fnt").write_bytes(original)
    (previous / "006-D8947-40.fnt").write_bytes(original)
    (previous / "catalog.json").write_text(json.dumps({
        p: {"version": "2.00", "name": "APAC Font, Pridi Medium 13px, THAI", "sha256": sha(original)}
        for p in ("006-D8947-42", "006-D8947-40")}))
    (fresh / "006-D8947-42.fnt").write_bytes(ours)          # still our build
    (fresh / "006-D8947-40.fnt").write_bytes(garmins_new)   # Garmin replaced it
    (fresh / "catalog.json").write_text(json.dumps({
        "006-D8947-42": {"version": "2.00", "name": "x", "sha256": sha(ours)},
        "006-D8947-40": {"version": "2.10", "name": "x", "sha256": sha(garmins_new)}}))
    installed = tmp_path / "manifest.json"
    installed.write_text(json.dumps({"fonts": [
        {"part": "006-D8947-42", "georgian_sha256": sha(ours)},
        {"part": "006-D8947-40", "georgian_sha256": sha(ours)}]}))

    updated = armenian_build.merge_backup(fresh, previous, installed)

    merged = json.loads((fresh / "catalog.json").read_text())
    assert updated == ["006-D8947-40"]
    assert (fresh / "006-D8947-42.fnt").read_bytes() == original
    assert merged["006-D8947-42"]["sha256"] == sha(original)
    assert (fresh / "006-D8947-40.fnt").read_bytes() == garmins_new


def test_merge_backup_refuses_our_build_without_an_original(tmp_path):
    previous, fresh = tmp_path / "previous", tmp_path / "fresh"
    previous.mkdir()
    fresh.mkdir()
    ours = font()
    (fresh / "006-D8947-42.fnt").write_bytes(ours)
    digest = hashlib.sha256(ours).hexdigest()
    (fresh / "catalog.json").write_text(json.dumps({"006-D8947-42": {"version": "2.00", "name": "x", "sha256": digest}}))
    installed = tmp_path / "manifest.json"
    installed.write_text(json.dumps({"fonts": [{"part": "006-D8947-42", "georgian_sha256": digest}]}))
    with pytest.raises(ValueError, match="no original"):
        armenian_build.merge_backup(fresh, previous, installed)


def test_merge_backup_refuses_an_armenian_font_it_does_not_know(tmp_path):
    previous, fresh = tmp_path / "previous", tmp_path / "fresh"
    previous.mkdir()
    fresh.mkdir()
    unknown = font()
    header, footer, cmap = decode(unknown)
    cmap[0x0531] = cmap[ord("x")]
    unknown = encode(header, footer, cmap)
    digest = hashlib.sha256(unknown).hexdigest()
    (fresh / "006-D8947-42.fnt").write_bytes(unknown)
    (fresh / "catalog.json").write_text(json.dumps({"006-D8947-42": {"version": "2.00", "name": "x", "sha256": digest}}))
    installed = tmp_path / "manifest.json"
    installed.write_text(json.dumps({"fonts": [{"part": "006-D8947-42", "georgian_sha256": "00"}]}))
    with pytest.raises(ValueError, match="none of our known builds"):
        armenian_build.merge_backup(fresh, previous, installed)


def test_merge_backup_recognises_earlier_builds_and_needs_the_manifest(tmp_path):
    previous, fresh = tmp_path / "previous", tmp_path / "fresh"
    previous.mkdir()
    fresh.mkdir()
    original = font()
    sha = lambda data: hashlib.sha256(data).hexdigest()
    (previous / "006-D8947-42.fnt").write_bytes(original)
    (previous / "catalog.json").write_text(json.dumps({"006-D8947-42": {"version": "2.00", "name": "x", "sha256": sha(original)}}))
    old_build = font(height=23, baseline=18)
    (fresh / "006-D8947-42.fnt").write_bytes(old_build)
    (fresh / "catalog.json").write_text(json.dumps({"006-D8947-42": {"version": "2.00", "name": "x", "sha256": sha(old_build)}}))
    with pytest.raises(ValueError, match="is missing"):
        armenian_build.merge_backup(fresh, previous, tmp_path / "no-such-manifest.json")
    installed = tmp_path / "manifest.json"
    installed.write_text(json.dumps({"fonts": [{"part": "006-D8947-42", "georgian_sha256": "00",
                                                "earlier_georgian": [{"build": "probe", "sha256": sha(old_build), "bytes": 1}]}]}))
    assert armenian_build.merge_backup(fresh, previous, installed) == []
    assert (fresh / "006-D8947-42.fnt").read_bytes() == original
