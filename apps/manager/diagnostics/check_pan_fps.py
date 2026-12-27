"""Benchmark all panel transitions around the display using its actual render events.

Run from the workspace: python -B apps/manager/diagnostics/check_pan_fps.py
    --port COM5 --firmware VERSION --rounds 3 --out drag-25fps.json
This script requests synthetic pointer moves on the real board; it never resets or flashes it.
"""
import argparse
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def query(port, command, prefix, timeout=4):
    payload = command + b"\n"
    sent = 0
    while sent < len(payload):
        count = port.write(payload[sent:])
        if not count:
            raise TimeoutError(f"Stopped writing {command!r}")
        sent += count
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        line = port.readline()
        if prefix in line:
            return line[line.rindex(prefix):].strip().decode("ascii").split("|")
    raise TimeoutError(f"No {prefix!r} response to {command!r}")


def measurements(reply, page, round_no, target, count=4):
    # v1.4.0-swipe has 11 fields. Newer firmware appends the five phase fields.
    if len(reply) not in (11, 16) or reply[:2] != ["RACEPAN", "DONE"]:
        raise ValueError(f"Incomplete drag or unexpected reply: {reply}")
    frames, moving, gap, elapsed, commits, restored, first, ongoing, cached = map(int, reply[2:11])
    if moving < 2000 or frames < 2 or commits != 2 or restored != 1 or not 0 <= cached <= frames:
        raise ValueError(f"Invalid completed motion: {reply}")
    row = dict(round=round_no, page=page, adjacent=(page+1) % count, rendered_offset_changes=frames,
               movement_ms=moving, redraw_hz=frames*1000.0/moving, max_movement_gap_ms=gap,
               elapsed_ms=elapsed, successful_flips=commits, restored=True, first_move_max_ms=first,
               moving_gap_max_ms=ongoing, cached_frames=cached, passed=frames*1000 >= target*moving)
    if len(reply) == 16:
        totals = dict(zip(("prep","draw","flush_driver","lv_buffer_wait"), map(int, reply[11:15])))
        row["stages_us"] = totals
        row["stages_ms_per_offset_frame"] = {k: v/(1000*frames) for k,v in totals.items()}
        row["input_dispatch_peak_us"] = int(reply[15])
    return row


def run(port, rounds, target, expected, result):
    port.write(b"\n")
    deadline = time.monotonic()+12
    while True:
        boot = query(port, b"RACEBOOT?", b"RACEBOOT|")
        if len(boot) == 5 and boot[-1] == "DONE":
            break
        if time.monotonic() >= deadline:
            raise TimeoutError(f"Boot did not finish: {boot}")
        time.sleep(.15)
    if expected and boot[1] != expected:
        raise ValueError(f"Firmware {boot[1]!r} does not match {expected!r}")
    info = query(port, b"RACEINFO?", b"RACEINFO|")
    initial_page = int(info[2])
    count = 3 if boot[1] in ("1.7.0-drive", "1.8.0-drive20", "1.9.0-drive20", "2.1.0-pitwall") else 4
    if not 0 <= initial_page < count or info[1] != boot[1]:
        raise ValueError(f"Invalid starting page/firmware: {info}")
    result.update(firmware=boot[1], data_source=info[3], initial_page=initial_page,
                  boot_rendered_frames=int(boot[2]), boot_duration_ms=int(boot[3]))
    for n in range(rounds):
        for i in range(count):
            page = (initial_page+i) % count
            reply = query(port, b"RACEPAN!", b"RACEPAN|")
            if reply[1] != "RUNNING":
                raise RuntimeError(f"Gesture did not start on page {page}: {reply}")
            deadline = time.monotonic()+10
            while reply[1] == "RUNNING" and time.monotonic() < deadline:
                time.sleep(.25)
                reply = query(port, b"RACEPAN?", b"RACEPAN|")
            row = measurements(reply, page, n+1, target, count)
            result["passes"].append(row)
            print(f"Round {n+1}, {page}<->{row['adjacent']}: {row['redraw_hz']:.2f} fps, "
                  f"first {row['first_move_max_ms']} ms, moving max {row['moving_gap_max_ms']} ms, "
                  f"stage ms/frame {row.get('stages_ms_per_offset_frame', {})}", flush=True)
            if int(query(port,b"RACEINFO?",b"RACEINFO|")[2]) != page:
                raise RuntimeError("Pages did not return to the starting page")
            after = query(port,b"NAV1|NEXT\nRACEINFO?",b"RACEINFO|")
            if int(after[2]) != (page+1)%count:
                raise RuntimeError(f"Unexpected page after navigation: {after}")
    rows=result["passes"]
    result.update(minimum_hz=min(r["redraw_hz"] for r in rows),
                  weighted_hz=sum(r["rendered_offset_changes"] for r in rows)*1000/sum(r["movement_ms"] for r in rows),
                  each_pair_minimum_hz={str(k):min(r["redraw_hz"] for r in rows if r["page"]==k) for k in range(count)},
                  threshold_passed=all(r["passed"] for r in rows))


def self_test():
    old = "RACEPAN|DONE|50|2000|45|2400|2|1|60|44|50".split("|")
    row = measurements(old,3,1,25)
    assert row["passed"] and row["redraw_hz"]==25 and row["adjacent"]==0
    assert measurements(old,2,1,25,3)["adjacent"] == 0
    ext = old + ["15000","450000","350000","1500","23500"]
    row = measurements(ext,0,1,25)
    assert row["stages_ms_per_offset_frame"]["draw"]==9 and row["input_dispatch_peak_us"]==23500
    ext[3]="2001"
    assert not measurements(ext,0,1,25)["passed"]  # 24.9875... rounds to 25 on a single-decimal display.
    print("PASS new/old protocol, diagnostic units, strict threshold before rounding")


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test",action="store_true")
    parser.add_argument("--port", default="COM5")
    parser.add_argument("--firmware", help="Require this version before injecting the first gesture")
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--target", type=float, default=25)
    parser.add_argument("--out",type=Path,default=Path("drag-25fps.json"))
    args=parser.parse_args()
    if args.self_test:
        self_test()
        return 0
    if args.rounds < 1 or args.rounds > 20 or args.target < 0 or not math.isfinite(args.target):
        parser.error("rounds must be 1..20 and target a finite number >=0")
    import serial
    from serial.tools import list_ports
    result=dict(started=utc_now(),result="failed",port=args.port,rounds=args.rounds,target_hz=args.target,
                screen=[800,480],test="two opposite 1000 ms pointer moves per page pair, distinct rendered displacements",
                passes=[])
    try:
        port=next((p for p in list_ports.comports() if p.device.lower()==args.port.lower()), None)
        if not port or (port.vid,port.pid)!=(0x303a,0x1001):
            raise ValueError("Selected port is not the native Espressif USB port")
        result["usb_serial"]=port.serial_number
        link=serial.Serial(port=None,baudrate=115200,timeout=.15,write_timeout=.5)
        link.dtr=link.rts=False
        link.port=port.device
        with link:
            run(link,args.rounds,args.target,args.firmware,result)
        result["result"]="passed" if result["threshold_passed"] else "under-target"
    except Exception as exc:
        result["error"]=str(exc)
    finally:
        result["finished"]=utc_now()
        args.out.parent.mkdir(parents=True,exist_ok=True)
        args.out.write_text(json.dumps(result,indent=2,allow_nan=False)+"\n",encoding="utf8")
    print(result["result"],args.out,result.get("error",""),flush=True)
    return 0 if result["result"]=="passed" else 1


if __name__=="__main__":
    sys.exit(main())
