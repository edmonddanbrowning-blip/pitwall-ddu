"""Replay build/tests/simhub/all-layouts.txt over native USB on an idle Pitwall board."""
import argparse
from datetime import datetime, timezone
import gzip
import hashlib
import json
from pathlib import Path
import time

from check_themes import FIRMWARE, ROOT, WAIT, comports, exchange, page, read_board, require, serial


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True)
    parser.add_argument("--packets", required=True, type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    payload = args.packets.read_bytes()
    frames = payload.decode("ascii").splitlines()
    lib = (ROOT / "shared/tracks/pitwall-iracing.json.gz").read_bytes()
    ids = {str(entry["id"]) for entry in json.loads(gzip.decompress(lib))}
    require(len(frames) == len(ids)*5 and ids, "Generate all-layouts.txt using apps/simhub/tests/test.ps1")
    batches = []
    for start in range(0, len(frames), 5):
        chunks = frames[start:start+5]
        ident = chunks[0].split("|")[1]
        require(ident in ids, ident)
        ids.remove(ident)
        for n in range(4):
            require(chunks[n].startswith(f"MAP1|{ident}|256|{64*n}|"), chunks[n][:60])
        require(chunks[4].startswith(f"RACE5|{ident}:") or chunks[4].startswith(f"RACE5|{ident}|"), ident)
        chunks[4] = "REPLAY"+chunks[4][4:]
        batches.append((ident, chunks))
    usb = next((p for p in comports() if p.device.upper()==args.port.upper()), None)
    require(usb and (usb.vid, usb.pid)==(0x303a,0x1001), "Expected ESP32-S3 USB serial port")
    link = serial.Serial(port=None, baudrate=115200, timeout=0.2, write_timeout=1)
    link.rts = link.dtr = False
    link.port = usb.device
    report = dict(utc=datetime.now(timezone.utc).isoformat(), firmware=FIRMWARE,
                  library_sha256=hashlib.sha256(lib).hexdigest(),
                  fixture_sha256=hashlib.sha256(payload).hexdigest(), layouts=len(batches))
    with link:
        link.reset_input_buffer()
        first = read_board(link)
        require(first["RACEINFO"][2]!="LIVE" or first["RACEINFO"][3]=="0", "A session is running")
        page(link, 2)
        times, generations = [], set()
        try:
            for ident, chunks in batches:
                before = time.perf_counter()
                data = exchange(link, ["RACEMAP", "RACEINFO", "RACEHUD", "RACETHEME"], chunks)
                ms = (time.perf_counter()-before)*1000
                require(data["RACEMAP"][:2] == [ident, "256"], (ident, data))
                require(data["RACEMAP"][2] not in generations, data)
                require(data["RACEINFO"][:4] == [FIRMWARE,"2","REPLAY","1"], data)
                require(data["RACEHUD"][4:7] == ["4","180","6432"], data)
                require(data["RACETHEME"] == first["RACETHEME"], data)
                times.append(ms)
                generations.add(data["RACEMAP"][2])
                if len(times)==1 or len(times)%50==0:
                    print(len(times), "verified. Last", data["RACEMAP"], round(ms,1), "ms", flush=True)
        finally:
            clear = exchange(link, ["RACEMAP"], ["MAP1|0|0|0|", WAIT])["RACEMAP"]
            page(link, int(first["RACEINFO"][1]))
            require(clear[:2]==["0","0"], clear)
        times.sort()
        report.update(confirmed=len(generations), points_per_map=256, cleared=True,
                      theme=first["RACETHEME"][0], hud=data["RACEHUD"][4:7],
                      median_ms=round(times[len(times)//2],2), max_ms=round(times[-1],2))
    print(report)
    if args.out:
        args.out.write_text(json.dumps(report,indent=2)+"\n",encoding="utf8")


if __name__=="__main__":
    main()
