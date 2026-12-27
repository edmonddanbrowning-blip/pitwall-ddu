"""Build fixed-layout release ZIPs and verify each extracted file in memory."""
import argparse
import base64
import gzip
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import struct
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from check_project import (ROOT, CATALOG, CLIPS, checksums, digest, require, clean_data,
                           check_links, read_hardware, validate_hardware, validate_routes,
                           validate_themes)

VERSION = "2.1.0"
PLUGIN_VERSION = "2.1.1"
HARDWARE = "0.29"
SUMS = "SHA256SUMS.txt"
FLASH = """--flash_mode dio --flash_freq 80m --flash_size 16MB
0x0 bootloader/bootloader.bin
0x10000 spa_race_display.bin
0x8000 partition_table/partition-table.bin"""
TABLE_SHA = "063be23fe8487bbe60aef739e410e1e640c578c8d505b55e5a237d4afa94d838"


def load(path):
    p = ROOT / path
    require(p.resolve().is_relative_to(ROOT) and not p.is_symlink(), "External source " + str(p))
    raw = p.read_bytes()
    if p.suffix == ".cmd":
        return raw.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    return raw


def files(*names):
    return {name: load(name) for name in names}


def write_checked(folder, stem, items):
    require(SUMS not in items and len(set(n.lower() for n in items)) == len(items),
            "Duplicate release entry")
    for name, data in items.items():
        rel = PurePosixPath(name)
        require(not rel.is_absolute() and ".." not in rel.parts and "\\" not in name
                and ":" not in name and rel.as_posix() == name, "Bad ZIP path " + name)
        clean_data(name, data)
        if name.endswith(".md") or name == "START-HERE.html":
            check_links(name, data, set(items))
    content = dict(items, **{SUMS: checksums(items)})
    path = folder / (stem + ".zip")
    with ZipFile(path, "w", compression=ZIP_DEFLATED, compresslevel=9) as z:
        for name in sorted(content):
            entry = ZipInfo(stem + "/" + name, date_time=(2026, 12, 26, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = 0o100644 << 16
            z.writestr(entry, content[name], compress_type=ZIP_DEFLATED, compresslevel=9)
    with ZipFile(path) as z:
        require(z.testzip() is None, "Bad CRC " + path.name)
        require(z.namelist() == [stem + "/" + n for n in sorted(content)], path.name)
        unpacked = {name: z.read(stem + "/" + name) for name in content}
        actual = unpacked.pop(SUMS)
        require(checksums(unpacked) == actual and unpacked == items, "Bad manifest " + path.name)
    print(f"OK {path.name} ({len(content)} files, {path.stat().st_size:,} bytes)")
    return path


def maker_guide(*, print_only):
    """Adapt the single offline source guide to each extracted release layout."""
    page = load("docs/MAKE.html").decode("utf-8")
    if print_only:
        page, count = re.subn(r"<!-- software -->.*?<!-- /software -->", "", page, flags=re.S)
        page = (page.replace("../hardware/print/", "").replace("../hardware/cad/", "")
                .replace("../hardware/", "").replace("hardware/print/stl/", "stl/"))
    else:
        entry = ('<p id="software-entry">直接打开<a href="apps/manager/RaceDisplay.html">离线仪表</a>'
                 '或<a href="apps/manager/Circuits.html">赛道图册</a>。固件在 <code>firmware/</code>，'
                 '插件在 <code>apps/simhub/</code>，无需重新编译。</p>')
        page, count = re.subn(r'<p id="software-entry">.*?</p>', entry, page, flags=re.S)
        page = page.replace('href="../', 'href="').replace('src="../', 'src="')
    require(count == 1, "Missing or repeated software section in docs/MAKE.html")
    return page.encode("utf-8")


def hardware_packages(inputs):
    common = {"LICENSE.md": load("hardware/LICENSE.md")}
    for name, data in inputs.items():
        if name.startswith(("print/stl/", "cad/step/")):
            continue
        if name.startswith("renders/") and not name.startswith(("renders/01_", "renders/08_")):
            continue
        common[re.sub(r"^(print|cad|source)/", "", name)] = data

    def pack(folder, parts):
        # Keep stl/ next to the print guide so its printed paths work offline.
        readme = load(f"hardware/{folder}/README.md")
        readme = re.sub(rb"\]\(\.\./(?:(?:print|cad)/)?", b"](", readme)
        entries = {n.removeprefix(folder + "/"): d for n, d in inputs.items()
                   if n.startswith(folder + "/" + parts + "/")}
        return {**common, "README.md": readme, **entries}

    printable = pack("print", "stl")
    printable["START-HERE.html"] = maker_guide(print_only=True)
    return {"3D-Print": printable, "STEP-DXF": pack("cad", "step")}


def complete_kit(hardware, software):
    # Keep the repository's relative paths so the BOM, drawings and instructions stay linked.
    items = files("LICENSE", "hardware/LICENSE.md", "hardware/print/README.md",
                  "hardware/cad/README.md", "hardware/" + SUMS)
    items.update({"hardware/" + name: data for name, data in hardware.items()})
    for package, directory in (("Firmware", "firmware"), ("Desktop", "apps/manager"),
                               ("SimHub", "apps/simhub")):
        for name, data in software[package].items():
            target = name if name.startswith("licenses/") else directory + "/" + name
            require(items.setdefault(target, data) == data, "Conflicting release files: " + target)
    items["START-HERE.html"] = maker_guide(print_only=False)
    return items


def firmware(build):
    require((build / "flash_args").read_text(encoding="ascii").strip() == FLASH, "Flash options changed")
    info = json.loads((build / "project_description.json").read_text(encoding="utf-8"))
    require(info["target"] == "esp32s3" and info["project_name"] == "spa_race_display"
            and info["project_version"] == VERSION + "-pitwall", "Wrong firmware build")
    images = {"flash_args": (FLASH + "\n").encode("ascii")}
    for line in FLASH.splitlines()[1:]:
        offset, name = line.split()
        p = build / name
        require(p.resolve().is_relative_to(build) and not p.is_symlink(), name)
        data = p.read_bytes()
        if offset == "0x8000":
            require(digest(data) == TABLE_SHA, "Unexpected partition table")
        else:
            require(data[:1] == b"\xe9" and data[12:14] == b"\x09\x00" and data[23] == 1 and
                    hashlib.sha256(data[:-32]).digest() == data[-32:], "Invalid ESP32-S3 image " + name)
            if offset == "0x10000":
                require(data[48:80].rstrip(b"\0") == (VERSION + "-pitwall").encode("ascii") and
                        data[80:112].rstrip(b"\0") == b"spa_race_display" and len(data) <= 0x400000,
                        "Incorrect application version, name or size")
            else:
                require(len(data) <= 0x8000, "Bootloader too large")
        images[name] = data
    return {**images, "README.md": load("firmware/README.md"),
            "partitions.csv": load("firmware/partitions.csv")}


def common_notices():
    firmware = ("Apache-2.0", "FreeRTOS", "GCC-runtime-exception", "GPL-3.0",
                "Mbed-TLS", "Newlib", "TLSF")
    web = ("Zig", "cloudlibc", "musl", "wasi-LICENSE", "wasi-LICENSE-APACHE",
           "wasi-LICENSE-APACHE-LLVM", "wasi-LICENSE-MIT")
    return files("licenses/windows/MinGW-w64.txt", "licenses/MIT.txt", "licenses/README.md", "licenses/LVGL.txt",
                 "licenses/Montserrat.txt", "licenses/tracks/README.md",
                 "licenses/tracks/SIMRacingApps-LICENSE.txt", "licenses/tracks/SIMRacingApps-NOTICE.txt",
                 *[f"licenses/firmware/{name}.txt" for name in firmware],
                 *[f"licenses/web/{name}.txt" for name in web])


def verify_preview(preview):
    # The browser file and DLL both carry base64-encoded WebAssembly. A scan
    # of the outer HTML alone cannot see paths in native assertion strings.
    chunks = re.findall(rb"atob\('([A-Za-z0-9+/=]+)'\)", preview)
    require(len(chunks) == 3, "Unexpected embedded data in browser preview")
    drive, pit, wasm = (base64.b64decode(chunk, validate=True) for chunk in chunks)
    require(drive == load("shared/samples/spa-recording.race") and pit == load("shared/samples/spa-pit.race"),
            "Rebuild embedded replays")
    require(wasm.startswith(b"\x00asm\x01\x00\x00\x00"), "Missing browser WebAssembly")
    clean_data("embedded race.wasm", wasm)


def software_packages(build):
    validate_routes()
    validate_themes()
    licenses = common_notices()
    preview = load("build/web/RaceDisplay.html")
    html, dll = "WaveshareRaceDisplay.lvgl.html", "WaveshareRaceDisplay.SimHubPlugin.dll"
    plugin = {n: load("build/simhub/" + n) for n in (html, dll)}
    require(plugin[html] == preview and b"<!-- SIMHUB_HOST -->" in preview and
            VERSION.encode() in preview and b"{{RACE_WASM}}" not in preview, "Rebuild browser and plugin")
    verify_preview(preview)
    require(plugin[dll].startswith(b"MZ") and PLUGIN_VERSION.encode() in plugin[dll]
            and preview in plugin[dll], "Stale plugin binary")
    for arch, machine in [("x64", 0x8664), ("x86", 0x14c)]:
        name = f"Pitwall.Dashboard.{arch}.dll"
        library = load("build/simhub/" + name)
        require(library == load("build/native/" + name), "Rebuild SimHub after native changes")
        header, = struct.unpack_from("<I", library, 60)
        require(library[:2] == b"MZ" and library[header:header + 6] == b"PE\0\0" + struct.pack("<H", machine)
                and all(entry in library for entry in (b"pitwall_render", b"pitwall_track", b"pitwall_labels"))
                and name.encode() in plugin[dll], "Wrong dashboard renderer " + name)
        plugin[name] = library
    for name in [CATALOG, "shared/themes/themes.json", "apps/simhub/src/Pitwall.xaml",
                 *[p.relative_to(ROOT).as_posix() for p in (ROOT / "apps/simhub/assets").glob("*.png")]]:
        require(load(name) in plugin[dll], "Rebuild plugin for resource " + name)
    gallery = load("build/web/Circuits.html")
    match = re.search(rb"const data=(\[.*?\]),shortcuts=", gallery)
    require(match, "Rebuild track gallery")
    rows = json.loads(match.group(1))
    ids = {r["id"] for r in json.loads(gzip.decompress(load(CATALOG)))}
    require(len(rows) == len(ids) and {r["id"] for r in rows} == ids and
            all(r["pic"].startswith("iVBORw0KGgo") for r in rows), "Gallery does not match catalog")
    desktop = {name: load("apps/manager/" + name) for name in (
        "README.md", "start-manager.cmd", "setup-manager.cmd", "requirements.txt",
        "src/bindings.py", "src/circuit_cache.py", "src/drive.py", "src/manager.html",
        "src/manager.py", "src/runtime_paths.py", "src/telemetry.py", "src/win_input.py")}
    for name in (CATALOG, *CLIPS, "shared/themes/pitwall.svg"):
        desktop["data/" + name.removeprefix("shared/")] = load(name)
    desktop.update({"RaceDisplay.html": preview, "Circuits.html": gallery})
    plugin["README.md"] = load("apps/simhub/README.md")
    plugin["Circuits.html"] = gallery
    return {"Firmware": {**licenses, **firmware(build)}, "Desktop": {**licenses, **desktop},
            "SimHub": {**licenses, **plugin}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=ROOT / "dist")
    parser.add_argument("--hardware-only", action="store_true", help="No compilers or build artifacts needed")
    parser.add_argument("--firmware-build", type=Path, default=ROOT / "firmware/build")
    parser.add_argument("--replace", action="store_true", help="Permit replacing same-named release files")
    args = parser.parse_args()
    folder = args.out.resolve()
    require(folder != ROOT and folder != ROOT / "hardware", "Choose a dedicated output directory")
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        archives = []
        hardware = read_hardware()
        validate_hardware(hardware)
        for name, data in hardware_packages(hardware).items():
            archives.append(write_checked(Path(temp), f"Pitwall-DDU-{HARDWARE}-{name}", data))
        if not args.hardware_only:
            software = software_packages(args.firmware_build.resolve())
            for name, data in software.items():
                version = PLUGIN_VERSION if name == "SimHub" else VERSION
                archives.append(write_checked(Path(temp), f"Pitwall-DDU-{version}-{name}", data))
            archives.append(write_checked(Path(temp), f"Pitwall-DDU-{PLUGIN_VERSION}-Complete",
                                          complete_kit(hardware, software)))
        manifest = Path(temp) / ("SHA256SUMS-hardware.txt" if args.hardware_only else SUMS)
        manifest.write_bytes(checksums({p.name: p.read_bytes() for p in archives}))
        for path in [*archives, manifest]:
            dest = folder / path.name
            require(not dest.is_symlink() and (args.replace or not dest.exists() or
                    dest.read_bytes() == path.read_bytes()), f"{dest} exists. Change --out or use --replace.")
        for path in [*archives, manifest]:
            path.replace(folder / path.name)
        print("Verified releases in", folder)


if __name__ == "__main__":
    main()
