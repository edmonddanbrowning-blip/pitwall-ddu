"""Build a standalone browser simulator with LVGL 9.2.2 and Zig 0.13."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


def main():
    project = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser()
    parser.add_argument("--zig", required=True, type=Path)
    parser.add_argument("--lvgl", required=True, type=Path)
    parser.add_argument("--build-dir", required=True, type=Path)
    parser.add_argument("--lvgl-only", action="store_true")
    parser.add_argument("--cache-test", action="store_true",
                        help="Build a two-buffer RGB565 cache test module without replacing RaceDisplay.html")
    args = parser.parse_args()
    zig = Path(shutil.which(str(args.zig)) or args.zig).resolve()
    lvgl, build = args.lvgl.resolve(), args.build_dir.resolve()
    if not zig.is_file():
        parser.error("Zig not found. Pass the Zig 0.13.0 executable with --zig.")
    if not (lvgl / "lvgl.h").is_file() or not (lvgl / "src" / "lv_init.c").is_file():
        parser.error("Pass the LVGL 9.2.2 root (containing lvgl.h and src/) with --lvgl.")
    build.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, ZIG_GLOBAL_CACHE_DIR=str(build / "zig-cache"))
    target = "wasm32-wasi"
    opts = ["-target", target, "-O2", "-g0", "-std=gnu11",
            "-DLV_CONF_INCLUDE_SIMPLE=1", "-I", str(project), "-I", str(lvgl),
            "-I", str(project / "main")]
    # LVGL assertions expand __FILE__ into strings even with debug symbols off.
    # Use logical source names inside the portable module, including vendor code.
    for path, label in ((project, "pitwall"), (lvgl, "lvgl"), (build, "generated")):
        opts.append(f"-ffile-prefix-map={path}={label}")
    flags = hashlib.sha256(repr([str(zig), opts]).encode()).hexdigest()[:10]
    src = lvgl / "src"
    headers = [*src.rglob("*.h"), *project.glob("*.h"), *(project / "main").glob("*.h")]
    vendor_stamp = max(p.stat().st_mtime for p in headers if p.is_relative_to(src) or p.parent == project)
    app_stamp = max(p.stat().st_mtime for p in headers)

    artwork = build / "livery_art.c"

    def compile_one(file):
        is_vendor = file.is_relative_to(src)
        key = ("generated_art" if file == artwork else
               str(file.relative_to(src if is_vendor else project)).replace(os.sep, "_"))
        test = args.cache_test and not is_vendor
        if test:
            key = "cached_" + key
        obj = build / (flags + "_" + key + ".o")
        stamp = max(file.stat().st_mtime, vendor_stamp if is_vendor else app_stamp)
        if file.name == "race_model.c":
            stamp = max(stamp, (file.parent / "spa_trace.inc").stat().st_mtime)
        if not obj.exists() or obj.stat().st_mtime < stamp:
            extra = ["-DRACE_PAN_CACHE_TEST=1"] if test else []
            subprocess.run([zig, "cc", *opts, *extra, "-c", file, "-o", obj], env=env, check=True)
        return obj

    with ThreadPoolExecutor(max_workers=min(6, os.cpu_count() or 2)) as pool:
        vendor = list(pool.map(compile_one, sorted(src.rglob("*.c"))))
        if args.lvgl_only:
            print(f"Compiled {len(vendor)} LVGL objects", flush=True)
            return
        subprocess.run([sys.executable, project / "assets/liveries.py", "--out", artwork], check=True)
        app = list(pool.map(compile_one, [project / "desktop" / "browser.c", artwork,
                            *(project / "main" / name for name in
                              ("race_ui.c", "race_drag.c", "race_pan_cache.c", "race_model.c", "race_packet.c", "race_map.c",
                               "team_boot.c"))]))
    # A response file also avoids Windows' command-line length limit.
    rsp = build / "link.rsp"
    rsp.write_text("\n".join('"' + p.as_posix() + '"' for p in vendor), encoding="utf-8")
    lib = build / "liblvgl.a"
    # 'ar rcs' retains old members when flags or source names change. Never
    # link an object left over from a previous build in this directory.
    with tempfile.TemporaryDirectory(dir=build) as temp:
        new_lib = Path(temp) / "liblvgl.a"
        subprocess.run([zig, "ar", "rcs", new_lib, "@" + str(rsp)], env=env, check=True)
        new_lib.replace(lib)
    wasm = build / ("race-cached.wasm" if args.cache_test else "race.wasm")
    subprocess.run([zig, "cc", "-target", target, "-mexec-model=reactor", "-O2", "-s",
                    *app, lib, "-Wl,--export-memory", "-Wl,-z,stack-size=262144", "-o", wasm],
                   env=env, check=True)
    binary = wasm.read_bytes()
    for root in (project, lvgl, build):
        for absolute in (str(root), root.as_posix()):
            if absolute.encode("utf-8") in binary:
                raise ValueError("Local source path found in WebAssembly. Check compiler prefix maps.")
    if args.cache_test:
        print(f"Test with node desktop/check_display.mjs --cache \"{wasm}\"")
        return
    html = (project / "desktop" / "browser.html").read_text(encoding="utf-8")
    import json
    theme_list = json.loads((project / "assets" / "themes.json").read_text(encoding="utf-8"))
    theme_ui = [{k: entry[k] for k in ("id", "name", "team", "colors")} for entry in theme_list]
    html = html.replace("{{THEMES}}", json.dumps(theme_ui, ensure_ascii=False, separators=(",", ":")))
    html = html.replace("{{RACE_WASM}}", base64.b64encode(binary).decode("ascii"))
    recording = (project / "desktop" / "spa-recording.race").read_bytes()
    html = html.replace("{{RACE_REPLAY}}", base64.b64encode(recording).decode("ascii"))
    pit_recording = (project / "desktop" / "spa-pit.race").read_bytes()
    html = html.replace("{{PIT_REPLAY}}", base64.b64encode(pit_recording).decode("ascii"))
    notices = [(project / "LICENSES/MIT.txt").read_text(encoding="utf-8"),
               (project / "assets" / "Montserrat-LICENSE.txt").read_text(encoding="utf-8"),
               (project / "desktop" / "LVGL-LICENSE.txt").read_text(encoding="utf-8")]
    html = html.replace("</html>", "<!--\n" + "\n\n".join(notices) + "\n-->\n</html>")
    (project / "RaceDisplay.html").write_text(html, encoding="utf-8")


if __name__ == "__main__":
    main()
