"""Offline tests. These commands never open a physical serial port or install a plugin."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def run(*cmd, env=None):
    print("+", *cmd, flush=True)
    subprocess.run(cmd, cwd=ROOT, check=True, env=env)


def native(zig, packets=None):
    compiler = [zig, "cc"] if zig else ["cc"]
    sources = ["shared/telemetry/race_model.c", "shared/telemetry/race_packet.c", "shared/telemetry/race_map.c"]
    with tempfile.TemporaryDirectory() as folder:
        for test in ["shared/tests/test_model.c", "shared/tests/test_protocol.c",
                     "apps/simhub/tests/test_c_protocol.c"]:
            plugin = test.startswith("apps/simhub/")
            if plugin and not packets:
                continue
            exe = Path(folder) / (Path(test).stem + (".exe" if sys.platform == "win32" else ""))
            run(*compiler, "-O2", "-std=gnu11", "-Ishared/telemetry", test, *sources, "-lm", "-o", exe)
            run(exe, *([packets / "generated_packets.txt"] if plugin else []))
            if plugin:
                run(exe, packets / "all-layouts.txt")


def compare_packets(folder):
    sys.path.insert(0, str(ROOT / "apps/manager/src"))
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
    run("node", "apps/simulator/tests/check_display.mjs", *cached, *simhub)
    run("node", "apps/simulator/tests/check_web_themes.mjs")
    run("node", "apps/simulator/tests/check_liveries.mjs", *cached)
    if packets:
        run("node", "apps/simhub/tests/check_circuits.mjs", packets / "all-layouts.txt",
            *cached, "--gallery", ROOT / "build/web/Circuits.html")
        if sys.platform == "win32":
            run(sys.executable, "apps/simhub/tests/compare_dashboard.py", packets)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", action="store_true", help="Test C models and packets")
    parser.add_argument("--zig", help="Use Zig instead of the system C compiler")
    parser.add_argument("--manager", "--bridge", action="store_true", help="Run the Windows Python suite")
    parser.add_argument("--web", action="store_true", help="Test the built RaceDisplay.html")
    parser.add_argument("--cache", type=Path, help="Also exercise a cached rendering WASM")
    parser.add_argument("--simhub", type=Path, nargs="?", const=ROOT / "build/tests/simhub",
                        help="Check data created by apps/simhub/tests/test.ps1 (optionally give its output folder)")
    parser.add_argument("--cad", action="store_true", help="Audit all checked-in mechanical files")
    args = parser.parse_args()
    if not any((args.native, args.manager, args.web, args.cad, args.simhub)):
        parser.error("Choose at least one test suite.")
    if args.zig:
        args.zig = shutil.which(args.zig) or str(Path(args.zig).resolve())
    if args.simhub:
        args.simhub = args.simhub.resolve()
        compare_packets(args.simhub)
    if args.native:
        native(args.zig, args.simhub)
    if args.manager:
        base = ROOT / "apps/manager"
        search = os.pathsep.join(str(base / folder) for folder in ("src", "diagnostics"))
        run(sys.executable, "-B", "-X", "utf8", "-m", "unittest", "discover",
            "-s", base / "tests", "-p", "test_*.py", env=dict(os.environ, PYTHONPATH=search))
        run(sys.executable, "-B", base / "diagnostics/board_live_qa.py", "--self-test")
    if args.web:
        web(args.cache.resolve() if args.cache else None, args.simhub)
    if args.cad:
        run(sys.executable, "-B", "hardware/source/verify.py")


if __name__ == "__main__":
    main()
