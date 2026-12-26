"""Send race standings and vehicle telemetry to the local display or a Waveshare USB port."""
import argparse
from collections import Counter
from collections.abc import Mapping
from contextlib import ExitStack
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import math
from pathlib import Path
import re
import struct
import tempfile
from threading import Event, Thread
import time
import unicodedata
from urllib.request import urlopen

import irsdk
from drive import drive_block, session_laps_left

WAIT = b"RACE1|523|0|-1"
PORT = 47684

WHEELS = ("LF", "RF", "LR", "RR")
_SOURCE_NAME = re.compile(r"iracing(?:\.com)?", re.IGNORECASE)
_EMPTY_NAME = re.compile(
    rb'(?m)^([ \t-]*(?:DriverSetupName|UserName|TeamName|AbbrevName|Initials)): ""[ \t]*(?=\r?$)')


class SessionSDK(irsdk.IRSDK):
    """Handle explicit empty names in newer SDK data and disk recordings."""
    def _get_session_info_binary(self, key):
        section = super()._get_session_info_binary(key)
        if section and key == "DriverInfo":
            # pyirsdk 1.3.5's name_replace passes None to re.sub for an empty
            # quoted value. YAML permits a space before the colon. This keeps
            # the exact empty string but bypasses the name re-quoting regex.
            return _EMPTY_NAME.sub(rb'\1 : ""', section)
        return section


def display_text(text, replacement="simulator"):
    """Keep source branding out of public labels and third-party diagnostics."""
    return _SOURCE_NAME.sub(replacement, str(text))


def browser_output(resources):
    shell = (Path(__file__).resolve().parents[1] / "RaceDisplay.html").read_bytes()
    latest = [(time.monotonic(), WAIT)]

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/":
                data, mime = shell, "text/html; charset=utf-8"
            elif self.path == "/frame":
                timestamp, data = latest[0]
                if time.monotonic() - timestamp > 2:
                    data = WAIT
                mime = "text/plain; charset=us-ascii"
            else:
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", mime)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            try:
                self.wfile.write(data)
            except (ConnectionResetError, BrokenPipeError):
                pass

        def log_message(self, format, *args):
            pass

    server = resources.enter_context(ThreadingHTTPServer(("127.0.0.1", PORT), Handler))
    Thread(target=server.serve_forever, daemon=True).start()
    resources.callback(server.shutdown)
    print(f"Open http://127.0.0.1:{PORT}/", flush=True)
    def publish(packet):
        latest[0] = (time.monotonic(), packet)
    return publish


def finite(value, upper, include_zero=True):
    if not isinstance(value, (int, float)) or not math.isfinite(value):
        return -1
    return value if (0 <= value <= upper and (include_zero or value > 0)) else -1


def label(text, limit, fallback):
    text = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    text = display_text(text, "")
    text = "".join(c if 32 <= ord(c) < 127 and c not in "|," else " " for c in text)
    return " ".join(text.split())[:limit] or fallback


def track_field(weekend):
    raw_id = str(weekend.get("TrackID", "")).strip()
    if not raw_id.isascii() or not raw_id.isdecimal() or len(raw_id) > 10:
        return None
    track_id = int(raw_id)
    if not 1 <= track_id <= 2147483647:
        return None
    layout = label(weekend.get("TrackConfigName"), 63, "")
    if track_id == 523 and layout.casefold() == "grand prix":
        return "523"
    name = ""
    for key in ("TrackDisplayName", "TrackDisplayShortName", "TrackName"):
        name = label(weekend.get(key), 63, "")
        if name:
            break
    name = name or f"Track {track_id}"
    if layout and not name.casefold().endswith(layout.casefold()):
        # Keep the layout distinguishable even when the circuit's long name fills the label.
        layout = layout[:max(30, 60 - len(name))].rstrip()
        name = f"{name[:60 - len(layout)].rstrip()} - {layout}"
    return f"{track_id}:{name}"


def measurement(value, low, high):
    if type(value) in (float, int) and low <= value <= high:
        return value
    return None


def pit_status(get, player):
    """Current operating readings plus the SDK's last reported inspection for each tire."""
    on_track = get("IsOnTrack")
    pit_road = get("OnPitRoad")
    if get("PitstopActive") == 1:
        state = 3
    elif get("PlayerCarInPitStall") == 1:
        state = 2
    elif pit_road == 1:
        state = 1
    elif pit_road == 0 and on_track == 1:
        state = 0
    else:
        state = None
    if player < 0 or (on_track == 0 and state is None):
        return ",".join(["?"] * 16)

    def read(name, low, high, places=1):
        value = measurement(get(name), low, high)
        return "?" if value is None else f"{value:.{places}f}"

    values = [read("FuelLevel", 0, 2000, 2), read("WaterTemp", -100, 350),
              read("OilTemp", -100, 350), "?" if state is None else str(state)]
    for wheel in WHEELS:
        # coldPressure and PitSv*P are garage/service settings. They cannot
        # replace a missing operating-pressure channel from live shared memory.
        values.append(read(wheel + "pressure", 0, 2000))
        values.append(read(wheel + "tempCM", -100, 350))
        tread = [measurement(get(wheel + "wear" + side), 0, 1) for side in "LMR"]
        values.append("?" if None in tread else f"{100 * min(tread):.1f}")
    return ",".join(values)


def battery_unit(source):
    """Declared unit of the drivetrain's storage percentage, if published."""
    header = source._var_headers_dict.get("EnergyERSBatteryPct")
    return header.unit if header is not None else None


def wheel_status(get, player, drivers, soc_unit=None):
    on_track = get("IsOnTrack")
    in_pit = any(get(k) == 1 for k in ("OnPitRoad", "PlayerCarInPitStall", "PitstopActive"))
    if player < 0 or (on_track == 0 and not in_pit):
        return ",".join(["?"] * 12)

    def render(value, low, high, places, *, integer=False, positive=False):
        value = measurement(value, low, high)
        if value is None or (integer and value != int(value)) or (positive and value <= 0):
            return "?"
        return f"{value:.{places}f}"

    speed = measurement(get("Speed"), 0, 1200 / 3.6)
    # Like other '%' channels in this SDK, EnergyERSBatteryPct is normalized.
    unit = soc_unit.strip().lower() if isinstance(soc_unit, str) else ""
    charge = None
    if unit in ("%", "fraction", "0..1"):
        ratio = measurement(get("EnergyERSBatteryPct"), 0, 1)
        if ratio is not None:
            charge = 100 * ratio
    elif unit in ("0..100", "0..100%", "percent points"):
        charge = measurement(get("EnergyERSBatteryPct"), 0, 100)
    return ",".join((
        render(speed * 3.6 if speed is not None else None, 0, 1200, 1),
        render(get("Gear"), -1, 15, 0, integer=True),
        render(get("RPM"), 0, 40000, 0),
        render(drivers.get("DriverCarSLShiftRPM"), 0, 40000, 0, positive=True),
        render(drivers.get("DriverCarSLBlinkRPM"), 0, 40000, 0, positive=True),
        render(get("LapCurrentLapTime"), 0, 86400, 3),
        render(get("LapLastLapTime"), 0, 86400, 3, positive=True),
        render(get("LapBestLapTime"), 0, 86400, 3, positive=True),
        render(get("dcTractionControl"), 0, 99, 0, integer=True),
        render(get("dcABS"), 0, 99, 0, integer=True),
        render(charge, 0, 100, 1),
        render(get("Voltage"), 0, 100, 2),
    ))


def _records(metadata, key):
    """The simulator can publish empty sections while rebuilding a session."""
    items = metadata.get(key) if isinstance(metadata, Mapping) else None
    if isinstance(items, (list, tuple)):
        for item in items:
            if isinstance(item, Mapping):
                yield item


def make_packet(get, weekend, drivers, sessions, soc_unit=None, *, version=5):
    """Encode the vehicle, wheel, driving and roster blocks from a single snapshot."""
    if type(version) is not int or version not in (4, 5, 6):
        raise ValueError("Expected telemetry version 4, 5 or 6")
    weekend = weekend if isinstance(weekend, Mapping) else {}
    drivers = drivers if isinstance(drivers, Mapping) else {}
    track = track_field(weekend)
    if track is None:
        return WAIT, "Waiting for track information"
    player = int(finite(get("PlayerCarIdx"), 63))
    elapsed = max(0, finite(get("SessionTime"), 1e8))
    session_num = get("SessionNum")
    racing = session_num is not None and any(
        s.get("SessionNum") == session_num and s.get("SessionType") == "Race"
        for s in _records(sessions, "Sessions"))
    columns = {name: get("CarIdx" + name) for name in
               ("LapDistPct", "Position", "LapCompleted", "LastLapTime", "BestLapTime", "F2Time")}
    own_keys = {"LapDistPct": "LapDistPct", "Position": "PlayerCarPosition",
                "LapCompleted": "LapCompleted", "LastLapTime": "LapLastLapTime",
                "BestLapTime": "LapBestLapTime"}

    def value(name, car, upper, zero=True):
        col = columns[name]
        v = col[car] if isinstance(col, (tuple, list)) and len(col) > car else None
        if finite(v, upper, zero) == -1 and car == player and name in own_keys:
            v = get(own_keys[name])
        return finite(v, upper, zero)

    rows = []
    seen = set()
    for d in _records(drivers, "Drivers"):
        car = d.get("CarIdx")
        if (type(car) is not int or not 0 <= car < 64 or car in seen
                or d.get("CarIsPaceCar") or d.get("IsSpectator")):
            continue
        seen.add(car)
        progress = value("LapDistPct", car, 1)
        pos = max(0, int(value("Position", car, 64)))
        if not pos and progress < 0:
            continue
        rows.append(dict(id=car, position=pos, completed=int(value("LapCompleted", car, 100000)),
                         progress=progress, number=label(d.get("CarNumber"), 7, str(car)),
                         driver=label(d.get("AbbrevName") or d.get("UserName"), 19, "Driver"),
                         last=value("LastLapTime", car, 86400, False),
                         best=value("BestLapTime", car, 86400, False),
                         gap=value("F2Time", car, 1e7, False) if racing else -1))
    # A partial SDK standings update can briefly repeat an official position.
    # Mark the ambiguous entries unclassified until the next coherent sample.
    occurrences = Counter(row["position"] for row in rows if row["position"])
    for row in rows:
        if occurrences[row["position"]] > 1:
            row["position"] = 0
    rows.sort(key=lambda row: (row["position"] or 100, row["id"]))
    # Retain the leader and a contiguous group around the player. Filling
    # seven slots with the fastest cars leaves a midfield driver isolated.
    selected = rows[:8]
    if len(rows) > 8:
        own_index = next((i for i, row in enumerate(rows) if row["id"] == player), None)
        if own_index is not None:
            start = min(max(1, own_index - 3), len(rows) - 7)
            selected = rows[:1] + rows[start:start + 7]
    leader = rows[0] if rows and rows[0]["position"] == 1 else None
    parts = [f"RACE{version}", track, f"{elapsed:.3f}", str(player), pit_status(get, player),
             wheel_status(get, player, drivers, soc_unit)]
    if version >= 5:
        drive = drive_block(get, weekend, drivers)
        if version == 6:
            drive += "," + session_laps_left(get)
        parts.append(drive)
    for row in selected:
        laps_down, gap = -1, -1
        if racing and leader and row["position"]:
            if row is leader:
                laps_down, gap = 0, 0
            else:
                gap = row["gap"]
                if min(leader["completed"], row["completed"], leader["progress"], row["progress"]) >= 0:
                    distance = leader["completed"] - row["completed"] + leader["progress"] - row["progress"]
                    laps_down = max(0, math.floor(distance))
        parts.append("{id},{position},{number},{driver},{completed},{progress:.6f},".format(**row)
                     + f"{laps_down},{gap:.3f},{row['last']:.3f},{row['best']:.3f}")
    track_name = "Spa GP" if track == "523" else track.split(":", 1)[1]
    return "|".join(parts).encode("ascii"), f"{track_name} - {len(selected)} displayed"


def downconvert_v5(packet: bytes) -> bytes:
    """Drop only the v6 race-limit channel. Preserve every other measurement."""
    if not packet.startswith((b"RACE6|", b"REPLAY6|")):
        return packet
    parts = packet.split(b"|", 7)
    if len(parts) < 7 or parts[6].count(b",") != 11:
        raise ValueError("Incomplete v6 driving block")
    parts[0] = parts[0][:-1] + b"5"
    parts[6] = parts[6].rsplit(b",", 1)[0]
    return b"|".join(parts)


def downconvert_v4(packet: bytes) -> bytes:
    """Remove the driving block, preserving the source and every roster row."""
    packet = downconvert_v5(packet)
    if not packet.startswith((b"RACE5|", b"REPLAY5|")):
        return packet
    parts = packet.split(b"|", 7)
    if len(parts) < 7 or parts[6].count(b",") != 10:
        raise ValueError("Incomplete v5 driving block")
    parts[0] = parts[0][:-1] + b"4"
    del parts[6]
    return b"|".join(parts)


def live_sdk():
    import ctypes
    import irsdk

    class LiveSDK(SessionSDK):
        _snapshot = None
        frozen_tick = None

        def _close_event(self):
            handle, self._data_valid_event = self._data_valid_event, None
            if handle:
                ctypes.windll.kernel32.CloseHandle(handle)

        def _wait_valid_data_event(self):
            ready = super()._wait_valid_data_event()
            # pyirsdk discards the handle on a startup timeout without closing it.
            if not ready and not self.is_initialized:
                self._close_event()
            return ready

        def shutdown(self):
            self.unfreeze_var_buffer_latest()
            self._close_event()
            super().shutdown()

        def _check_sim_status(self):
            # pyirsdk 1.3.5 uses an unbounded localhost status request in startup().
            try:
                with urlopen(irsdk.SIM_STATUS_URL, timeout=0.5) as response:
                    return b"running:1" in response.read(4096)
            except OSError:
                return False

        @property
        def _var_buffer_latest(self):
            # pyirsdk 1.3.5 reselects a live slot on each field lookup by default.
            if self._snapshot is not None:
                return self._snapshot
            slots = sorted(self._header.var_buf, key=lambda s: s.tick_count, reverse=True)
            return slots[min(1, len(slots)-1)]

        def freeze_var_buffer_latest(self):
            self.unfreeze_var_buffer_latest()
            self._wait_valid_data_event()
            for _ in range(3):
                # Prefer the completed slot just behind the writer. Verify its tick
                # across the byte copy, then retain both until the frame is sent.
                slot = self._var_buffer_latest
                tick = slot.tick_count
                slot.freeze()
                if slot.tick_count == tick:
                    self._snapshot, self.frozen_tick = slot, tick
                    return
                slot.unfreeze()

        def unfreeze_var_buffer_latest(self):
            if self._snapshot is not None:
                self._snapshot.unfreeze()
            self._snapshot, self.frozen_tick = None, None

    return LiveSDK()


def _validate_stream(version, hz):
    if version not in (4, 5, 6) or hz not in (10, 20):
        raise ValueError("Expected v4/v5/v6 and a sampling frequency of 10 or 20 Hz")


def player_frame(sdk, version):
    """Publish only active cockpit telemetry in the manager's live mode."""
    variables = sdk._var_headers_dict
    def get(key):
        return sdk[key] if key in variables else None
    weekend = sdk["WeekendInfo"]
    sim_mode = weekend.get("SimMode") if isinstance(weekend, Mapping) else None
    if get("IsReplayPlaying") == 1 or str(sim_mode).strip().casefold() == "replay":
        return WAIT, "Simulator is in replay mode"
    if get("IsOnTrack") == 0 and not any(get(key) == 1 for key in
            ("OnPitRoad", "PlayerCarInPitStall", "PitstopActive")):
        return WAIT, "Waiting for the driver to enter the cockpit"
    if finite(get("PlayerCarIdx"), 63) < 0:
        return WAIT, "Waiting for player data"
    return make_packet(get, weekend, sdk["DriverInfo"], sdk["SessionInfo"],
                       battery_unit(sdk), version=version)


def send_live(send, stop_event=None, *, version=5, hz=20):
    from yaml import YAMLError
    _validate_stream(version, hz)
    stopped = stop_event if stop_event is not None else Event()
    sdk = live_sdk()
    last_state = None
    previous_tick = None
    tick_changed = 0.0
    # GetTickCount64 on Windows can be quantized to 15.625 ms. Keep the
    # target on an absolute high-resolution timeline, even after a late wake.
    deadline = time.perf_counter()
    try:
        while not stopped.is_set():
            start = time.perf_counter()
            try:
                if not sdk.is_initialized:
                    sdk.startup()
                if stopped.is_set():
                    break
                if sdk.is_initialized and sdk.is_connected:
                    interval = 1 / hz
                    try:
                        sdk.freeze_var_buffer_latest()
                        # The wait for a game tick can span a metadata update.
                        # Only a change during the actual read invalidates it.
                        revision = sdk.session_info_update
                        tick = sdk.frozen_tick
                        if tick != previous_tick:
                            tick_changed = start
                            previous_tick = tick
                        if tick is None or start - tick_changed >= 2:
                            packet, state = WAIT, "Waiting for fresh telemetry"
                        else:
                            for attempt in range(2):
                                packet, state = player_frame(sdk, version)
                                if revision == sdk.session_info_update:
                                    break
                                # Never republish a mixed roster. Take a fresh
                                # snapshot before retrying an interrupted read.
                                if not attempt:
                                    sdk.unfreeze_var_buffer_latest()
                                    sdk.freeze_var_buffer_latest()
                                    revision = sdk.session_info_update
                                    if sdk.frozen_tick is None:
                                        packet, state = WAIT, "Waiting for fresh telemetry"
                                        break
                            else:
                                packet, state = WAIT, "Refreshing session information"
                    finally:
                        sdk.unfreeze_var_buffer_latest()
                else:
                    interval = 0.75
                    sdk.shutdown()
                    previous_tick = None
                    packet, state = WAIT, "Waiting for live telemetry"
            except (YAMLError, OSError, ValueError, TypeError, LookupError, struct.error) as exc:
                # The game may replace metadata or shared memory mid-read. Clear
                # stale state and reopen it. Never swallow failures of send().
                sdk.shutdown()
                previous_tick = None
                interval = 0.5
                packet, state = WAIT, f"Refreshing telemetry after {type(exc).__name__}"
            if stopped.is_set():
                break
            send(packet)
            if state != last_state:
                print(state, flush=True)
                last_state = state
            deadline += interval
            now = time.perf_counter()
            # Never send a burst to compensate for a slow read or system sleep.
            if deadline < now - interval:
                deadline = now
            stopped.wait(max(0, deadline - now))
    finally:
        sdk.shutdown()


def send_recording(path, send, export=None, stop_event=None, *, version=5, hz=20):
    import irsdk
    _validate_stream(version, hz)
    stopped = stop_event if stop_event is not None else Event()
    if stopped.is_set():
        return
    metadata, ibt = SessionSDK(), irsdk.IBT()
    with open(path, "rb") as stream:
        header = stream.read(144)
        size = stream.seek(0, 2)
    if len(header) != 144:
        raise ValueError("Incomplete IBT header")
    tick_rate = struct.unpack_from("<i", header, 8)[0]
    count = struct.unpack_from("<i", header, 140)[0]
    sessions_len, sessions_offset, variables, table, buffers, stride = struct.unpack_from("<6i", header, 16)
    offset = struct.unpack_from("<i", header, 52)[0]
    if not 1 <= tick_rate <= 1000 or count <= 0:
        raise ValueError("Invalid IBT sample count or tick rate")
    if (sessions_len < 1 or sessions_offset < 0 or sessions_offset + sessions_len > size
            or variables < 1 or table < 0 or table + variables * 144 > size
            or not 1 <= buffers <= 4 or stride < 1 or offset < 0 or offset + count * stride > size):
        raise ValueError("Incomplete IBT recording or invalid header")
    try:
        if not metadata.startup(test_file=path):
            raise ValueError("Invalid IBT metadata")
        ibt.open(path)
        weekend, drivers, sessions = (metadata[k] or {} for k in ("WeekendInfo", "DriverInfo", "SessionInfo"))
        soc_unit = battery_unit(ibt)
        print(f"IBT replay - {count} samples at {tick_rate} Hz", flush=True)
        start = time.monotonic()
        rate = min(tick_rate, hz)
        # Integer timestamps also handle sources whose rate is not a multiple of hz.
        for n in range((count * rate + tick_rate - 1) // tick_rate):
            if stopped.is_set():
                break
            i = n * tick_rate // rate
            packet, state = make_packet(lambda key: ibt.get(i, key), weekend, drivers, sessions, soc_unit,
                                        version=version)
            if packet == WAIT:
                raise ValueError("Missing track information in IBT recording")
            if not i:
                print(state, flush=True)
            packet = b"REPLAY" + packet[len(b"RACE"):]
            if export is not None:
                export.write(f"{i / tick_rate:.3f}\t{packet.decode('ascii')}\n")
            else:
                send(packet)
                next_tick = min(count, (n + 1) * tick_rate // rate)
                stopped.wait(max(0, start + next_tick / tick_rate - time.monotonic()))
    finally:
        ibt.close()
        metadata.shutdown()


def export_recording(path, output, *, version=5, hz=20):
    """Commit a complete replay only after the source has been read and closed."""
    source, target = Path(path), Path(output)
    if source.resolve() == target.resolve() or (target.exists() and source.samefile(target)):
        raise ValueError("IBT source and replay destination must be different files")
    dest = tempfile.NamedTemporaryFile("w", encoding="ascii", newline="\n", dir=target.parent,
                                       prefix=".replay-", suffix=".tmp", delete=False)
    temporary = Path(dest.name)
    try:
        with dest:
            send_recording(source, None, dest, version=version, hz=hz)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def write_packet(port, packet):
    pending = memoryview(packet + b"\n")
    while pending:
        written = port.write(pending)
        if not written:
            raise TimeoutError("Serial write timed out")
        pending = pending[written:]


def main():
    parser = argparse.ArgumentParser(prog="telemetry.py", description=__doc__)
    parser.add_argument("--serial", metavar="COMn", help="Board port; default is the local browser simulator")
    parser.add_argument("--ibt", metavar="FILE", help="Play a local .ibt recording once")
    parser.add_argument("--export", metavar="FILE.race", help="Convert --ibt to a replay for the browser simulator")
    parser.add_argument("--version", type=int, choices=(4, 5, 6), help="Protocol, default 5 (4 with --serial)")
    parser.add_argument("--hz", type=int, choices=(10, 20), help="Sample rate, default 20 (10 with --serial)")
    args = parser.parse_args()
    version = args.version or (4 if args.serial else 5)
    hz = args.hz or (10 if args.serial else 20)
    with ExitStack() as resources:
        if args.export:
            if not args.ibt or args.serial:
                parser.error("--export requires --ibt and a file output")
            export_recording(args.ibt, args.export, version=version, hz=hz)
            return
        if args.serial:
            import serial
            port = serial.Serial(port=None, baudrate=115200, write_timeout=1)
            port.port, port.dtr, port.rts = args.serial, False, False
            port.open()
            resources.callback(port.close)
            send = lambda data: write_packet(port, data)
        else:
            send = browser_output(resources)
        if args.ibt:
            send_recording(args.ibt, send, version=version, hz=hz)
        else:
            send_live(send, version=version, hz=hz)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, struct.error) as error:
        raise SystemExit(display_text(error)) from None
