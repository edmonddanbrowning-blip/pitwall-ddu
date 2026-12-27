"""Exercise the flashed race display over native USB. No flash or reset commands.

From the unzipped project directory:
  python -B apps/manager/diagnostics/board_live_qa.py --port COM5
  python -B apps/manager/diagnostics/board_live_qa.py --self-test
"""
import argparse
import json
import math
import statistics
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
WORK = ROOT / "build/tests/manager"
DEFAULT_REPLAY = ROOT / "shared/samples/spa-pit.race"
DEFAULT_RESULT = WORK / "hw-results.json"
VERSION = "2.1.0-pitwall"
PANEL_COUNT = 3
LAP_PANEL = 0
CMD = b"RACEINFO?\n"
TIRE_CMD = b"RACETIRES?\n"
WHEEL_CMD = b"RACEWHEEL?\n"
DRIVE_CMD = b"RACEDRIVE?\n"
WHEEL_KEYS = ("speed_kmh","gear","rpm","shift_rpm","blink_rpm","current_lap_s","last_lap_s",
              "best_lap_s","tc_level","abs_level","battery_pct","voltage_v")
DRIVE_KEYS = ("throttle_pct","brake_pct","bias_pct","abs_active","delta_s","pit_limit_kph",
              "limiter","flags","first_rpm","lap","time_left_s")
TIRE_KEYS = [wheel+"_"+sensor for wheel in ("LF", "RF", "LR", "RR")
             for sensor in ("pressure_kpa", "carcass_c", "tread_pct")]


@dataclass(frozen=True)
class Reply:
    version: str
    page: int
    source: str
    cars: int
    pit: int
    session: float
    oil: float
    water: float
    fuel: float


def parse_reply(line):
    # The same USB transport carries unsolicited ESP-IDF startup and task logs.
    token = b"RACEINFO|"
    start = line.rfind(token)
    if start < 0:
        return None
    try:
        fields = line[start:].strip().decode("ascii").split("|")
        if len(fields) != 10 or fields[3] not in {"DEMO", "LIVE", "REPLAY"}:
            return None
        reply = Reply(fields[1], int(fields[2]), fields[3], int(fields[4]),
                      int(fields[5]), *(float(s) for s in fields[6:]))
        if reply.page not in range(PANEL_COUNT) or not 0 <= reply.cars <= 20 or reply.pit not in range(-1, 4):
            return None
        return reply
    except (ValueError, UnicodeDecodeError):
        return None


def parse_tires(line):
    start = line.rfind(b"RACETIRES|")
    if start < 0:
        return None
    try:
        fields = line[start:].strip().split(b"|")
        if len(fields) != 6:
            return None
        wheels = [group.split(b",") for group in fields[2:]]
        if any(len(row) != 3 for row in wheels):
            return None
        return float(fields[1]), tuple(float(v) for row in wheels for v in row)
    except ValueError:
        return None


def parse_block(line, token, keys):
    _, sep, body = line.rpartition(token)
    if not sep:
        return None
    stamp, sep, cells = body.partition(b"|")
    if not sep:
        return None
    try:
        at = float(stamp)
        values = tuple(float(v) for v in cells.split(b","))
    except ValueError:
        return None
    if math.isfinite(at) and len(values) == len(keys) and not any(math.isinf(v) for v in values):
        return at, values
    return None


def json_reply(reply):
    return {k: (None if isinstance(v, float) and not math.isfinite(v) else v)
            for k, v in asdict(reply).items()}


@dataclass(frozen=True)
class Sample:
    at: float
    packet: bytes
    source: str
    session: float
    cars: int
    pit: int
    oil: float
    water: float
    fuel: float
    tires: tuple
    wheel: tuple = ()
    drive: tuple = ()

    @classmethod
    def decode(cls, at, packet):
        proto, _, session, player, sensors, *cars = packet.decode("ascii").split("|")
        if proto not in ("REPLAY3", "RACE3", "REPLAY4", "RACE4", "REPLAY5", "RACE5", "REPLAY6", "RACE6"):
            raise ValueError(f"Expected v3 to v6; got {proto!r}")
        def block(keys):
            values = cars.pop(0).split(",") if cars else []
            if len(values) != len(keys):
                raise ValueError(f"Incomplete block starting with {keys[0]}")
            return tuple(math.nan if v=="?" else float(v) for v in values)
        wheel = block(WHEEL_KEYS) if proto.endswith(("4", "5", "6")) else ()
        # RACEDRIVE? keeps its eleven-field diagnostic response for older hosts.
        if proto.endswith("6"):
            drive = block(DRIVE_KEYS + ("laps_left",))[:-1]
        else:
            drive = block(DRIVE_KEYS) if proto.endswith("5") else ()
        if wheel:
            # A missing scalar lap time may be recovered from this player's standings row.
            for car in cars:
                columns = car.split(",")
                if columns[0] != player:
                    continue
                fields = list(wheel)
                for i, raw in enumerate(columns[8:10], start=6):
                    if not fields[i] > 0 and 0 < float(raw) < 86400:
                        fields[i] = float(raw)
                wheel = tuple(fields)
                break
        parts = sensors.split(",")
        if len(parts) != 16:
            raise ValueError("Expected 16 pit-channel values")
        fuel, water, oil = [float(s) if s != "?" else math.nan for s in parts[:3]]
        pit = -1 if parts[3] == "?" else int(parts[3])
        tires = tuple(float(v) if v != "?" else math.nan for v in parts[4:])
        return cls(at, packet, "REPLAY" if proto.startswith("REPLAY") else "LIVE",
                   float(session), len(cars), pit, oil, water, fuel, tires, wheel, drive)


class Board:
    def __init__(self, link):
        self.link = link
        self.pending = bytearray()
        self.requeries = 0

    def send(self, payload):
        pos = 0
        while pos < len(payload):
            sent = self.link.write(payload[pos:])
            if not sent:
                raise IOError("USB serial write made no progress")
            pos += sent

    def get(self, matches=lambda reply: True, timeout=2.0, command=b"", with_tires=False, full=False):
        # Send each navigation event once. Only the read-only status request is retried.
        query = CMD + (TIRE_CMD if with_tires or full else b"") + (WHEEL_CMD + DRIVE_CMD if full else b"")
        self.send(command + query)
        end = time.monotonic()+timeout
        again = time.monotonic()+.35
        last = None
        info = {}
        tire_frames = {}
        wheel_frames = {}
        drive_frames = {}
        while time.monotonic() < end:
            chunk = self.link.read(min(self.link.in_waiting or 1, 4096))
            self.pending.extend(chunk)
            while b"\n" in self.pending:
                line, _, tail = self.pending.partition(b"\n")
                self.pending[:] = tail
                reply = parse_reply(line)
                if reply is not None:
                    if reply.version != VERSION:
                        raise RuntimeError(f"Unexpected board firmware {reply.version!r}, expected {VERSION}")
                    last = reply
                    if matches(reply):
                        if not (with_tires or full):
                            return reply
                        session = reply.session
                        info[session] = reply
                    else:
                        continue
                elif with_tires or full:
                    parsed = parse_tires(line)
                    target = tire_frames
                    if not parsed and full:
                        parsed = parse_block(line, b"RACEWHEEL|", WHEEL_KEYS)
                        target = wheel_frames
                    if not parsed and full:
                        parsed = parse_block(line, b"RACEDRIVE|", DRIVE_KEYS)
                        target = drive_frames
                    if not parsed:
                        continue
                    session, values = parsed
                    target[session] = values
                else:
                    continue
                if session in info and session in tire_frames:
                    if not full:
                        return info[session], tire_frames[session]
                    if session in wheel_frames and session in drive_frames:
                        return info[session], tire_frames[session], wheel_frames[session], drive_frames[session]
            if len(self.pending) > 8192:
                del self.pending[:-256]
            if time.monotonic() >= again:
                self.send(query)
                self.requeries += 1
                again = time.monotonic()+.35
        raise TimeoutError(f"No matching RACEINFO in {timeout}s. Last parsed reply: {last}")

    def wait_for_sample(self, sample, page):
        ans, tires, wheel, drive = self.get(
            lambda r: r.source == sample.source and r.page == page and abs(r.session-sample.session) <= .000501,
            command=sample.packet+b"\n", full=True)
        for keys, reference, values in ((WHEEL_KEYS, sample.wheel, wheel), (DRIVE_KEYS, sample.drive, drive)):
            if not reference:
                continue
            for key, expected, actual in zip(keys, reference, values, strict=True):
                if math.isnan(expected) and math.isnan(actual):
                    continue
                if not math.isclose(expected, actual, rel_tol=0, abs_tol=.00051):
                    raise ValueError(f"{key} at {sample.session}: {actual} vs {expected}")
        return ans, compare(sample, ans, tires), tires, wheel, drive


def compare(sample, reply, tires=None):
    if (reply.source, reply.cars, reply.pit) != (sample.source, sample.cars, sample.pit):
        raise ValueError(f"Source/roster/pit mismatch at {sample.session}: {reply}")
    errors = {}
    measurements = [(key, getattr(sample, key), getattr(reply, key), tol) for key, tol in
                    (("session",.000501), ("oil",.050001), ("water",.050001), ("fuel",.005001))]
    if tires is not None:
        if len(tires) != 12:
            raise ValueError("Expected 12 board tire values")
        measurements.extend((k,v,actual,.050001) for k,v,actual in zip(TIRE_KEYS,sample.tires,tires))
    for key, expected, actual, tol in measurements:
        if math.isnan(expected) and math.isnan(actual):
            continue
        diff = abs(actual-expected)
        if not math.isfinite(diff) or diff > tol:
            raise ValueError(f"{key} at {sample.session}: expected {expected}, received {actual}")
        errors[key] = diff
    return errors


def read_samples(path):
    frames = []
    for line in Path(path).read_bytes().splitlines():
        at, sep, packet = line.partition(b"\t")
        if not sep:
            raise ValueError("Missing timestamp separator")
        item = Sample.decode(float(at), packet)
        if frames and (item.at <= frames[-1].at or item.session <= frames[-1].session):
            raise ValueError("Replay requires increasing timestamps")
        frames.append(item)
    if not frames or not all(frame.source == "REPLAY" for frame in frames):
        raise ValueError("This test requires a nonempty REPLAY recording")
    return frames


def exercise(board, samples, result):
    initial, demo_tires = board.get(timeout=6, with_tires=True)
    result["initial"] = json_reply(initial)
    if initial.source != "DEMO" or initial.cars != 20:
        raise ValueError(f"Boot DEMO with twenty cars expected before any host telemetry; got {initial}")
    if not all(math.isfinite(v) for v in demo_tires):
        raise ValueError(f"Incomplete DEMO tire data: {demo_tires}")
    result["demo_tires"] = dict(zip(TIRE_KEYS, demo_tires))
    page = initial.page
    route = [page]
    steps = [1]*PANEL_COUNT + [-1]*PANEL_COUNT + [1] * ((LAP_PANEL-page) % PANEL_COUNT)
    for step in steps:
        page = (page + step) % PANEL_COUNT
        ack = board.get(lambda r: r.page == page and r.cars == 20 and r.source == "DEMO",
                        command=b"NAV1|NEXT\n" if step == 1 else b"NAV1|PREV\n")
        route.append(ack.page)
    if ack.session <= initial.session or set(route) != set(range(PANEL_COUNT)):
        raise ValueError("DEMO clock did not advance or a page was skipped")
    result["demo_clock_span"] = [initial.session, ack.session]
    result["page_sequence"] = route
    print("Pages", route, flush=True)

    rtts = []
    max_errors = {}
    phases = []
    start = time.monotonic()
    for idx, sample in enumerate(samples):
        time.sleep(max(0, start + sample.at - time.monotonic()))
        t0 = time.monotonic()
        ack, diffs, tires, _, _ = board.wait_for_sample(sample, LAP_PANEL)
        if sample.wheel:
            result["wheel_frames_verified"] = result.get("wheel_frames_verified", 0)+1
        if sample.drive:
            result["drive_frames_verified"] = result.get("drive_frames_verified", 0)+1
        rtts.append((time.monotonic()-t0)*1000)
        for key, err in diffs.items():
            max_errors[key] = max(err, max_errors.get(key, 0))
        if not phases or ack.pit != phases[-1]["state"]:
            phases.append({"frame":idx, "at":sample.at, "state":ack.pit, "board":json_reply(ack),
                           "tires":dict(zip(TIRE_KEYS,tires))})
            print("Pit state", ack.pit, "at", sample.at, flush=True)
        result["frames_verified"] = idx+1
    result.update(phases=phases, max_errors=max_errors,
                  replay_wall_seconds=round(time.monotonic()-start, 3),
                  reply_ms={"median": round(statistics.median(rtts), 2), "max": round(max(rtts), 2)})
    if [t["state"] for t in phases] != [s.pit for i, s in enumerate(samples)
                                       if not i or s.pit != samples[i-1].pit]:
        raise ValueError(f"Unexpected reported phase sequence {phases}")
    # Queries themselves must not refresh the data timeout.
    time.sleep(1.3)
    pre = board.get(lambda r: r.page == LAP_PANEL and r.source == "REPLAY", timeout=.50)
    compare(samples[-1], pre)
    stale, stale_tires, stale_wheel, stale_drive = board.get(
        lambda r: r.source=="LIVE" and r.cars==0 and r.pit==-1 and r.page==LAP_PANEL and
        all(math.isnan(v) for v in (r.fuel,r.oil,r.water)), timeout=2.1, full=True)
    if not all(math.isnan(v) for v in stale_tires):
        raise ValueError("Old tire values still present after the telemetry timeout")
    result["timed_out_after_last_ack_s"] = round(time.monotonic()-(t0+rtts[-1]/1000),3)
    result["stale"] = json_reply(stale)
    if not all(math.isnan(v) for v in stale_wheel + stale_drive):
        raise ValueError("Stale wheel or drive values after timeout")
    recovered, *_ = board.wait_for_sample(samples[0], LAP_PANEL)
    result["recovered"] = json_reply(recovered)
    result["status_requeries"] = board.requeries
    result["result"] = "passed"


def parser_test():
    assert parse_reply(b"ESP boot") is None
    assert parse_reply(f"RACEINFO|{VERSION}|3|LIVE|0|-1|0|nan|nan|nan".encode()) is None
    stale = parse_reply(f"log\x1b[0mRACEINFO|{VERSION}|0|LIVE|0|-1|0.000|nan|nan|nan\r".encode())
    assert json_reply(stale)["fuel"] is None
    assert parse_tires(b"foo RACETIRES|1.2|1,2,3|4,5,6|7,8,9|10,11,12\r") == (1.2,tuple(range(1,13)))
    assert parse_tires(b"RACETIRES|1.2|1,2|4,5|7|10,11,12") is None
    samples = read_samples(DEFAULT_REPLAY)
    driving = read_samples(ROOT / "shared/samples/spa-recording.race")
    assert {s.pit for s in samples} == {0, 1, 3}
    assert all(len(x.drive)==11 and len(x.wheel)==12 for x in samples+driving)
    s = samples[0]
    ack_line = f"RACEINFO|{VERSION}|0|REPLAY|{s.cars}|{s.pit}|{s.session:.3f}|{s.oil:.1f}|{s.water:.1f}|{s.fuel:.2f}".encode()
    ack = parse_reply(ack_line)
    assert all(v < 1e-6 for v in compare(s, ack, s.tires).values())
    fields = s.packet.split(b"|")
    legacy = b"|".join([b"REPLAY4", *fields[1:6], *fields[7:]])
    assert not Sample.decode(0, legacy).drive
    assert Sample.decode(0, legacy).cars == s.cars
    assert parse_block(b"RACEDRIVE|1|0,2,bad",b"RACEDRIVE|",DRIVE_KEYS) is None
    class ChunkedFixture:
        in_waiting = 1
        def __init__(self):
            self.chunks = iter([b"ROM startup\nRACEI", f"NFO|{VERSION}|1|DEMO|8|0|1.2|92|85|50\n".encode(),
                                b"RACETIRES|1326.783|1,2,3|4,5,6|7,8,9|10,11,12\n",
                                f"RACEINFO|{VERSION}|2|REPLAY|1|3|1326.783|91.3|83.8|16.94\r\n".encode()])
            self.tx = b""
        def write(self, buf):
            self.tx += buf[:3]
            return min(3,len(buf))
        def read(self, _):
            return next(self.chunks)
    fixture = ChunkedFixture()
    info, tires = Board(fixture).get(lambda r:r.page==2, command=b"NAV1|NEXT\n", with_tires=True)
    assert info.pit==3 and tires==tuple(range(1,13))
    assert fixture.tx == b"NAV1|NEXT\nRACEINFO?\nRACETIRES?\n"
    # A reply from the previous frame must not satisfy the pending drive query.
    fixture = ChunkedFixture()
    values = fields[4].split(b",")[4:]
    tire_line = b"|".join(b",".join(values[i:i+3]) for i in range(0,12,3))
    chunks = [b"RACEDRIVE|20.0|0,0,0,0,0,0,0,0,0,0,0\n" + ack_line+b"\nRACEWH",
                           b"EEL|"+fields[2]+b"|"+fields[5]+b"\nRACETIRES|"+fields[2]+b"|"+tire_line+b"\n",
                           b"debug: RACEDRIVE|"+fields[2]+b"|"+fields[6]+b"\r\n"]
    fixture.chunks = iter(chunk.replace(b"?", b"nan") for chunk in chunks)
    info, _, _, _, drive = Board(fixture).wait_for_sample(s,LAP_PANEL)
    assert info == ack and drive == s.drive
    assert fixture.tx == s.packet+b"\n"+CMD+TIRE_CMD+WHEEL_CMD+DRIVE_CMD
    print(f"PASS chunked v5 readback, stale frame rejection, short writes, {len(samples)} pit and {len(driving)} driving frames")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", default="COM5")
    parser.add_argument("--replay", type=Path, default=DEFAULT_REPLAY)
    parser.add_argument("--out", type=Path, default=DEFAULT_RESULT)
    parser.add_argument("--self-test", action="store_true")
    args = parser.parse_args()
    if args.self_test:
        parser_test()
        return
    import serial
    from serial.tools import list_ports
    result = {"result":"failed", "port":args.port,
              "started":datetime.now(timezone.utc).isoformat(), "frames_verified":0}
    try:
        samples = read_samples(args.replay)
        dev = next((p for p in list_ports.comports() if p.device.casefold()==args.port.casefold()),None)
        if dev is None or (dev.vid,dev.pid)!=(0x303a,0x1001):
            raise RuntimeError(f"{args.port} is not the native Espressif 303a:1001 serial port")
        result["usb_serial"] = dev.serial_number
        link = serial.Serial(port=None, baudrate=115200, timeout=.04, write_timeout=.5)
        link.dtr = link.rts = False
        link.port = dev.device
        with link:
            board = Board(link)
            board.send(b"\n")
            exercise(board, samples, result)
    except Exception as error:
        result["error"] = str(error)
        raise
    finally:
        result["finished"] = datetime.now(timezone.utc).isoformat()
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2, allow_nan=False)+"\n", encoding="utf-8")
        print(result["result"], args.out, flush=True)


if __name__ == "__main__":
    main()
