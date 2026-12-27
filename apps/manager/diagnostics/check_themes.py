"""Check live Pitwall theme changes on an idle board using a single replay frame.

Uses COM, never calls esptool or resets hardware. Disconnect other serial clients
and stop the simulator first. The original page and theme are restored by default.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import time

import serial
from serial.tools.list_ports import comports

ROOT = Path(__file__).resolve().parents[3]
IDS = [t["id"] for t in json.loads((ROOT / "shared/themes/themes.json").read_text(encoding="utf8"))]
FIRMWARE = "2.1.0-pitwall"
WAIT = "RACE1|523|0|-1"


def require(cond, detail):
    if not cond:
        raise RuntimeError(str(detail))


def exchange(port, queries, commands=(), timeout=2.0):
    data = {}
    request = "\n".join([*commands, *(key+"?" for key in queries)])+"\n"
    wire = request.encode("ascii")
    require(port.write(wire) == len(wire), "Incomplete USB write")
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        raw = port.readline().decode("ascii", errors="replace").strip()
        for key in queries:
            n = raw.rfind(key+"|")
            if n >= 0:
                data[key] = raw[n:].split("|")[1:]
        if len(data) == len(queries):
            return data
    raise TimeoutError("Missing USB reports: "+str(set(queries)-set(data)))


def read_board(port):
    info = exchange(port, ["RACEINFO", "RACEBOOT", "RACETHEME", "RACEHUD"])
    require(info["RACEINFO"][0] == FIRMWARE, info)
    require(info["RACETHEME"][0] in IDS, info)
    return info


def save(port, name):
    data = exchange(port, ["RACETHEME"], ["THEME1|"+name])["RACETHEME"]
    until = time.monotonic()+5
    while data == [name, "PENDING"] and time.monotonic() < until:
        time.sleep(0.2)
        data = exchange(port, ["RACETHEME"])["RACETHEME"]
    require(data == [name, "SAVED"], data)
    return data


def page(port, number):
    now = int(exchange(port, ["RACEINFO"])["RACEINFO"][1])
    if now != number:
        command = "NAV1|NEXT" if (now+1)%3 == number else "NAV1|PREV"
        ret = exchange(port, ["RACEINFO"], [command])["RACEINFO"]
        require(ret[1] == str(number), ret)


def replay(packets):
    # Take the whole roster and driving values from the C# mapper. Add the
    # recorded tyre values so a comparison of four missing tyres cannot pass.
    lines = packets.read_text(encoding="utf-8-sig").splitlines()
    groups = [s.split("|") for s in lines if s.startswith("RACE6|") and ":Test-GP|" in s and s.count("|")==26]
    require(len(groups) >= 10, "Run apps/simhub/tests/test.ps1 to generate 20-car test packets")
    cols = groups[9]
    with (ROOT / "shared/samples/spa-recording.race").open(encoding="ascii") as f:
        cols[4] = f.readline().split("|")[4]
    cols[0], cols[1] = "REPLAY6", "523"
    return "|".join(cols)


def exercise(port, packets, rows):
    packet = replay(packets)
    queries = ["RACEINFO", "RACETHEME", "RACEHUD", "RACETIRES", "RACEWHEEL", "RACEDRIVE"]
    baseline = None
    for index in range(3):
        page(port, index)
        for name in IDS:
            start = time.monotonic()
            data = exchange(port, queries, [packet, "THEME1|"+name])
            ms = round(1000*(time.monotonic()-start), 1)
            info, theme, hud, tyres, wheel, drive = (data[k] for k in queries)
            require(info[:4] == [FIRMWARE, str(index), "REPLAY", "20"], info)
            require(theme[0] == name and theme[1] in ("PENDING", "SAVED"), theme)
            require(hud[0] == str(index) and hud[1:] == ["07","LAPS LEFT","11","4","180","6432"], hud)
            require(len(tyres) == 5 and tyres[1] == "180.7,58.0,99.0", tyres)
            values = [hud[1:], tyres, wheel, drive]
            if baseline is None:
                baseline = values
            require(values == baseline, data)
            rows.append(dict(page=index, theme=name, storage=theme[1], roundtrip_ms=ms))
        print("PASS page", index, "x", len(IDS), "themes", hud[1:], flush=True)
    theme = exchange(port, ["RACETHEME"], ["THEME1|unknown", "THEME1|honda|extra"])["RACETHEME"]
    require(theme[0] == IDS[-1], theme)
    burst = ["THEME1|"+k for k in reversed(IDS)]
    theme = exchange(port, ["RACETHEME"], burst)["RACETHEME"]
    require(theme[0] == IDS[0], theme)
    return dict(hud=baseline[0], tyres=baseline[1], wheel=baseline[2], drive=baseline[3],
                rejected_bad_ids=True, last_selection_wins=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--packets", type=Path, help="Exercise all pages with SimHub generated_packets.txt")
    parser.add_argument("--expect", choices=IDS, help="Expected saved theme on entry")
    parser.add_argument("--save", choices=IDS, help="Explicit final selection, e.g. before restarting to check persistence")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    usb = next((p for p in comports() if p.device.upper()==args.port.upper()), None)
    require(usb and (usb.vid, usb.pid) == (0x303a,0x1001), "Expected native ESP32-S3 USB serial port")
    link = serial.Serial(port=None, baudrate=115200, timeout=0.2, write_timeout=1)
    link.dtr = link.rts = False
    link.port = usb.device
    report = dict(utc=datetime.now(timezone.utc).isoformat(), port=args.port, tests=[])
    with link:
        link.reset_input_buffer()
        first = report["initial"] = read_board(link)
        print("Before", first, flush=True)
        if args.expect:
            require(first["RACETHEME"] == [args.expect, "SAVED"], first)
        old = first["RACETHEME"][0]
        if args.packets:
            require(first["RACEINFO"][2] != "LIVE" or first["RACEINFO"][3] == "0", "A session is running")
            try:
                report["checks"] = exercise(link, args.packets, report["tests"])
            finally:
                exchange(link, ["RACEINFO"], [WAIT])
                page(link, int(first["RACEINFO"][1]))
                save(link, args.save if report.get("checks") and args.save else old)
        elif args.save:
            save(link, args.save)
        report["final"] = read_board(link)
        print("After", report["final"], flush=True)
    if args.out:
        args.out.write_text(json.dumps(report, indent=2)+"\n", encoding="utf8")


if __name__ == "__main__":
    main()
