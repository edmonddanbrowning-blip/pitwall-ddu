"""Compare the native SimHub renderer with the actual in-browser LVGL build."""
import argparse
import ctypes
import hashlib
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[3]


def cases(folder):
    packets = (folder / "generated_packets.txt").read_text("ascii").splitlines()
    layouts = (folder / "all-layouts.txt").read_text("ascii").splitlines()
    themes = json.loads((ROOT / "shared/themes/themes.json").read_text(encoding="utf-8"))
    frames = [packet for packet in packets if packet.startswith(("RACE", "REPLAY"))]
    if not frames or not layouts or len(layouts) % 5:
        raise ValueError("Missing or incomplete SimHub test output")
    for theme in range(len(themes)):
        for page in range(3):
            yield [], frames[0], theme, page
    for start in range(0, len(layouts), 5):
        yield layouts[start:start+4], layouts[start+4], 0, 2
    for frame in frames:
        for page in range(3):
            yield [], frame, 0, page


def compare(folder):
    arch = "x64" if ctypes.sizeof(ctypes.c_void_p) == 8 else "x86"
    lib = ctypes.CDLL(str(ROOT / f"build/simhub/Pitwall.Dashboard.{arch}.dll"))
    lib.pitwall_render.restype = ctypes.c_void_p
    lib.pitwall_render.argtypes = [ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
    lib.pitwall_track.argtypes = [ctypes.c_char_p, ctypes.c_int]
    lib.pitwall_labels.argtypes = [ctypes.c_char_p, ctypes.c_int]
    labels = ctypes.create_string_buffer(4096)
    inputs = list(cases(folder))
    command = ["node", Path(__file__).with_name("dashboard_reference.mjs")]
    reference = json.loads(subprocess.run(command, cwd=ROOT, check=True, stdout=subprocess.PIPE,
                                          input=json.dumps(inputs).encode("ascii")).stdout)
    for i, (case, expected) in enumerate(zip(inputs, reference, strict=True)):
        chunks, frame, theme, page = case
        lib.pitwall_track(None, 0)
        for chunk in chunks:
            if lib.pitwall_track(chunk.encode("ascii"), len(chunk)) < 0:
                raise ValueError(f"Invalid MAP1 in frame {i}")
        pixels = lib.pitwall_render(frame.encode("ascii"), len(frame), theme, page, 1000 + i*67)
        if not pixels:
            raise ValueError(f"Rejected frame {i}")
        size = lib.pitwall_labels(labels, len(labels))
        text = labels.raw[:size].decode("utf-8")
        digest = hashlib.sha256(ctypes.string_at(pixels, 800*480*2)).hexdigest()
        if [digest, text] != expected:
            part = "labels" if text != expected[1] else "RGB565 pixels"
            raise ValueError(f"SimHub/Web {part} differ at frame {i}, theme {theme}, page {page}")
    print(f"PASS SimHub {arch} and browser: {len(inputs)} full frames with identical labels and pixels")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("packets", type=Path, nargs="?", default=ROOT / "build/tests/simhub")
    compare(parser.parse_args().packets)
