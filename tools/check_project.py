"""Verify distribution inputs using only Python's standard library."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import posixpath
import re
import struct
import subprocess
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]
HW = ROOT / "hardware"
BOOK = "print/Pitwall-DDU-3D-Print-v0.29.pdf"
CATALOG = "shared/tracks/pitwall-iracing.json.gz"
CATALOG_SHA = "c6aee16c4fc9e21b4fe5e5c1099d286df802a5a460e6a01bb79375a683a1f362"
CLIPS = {"shared/samples/spa-pit.race": 377, "shared/samples/spa-recording.race": 2222}
THEMES = "redbull bmw mercedes honda toyota porsche mazda nissan ferrari mclaren".split()
FORBIDDEN_SUFFIX = set((".ibt .shtl .rpy .dat .stp .blend .blend1 .log .dmp .bak .bin .dll .exe .pdb "
                        ".map .elf .wasm .pyc .zip .7z .bundle .pfx .p12 .key .pem .kdbx").split())
FORBIDDEN_NAMES = {"buttons.json", "sdkconfig", "sdkconfig.old", "racedisplay.html",
                   "generated_packets.txt", "all-layouts.txt", "thumbs.db", "desktop.ini"}
FORBIDDEN_FOLDERS = {"maprecords", "maprecordscloud", "pluginsdata", "node_modules", "build",
                     "__pycache__", "managed_components", "dist", "runtime", "private",
                     "backup", "verification", ".git"}
PROFILE = re.compile(rb"(?i)(?:[a-z]:[\\/]+(?:users|documents and settings)[\\/]+[^\\/]+[\\/]"
                     rb"|/(?:Users|home)/[A-Za-z0-9._-]+/)")
SECRET = re.compile(rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|"
                    rb"(?:gh[opusr]_|github_pat_)[a-zA-Z0-9_]{30,}|AKIA[A-Z0-9]{16}")


def require(test, message):
    if not test:
        raise ValueError(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def checksums(data):
    return "".join(f"{digest(data[name])}  {name}\n" for name in sorted(data)).encode("utf-8")


def clean_data(name, data):
    require(data and len(data) < 50 * 1024 * 1024, "Empty or oversized file: " + name)
    for subject in (data, data.replace(b"\0", b"")):
        require(not PROFILE.search(subject), "Local profile path in " + name)
        require(not SECRET.search(subject), "Possible secret in " + name)


def read_hardware():
    # Include only reviewed manufacturing outputs. Never traverse CAD exports or reference files.
    names = [BOOK, "BOM.csv", "source/validation.json"]
    for pattern, count in [
        ("print/stl/*.stl", 2), ("print/stl/gauges/*.stl", 4), ("cad/step/*.step", 4), ("cad/cut/*.dxf", 1),
        ("drawings/a4/*.pdf", 5), ("drawings/a4/*.png", 1), ("drawings/a3/*.pdf", 3),
        ("drawings/a3/*.dxf", 3), ("drawings/a3/*.png", 3), ("renders/*.png", 9)
    ]:
        files = [p.relative_to(HW).as_posix() for p in HW.glob(pattern)]
        require(len(files) == count, f"Expected {count} files matching hardware/{pattern}")
        names.extend(files)
    data = {}
    for name in names:
        path = HW / name
        require(path.resolve().is_relative_to(HW) and not path.is_symlink(), "Unexpected path " + name)
        data[name] = path.read_bytes()
    return data


def validate_hardware(data):
    require(checksums(data) == (HW / "SHA256SUMS.txt").read_bytes(), "Hardware checksum mismatch")
    ref = json.loads(data["source/validation.json"])
    require(digest((HW / "source/parameters.json").read_bytes()) == ref["parameters_sha256"],
            "Mechanical parameter snapshot changed")
    meshes = [Path(name).stem for name in data if name.endswith(".stl")]
    require(len(set(meshes)) == len(meshes) and set(meshes) == set(ref["parts"]),
            "STL set differs from the validated parts")
    for name, content in data.items():
        if name.endswith(".stl"):
            triangles, = struct.unpack("<I", content[80:84])
            require(triangles > 0 and len(content) == 84 + 50 * triangles, "Unexpected STL " + name)
        elif name.endswith(".pdf"):
            require(content.startswith(b"%PDF-") and content.rstrip().endswith(b"%%EOF"), name)
        elif name.endswith(".step"):
            require(content.startswith(b"ISO-10303-21;"), name)
    print(f"Hardware checksums OK ({len(data)} files, 6 printable meshes, print guide)")


def validate_routes():
    packed = (ROOT / CATALOG).read_bytes()
    require(digest(packed) == CATALOG_SHA, "Unexpected route source")
    records = json.loads(gzip.decompress(packed))
    require(len(records) == len({r["id"] for r in records}) == 389, "TrackID count")
    require(len({r["venue"] for r in records}) == 141, "Venue count")
    require(len({tuple(r["points"]) for r in records}) == 358, "Distinct paths")
    require({r["id"] for r in records if r["open"]} == {398, 399}, "Open routes")
    for r in records:
        pts = r["points"]
        require(r["source"] == "SRA" and r["ref"] and len(pts) == 512 and
                all(type(v) is int and 0 <= v <= 12000 for v in pts) and max(pts) == 12000 and
                min(pts[::2]) == min(pts[1::2]) == 0, "Route " + str(r["id"]))
    for path, count in CLIPS.items():
        rows = (ROOT / path).read_text(encoding="ascii").splitlines()
        require(len(rows) == count, path)
        for row in rows:
            fields = row.split("|")
            require(len(fields) == 8 and fields[1] == "523" and fields[-1].split(",")[3] == "DRIVER"
                    and re.findall("[a-zA-Z]+", row) == ["REPLAY", "DRIVER"]
                    and fields[0].endswith("\tREPLAY5"), "Unexpected replay fields in " + path)
    print("Route attribution and anonymous replay fields OK (389 layouts, 2599 frames)")


def validate_themes():
    ids = [t["id"] for t in json.loads((ROOT / "shared/themes/themes.json").read_text(encoding="utf-8"))]
    require(len(ids) == 10 and set(ids) == set(THEMES) and ids[0] == "redbull", "Theme registry")
    folder = ROOT / "apps/simhub/assets"
    require(len(list(folder.glob("*.png"))) == 30, "Expected 30 plugin previews")
    for i, theme in enumerate(ids):
        for page in ("timing", "gaps", "positions"):
            name = (theme + "-" if i else "") + page + ".png"
            data = (folder / name).read_bytes()
            require(data.startswith(b"\x89PNG\r\n\x1a\n") and
                    struct.unpack(">II", data[16:24]) == (800, 480), name)


def inventory():
    if (ROOT / ".git").exists():
        raw = subprocess.check_output(["git", "ls-files", "-z"], cwd=ROOT)
        return set(raw.decode("utf-8").strip("\0").split("\0")) - {""}
    # Source downloads have no index. Prune generated data before descending
    # so this check also works after the documented web/firmware/CAD builds.
    skip = {"managed_components", "__pycache__", "verification", ".git", ".venv",
            ".pytest_cache", ".zig-cache", "zig-cache", ".vscode", ".idea"}
    local = {"hardware/source/exports", "hardware/source/renders", "hardware/reference",
             "firmware/build", "dist", "build"}
    paths = set()
    for base, folders, names in os.walk(ROOT):
        parent = Path(base).relative_to(ROOT)
        for name in folders[:]:
            rel = (parent / name).as_posix()
            if (name in skip or name.startswith(".venv") or rel in local or
                    rel.startswith(("firmware/build-", "dist-"))):
                folders.remove(name)
        for name in names:
            rel = (parent / name).as_posix()
            if rel not in ("firmware/sdkconfig", "firmware/sdkconfig.old"):
                paths.add(rel)
    return paths


def check_links(name, content, files):
    text = content.decode("utf-8-sig")
    links = re.findall(r"\[[^\]\n]*\]\(([^)\n]+)\)", text)
    links += re.findall(r'<(?:a|img)\b[^>]*?\s(?:href|src)="([^"]+)"', text)
    stl_links = []
    for link in links:
        item = urlsplit(link)
        if item.scheme in {"https", "http", "mailto"} or not item.path:
            continue
        target = posixpath.normpath(posixpath.join(posixpath.dirname(name), unquote(item.path)))
        require(target in files or any(x.startswith(target + "/") for x in files),
                f"Broken or case-mismatched link in {name}: {link}")
        if target.endswith(".stl"):
            stl_links.append(target)
    if name in {"docs/MAKE.html", "START-HERE.html"}:
        meshes = {path for path in files if path.endswith(".stl")}
        require(len(stl_links) == len(meshes) == 6 and set(stl_links) == meshes,
                f"{name} must link to both parts and all four gauges")
    return len(links)


def validate_tree(files):
    require({"README.md", "LICENSE", "docs/MAKE.html", "hardware/LICENSE.md", "licenses/README.md",
             "firmware/CMakeLists.txt", "apps/simulator/build.py", "apps/simhub/build.ps1",
             "apps/manager/src/manager.py", "shared/display/lv_conf.h", "docs/BUILD.md",
             "hardware/SHA256SUMS.txt", CATALOG, *CLIPS} <= files, "Source inventory incomplete")
    require(len({s.casefold() for s in files}) == len(files), "Case-insensitive name collision")
    # Block accidental reintroduction of old workspaces and private local copies.
    legacy = {"main", "desktop", "simhub", "assets", "bridge", "pitwall-ddu",
              "驾驶版", "固件备份", "构建依赖", "pitwall-ddu-releases"}
    links = 0
    for name in sorted(files):
        rel = PurePosixPath(name.casefold())
        require(rel.parts[0] not in legacy, "Unexpected legacy project path: " + name)
        p = ROOT / name
        require(not rel.is_absolute() and ".." not in rel.parts and p.resolve().is_relative_to(ROOT)
                and not p.is_symlink() and p.is_file(), "Unexpected or missing source " + name)
        require(rel.suffix not in FORBIDDEN_SUFFIX and rel.name not in FORBIDDEN_NAMES and
                not rel.name.startswith(".env") and not FORBIDDEN_FOLDERS.intersection(rel.parts)
                and not name.startswith(("hardware/reference/", "hardware/source/exports/",
                                         "hardware/source/renders/", "shared/themes/brands/"))
                and (rel.suffix != ".gz" or name == CATALOG)
                and (rel.suffix != ".race" or name in CLIPS)
                and (rel.suffix != ".csv" or name in {"firmware/partitions.csv", "hardware/BOM.csv"}),
                "Do not distribute " + name)
        data = p.read_bytes()
        clean_data(name, data)
        if name.endswith(".md") or name == "docs/MAKE.html":
            links += check_links(name, data, files)
    print(f"Source inventory OK ({len(files)} files, {links} documentation links)")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--refresh-hardware", action="store_true",
                        help="Rewrite the checksum list after an intentional, reviewed hardware change")
    args = parser.parse_args()
    hardware = read_hardware()
    if args.refresh_hardware:
        (HW / "SHA256SUMS.txt").write_bytes(checksums(hardware))
        print("Updated hardware/SHA256SUMS.txt. Review and stage the new checksums.")
    validate_hardware(hardware)
    if args.refresh_hardware:
        return
    validate_routes()
    validate_themes()
    files = inventory()
    require({"hardware/" + name for name in hardware} <= files, "Missing hardware in source tree")
    validate_tree(files)


if __name__ == "__main__":
    main()
