"""Offline tests. These commands never open a physical serial port or install a plugin."""
import argparse
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def run(*cmd):
    print("+", *cmd, flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True)


def native(zig, packets=None):
    compiler = [zig, "cc"] if zig else ["cc"]
    sources = ["main/race_model.c", "main/race_packet.c", "main/race_map.c"]
    with tempfile.TemporaryDirectory() as folder:
        for test in ["desktop/test_model.c", "desktop/test_protocol.c",
                     "SimHub/tests/test_c_protocol.c"]:
            plugin = test.startswith("SimHub/")
            if plugin and not packets:
                continue
            exe = Path(folder) / (Path(test).stem + (".exe" if sys.platform == "win32" else ""))
            run(*compiler, "-O2", "-std=gnu11", "-Imain", test, *sources, "-lm", "-o", exe)
            run(exe, *([packets / "generated_packets.txt"] if plugin else []))
            if plugin:
                run(exe, packets / "all-layouts.txt")


def compare_packets(folder):
    sys.path.insert(0, str(ROOT / "bridge"))
    from circuit_cache import CATALOG, _read, packets
    lines = (folder / "all-layouts.txt").read_bytes().splitlines()
    ids = set()
    for base in range(0, len(lines), 5):
        number = int(lines[base].split(b"|")[1])
        if number in ids or packets(number)[1].splitlines() != lines[base:base+4]:
            raise ValueError(f"Unexpected or duplicate MAP1 data for layout {number}")
        ids.add(number)
    if ids != set(_read(CATALOG)) or len(lines) != 5*len(ids):
        raise ValueError("C# and Python catalogs differ")
    print(len(ids), "identical Python/SimHub packet sets")


def web(cache, packets):
    cached = ["--cache", cache] if cache else []
    simhub = ["--simhub", packets / "generated_packets.txt"] if packets else []
    run("node", "desktop/check_display.mjs", *cached, *simhub)
    run("node", "desktop/check_web_themes.mjs")
    run("node", "desktop/check_liveries.mjs", *cached)
    if packets:
        (ROOT / "verification").mkdir(exist_ok=True)
        run("node", "SimHub/tests/check_circuits.mjs", packets / "all-layouts.txt",
            *cached, "--gallery", ROOT / "verification/Circuits.html")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", action="store_true", help="Test C models and packets")
    parser.add_argument("--zig", help="Use Zig instead of the system C compiler")
    parser.add_argument("--bridge", action="store_true", help="Run the Windows Python suite")
    parser.add_argument("--web", action="store_true", help="Test the built RaceDisplay.html")
    parser.add_argument("--cache", type=Path, help="Also exercise a cached rendering WASM")
    parser.add_argument("--simhub", type=Path, help="Test output folder from SimHub/tests/test.ps1")
    parser.add_argument("--cad", action="store_true", help="Audit all checked-in mechanical files")
    args = parser.parse_args()
    if not any((args.native, args.bridge, args.web, args.cad, args.simhub)):
        parser.error("Choose at least one test suite.")
    if args.zig:
        args.zig = shutil.which(args.zig) or str(Path(args.zig).resolve())
    if args.simhub:
        args.simhub = args.simhub.resolve()
        compare_packets(args.simhub)
    if args.native:
        native(args.zig, args.simhub)
    if args.bridge:
        run(sys.executable, "-B", "-X", "utf8", "-m", "unittest", "discover", "-s", "bridge",
            "-p", "test_*.py")
        run(sys.executable, "-B", "bridge/board_live_qa.py", "--self-test")
    if args.web:
        web(args.cache.resolve() if args.cache else None, args.simhub)
    if args.cad:
        run(sys.executable, "-B", "hardware/source/verify.py")


if __name__ == "__main__":
    main()
