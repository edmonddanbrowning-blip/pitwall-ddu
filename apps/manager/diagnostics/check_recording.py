"""Compare 10/20 Hz v1-v5 .race exports with their original .ibt, without the bridge.

python apps/manager/diagnostics/check_recording.py lap.ibt shared/samples/spa-recording.race --json expected.json

JSON frames contain the disk sample index, seconds since the first sample (at),
absolute SDK session time, raw SDK values converted to the screen units, and the
player's standings. Unsupported fields are null. No driver identities are exported.
"""
import argparse
from contextlib import ExitStack
import json
import math
import mmap
from pathlib import Path
import re
import struct


# IRSDK header units and wire rounding are separate from the producer.
# Name, raw channel, unit multiplier, accepted range, half the transmitted unit.
VEHICLE = (
    ("speed_kmh", "Speed", 3.6, 0, 1200, .05),
    ("gear", "Gear", 1, -1, 15, 0),
    ("rpm", "RPM", 1, 0, 40000, .5),
    ("fuel_l", "FuelLevel", 1, 0, 2000, .005),
    ("throttle_pct", "Throttle", 100, 0, 100, .05),
    ("brake_pct", "Brake", 100, 0, 100, .05),
    ("water_c", "WaterTemp", 1, -100, 350, .05),
    ("oil_c", "OilTemp", 1, -100, 350, .05),
)
# For the player, the disk recorder can contain local channels instead of CarIdx arrays.
STANDINGS = (
    ("position", "CarIdxPosition", "PlayerCarPosition", 0, 64, 1, 0),
    ("completed", "CarIdxLapCompleted", "LapCompleted", 0, 100000, 4, 0),
    ("progress", "CarIdxLapDistPct", "LapDistPct", 0, 1, 5, .0000005),
    ("last_s", "CarIdxLastLapTime", "LapLastLapTime", .000001, 86400, 8, .0005),
    ("best_s", "CarIdxBestLapTime", "LapBestLapTime", .000001, 86400, 9, .0005),
)

WHEEL = (
    ("speed_kmh", "Speed", 3.6, 0, 1200, .05),
    ("gear", "Gear", 1, -1, 15, 0),
    ("rpm", "RPM", 1, 0, 40000, .5),
    ("shift_rpm", "DriverCarSLShiftRPM", 1, 0, 40000, .5),
    ("blink_rpm", "DriverCarSLBlinkRPM", 1, 0, 40000, .5),
    ("current_lap_s", "LapCurrentLapTime", 1, 0, 86400, .0005),
    ("last_lap_s", "LapLastLapTime", 1, 0, 86400, .0005),
    ("best_lap_s", "LapBestLapTime", 1, 0, 86400, .0005),
    ("tc_level", "dcTractionControl", 1, 0, 99, 0),
    ("abs_level", "dcABS", 1, 0, 99, 0),
    ("battery_pct", "EnergyERSBatteryPct", 1, 0, 100, .05),
    ("voltage_v", "Voltage", 1, 0, 100, .005),
)

DRIVE = (
    ("throttle_pct", .5), ("brake_pct", .5), ("bias_pct", .05), ("abs_active", 0),
    ("delta_s", .0005), ("pit_limit_kph", .5), ("limiter", 0), ("flags", 0),
    ("first_rpm", .5), ("lap", 0), ("time_left_s", .5),
)


class DiskTelemetry:
    """Read the published IRSDK disk header, variable descriptors and data rows."""
    TYPES = ("c", "?", "i", "I", "f", "d")

    def __init__(self, data):
        self.data = data
        if len(data) < 144:
            raise ValueError("Incomplete IBT header")
        self.tick_rate = struct.unpack_from("<i", data, 8)[0]
        metadata_len, metadata_offset = struct.unpack_from("<2i", data, 16)
        if metadata_offset < 0 or metadata_len < 0 or metadata_offset + metadata_len > len(data):
            raise ValueError("Invalid IBT metadata bounds")
        metadata = data[metadata_offset:metadata_offset+metadata_len].decode("cp1252", errors="replace")
        ids = re.search(r"(?m)^ +TrackID: *([0-9]+)[ \t\r]*$", metadata)
        layout = re.search(r"(?m)^ +TrackConfigName: *([^\r\n]*)", metadata)
        if not ids or int(ids[1]) <= 0:
            raise ValueError("Missing track ID in IBT WeekendInfo")
        self.track_id = int(ids[1])
        self.spa_gp = self.track_id == 523 and layout and layout[1].strip(' "\'').casefold() == "grand prix"
        self.driver_rpm = {}
        for key in ("DriverCarSLFirstRPM", "DriverCarSLShiftRPM", "DriverCarSLBlinkRPM"):
            match = re.search(r"(?m)^ +" + key + r": *([0-9]+(?:\.[0-9]+)?)[ \t\r]*$", metadata)
            if match:
                self.driver_rpm[key] = float(match[1])
        self.pit_limit_kph = None
        limit = re.search(r"""(?im)^ +TrackPitSpeedLimit: *['"]?([0-9]+(?:\.[0-9]+)?)[ \t]*"""
                          r"""(kph|km/?h|mph)['"]?[ \t\r]*$""", metadata)
        if limit:
            speed = float(limit[1]) * (1.609344 if limit[2].lower() == "mph" else 1)
            if 1 <= speed <= 1200:
                self.pit_limit_kph = speed
        vars_count, table, _, self.stride = struct.unpack_from("<4i", data, 24)
        self.first_record = struct.unpack_from("<i", data, 52)[0]
        self.count = struct.unpack_from("<i", data, 140)[0]
        if (not 0 < self.tick_rate <= 1000 or self.count < 1 or self.stride < 1 or
                vars_count < 0 or table < 0 or table + vars_count * 144 > len(data) or
                self.first_record < 0 or self.first_record + self.count * self.stride > len(data)):
            raise ValueError("Invalid IBT data bounds")
        self.channels = {}
        self.units = {}
        for i in range(vars_count):
            address = table + 144 * i
            dtype, offset, count = struct.unpack_from("<3i", data, address)
            name = data[address+16:address+48].split(b"\0", 1)[0].decode("ascii")
            if not 0 <= dtype < len(self.TYPES):
                continue
            value = struct.Struct("<" + self.TYPES[dtype])
            if count < 1 or offset < 0 or offset + value.size * count > self.stride:
                raise ValueError(f"Invalid IBT channel bounds for {name}")
            self.channels[name] = offset, count, value
            self.units[name] = data[address+112:address+144].split(b"\0", 1)[0].decode("ascii")

    def get(self, tick_index, name, element=0):
        channel = self.channels.get(name)
        if channel is None:
            return None
        offset, count, value = channel
        if not 0 <= element < count:
            return None
        address = self.first_record + tick_index * self.stride + offset + element * value.size
        return value.unpack_from(self.data, address)[0]


def in_range(number, low, high):
    return type(number) in (float, int) and math.isfinite(number) and low <= number <= high


def pit_reference(ibt, index, car):
    """Derive a pit report directly from scalar IBT channels and SDK units."""
    def raw(name):
        return ibt.get(index, name)

    flags = [raw("PitstopActive"), raw("PlayerCarInPitStall"), raw("OnPitRoad")]
    state = next((level for level, flag in zip((3, 2, 1), flags) if flag == 1), None)
    if state is None and raw("IsOnTrack") == 1 and flags[2] == 0:
        state = 0
    available = car >= 0 and (raw("IsOnTrack") != 0 or state in (1, 2, 3))

    def measured(name, low, high):
        x = raw(name)
        return x if available and in_range(x, low, high) else None

    report = {"fuel_l": measured("FuelLevel", 0, 2000), "water_c": measured("WaterTemp", -100, 350),
              "oil_c": measured("OilTemp", -100, 350), "pit_state": state if available else None,
              "tires": []}
    for wheel in ("LF", "RF", "LR", "RR"):
        bands = [measured(f"{wheel}wear{s}", 0, 1) for s in "LMR"]
        report["tires"].append({
            "pressure_kpa": measured(wheel+"pressure", 0, 2000),
            "carcass_mid_c": measured(wheel+"tempCM", -100, 350),
            "min_tread_pct": 100 * min(bands) if all(n is not None for n in bands) else None,
        })
    return report


def drive_reference(ibt, index, present):
    """Read raw, unrounded display units independently of drive.py."""
    if not present:
        return {name: None for name, _ in DRIVE}

    def raw(key):
        return ibt.get(index, key)

    def signal(key, low, high, whole=False):
        x = raw(key)
        if in_range(x, low, high) and (not whole or int(x) == x):
            return x
        return None

    def bit(key):
        x = raw(key)
        return int(x) if x in (False, True) else None

    def pedal(key):
        x = signal(key+"Raw", -1e-6, 1.000001)
        if x is None:
            x = signal(key, -1e-6, 1.000001)
        return None if x is None else min(100, max(0, 100*x))

    warnings = signal("EngineWarnings", 0, 0xffffffff, whole=True)
    limiter = int(warnings) >> 4 & 1 if warnings is not None else bit("dcPitSpeedLimiterToggle")
    delta = signal("LapDeltaToSessionBestLap", -86400, 86400) if bit("LapDeltaToSessionBestLap_OK") else None
    first = ibt.driver_rpm.get("DriverCarSLFirstRPM")
    left = signal("SessionTimeRemain", 0, 604800)
    if left is not None and (round(left) >= 604800 or raw("SessionTimeTotal") == 604800):
        left = None
    return dict(throttle_pct=pedal("Throttle"), brake_pct=pedal("Brake"),
                bias_pct=signal("dcBrakeBias", 0, 100), abs_active=bit("BrakeABSactive"),
                delta_s=delta, pit_limit_kph=ibt.pit_limit_kph, limiter=limiter,
                flags=signal("SessionFlags", 0, 0xffffffff, whole=True),
                first_rpm=first if in_range(first, 1, 40000) else None,
                lap=signal("Lap", 0, 100000, whole=True), time_left_s=left)


def expected_frame(ibt, index, version):
    car = ibt.get(index, "PlayerCarIdx")
    if not in_range(car, 0, 63):
        car = -1
    vehicle, player = {}, {}
    for name, sdk_key, multiplier, low, high, _ in VEHICLE if version == "REPLAY2" else ():
        raw = ibt.get(index, sdk_key)
        if sdk_key in ("Throttle", "Brake") and in_range(raw, -1e-6, 1.000001):
            raw = min(1, max(0, raw))
        number = raw * multiplier if type(raw) in (float, int) else None
        if (car < 0 or ibt.get(index, "IsOnTrack") == 0 or not in_range(number, low, high)
                or (name == "gear" and int(number) != number)):
            number = None
        vehicle[name] = number
    for name, array, local, low, high, _, _ in STANDINGS:
        number = ibt.get(index, array, car)
        if not in_range(number, low, high) and car >= 0:
            number = ibt.get(index, local)
        player[name] = number if in_range(number, low, high) else None
    frame = {"tick_index": index, "at": index / ibt.tick_rate, "session_time": ibt.get(index, "SessionTime"),
             "player_id": car, "player": player}
    if version in ("REPLAY3", "REPLAY4", "REPLAY5", "REPLAY6"):
        frame["pit"] = pit_reference(ibt, index, car)
    elif version == "REPLAY2":
        frame["vehicle"] = vehicle
    if version in ("REPLAY4", "REPLAY5", "REPLAY6"):
        present = car >= 0 and (ibt.get(index,"IsOnTrack") != 0 or frame["pit"]["pit_state"] in (1,2,3))
        wheel = {}
        for key, channel, scale, low, high, _ in WHEEL:
            raw = ibt.driver_rpm.get(channel) if key in ("shift_rpm","blink_rpm") else ibt.get(index,channel)
            if key == "battery_pct":
                u = ibt.units.get(channel,"").strip().lower()
                if u in ("%", "fraction", "0..1"):
                    scale = 100
                elif u not in ("0..100", "0..100%", "percent points"):
                    raw = None
            value = raw * scale if type(raw) in (float,int) else None
            valid = present and in_range(value, low, high)
            if valid and key in ("gear","tc_level","abs_level"):
                valid = value == int(value)
            if valid and key in ("last_lap_s","best_lap_s","shift_rpm","blink_rpm"):
                valid = value > 0
            wheel[key] = value if valid else None
        frame["wheel"] = wheel
        if version in ("REPLAY5", "REPLAY6"):
            frame["drive"] = drive_reference(ibt, index, present)
            if version == "REPLAY6":
                # Compare the extra channel independently of the bridge encoder.
                total = ibt.get(index, "SessionLapsTotal")
                lap = ibt.get(index, "Lap")
                left = ibt.get(index, "SessionLapsRemainEx")
                if left is None:
                    left = ibt.get(index, "SessionLapsRemain")
                count = None
                if present and not (isinstance(total, (int, float)) and total >= 32767):
                    if (in_range(total, 1, 32766) and int(total) == total
                            and in_range(lap, 1, total) and int(lap) == lap):
                        count = total - lap
                    elif in_range(left, 1, 32766) and int(left) == left:
                        count = left
                frame["drive"]["laps_left"] = count
    return frame


def sample_ticks(ibt, recorded):
    """Infer cadence from the full duration, then check each timestamp in verify()."""
    for hz in (10, 20):
        rate = min(hz, ibt.tick_rate)
        count = math.ceil(ibt.count * rate / ibt.tick_rate)
        if count == len(recorded):
            return (i * ibt.tick_rate // rate for i in range(count))
    # Old exporters used a fixed integer stride even for a non-integral rate ratio.
    legacy = range(0, ibt.count, max(1, ibt.tick_rate // 10))
    if len(legacy) == len(recorded):
        return legacy
    raise ValueError("Replay length differs from the IBT sample count at 10 or 20 Hz")


def verify(ibt, recorded):
    frames, stats = [], {}

    def compare(index, name, actual, expected, tolerance):
        row = stats.setdefault(name, {"checked": 0, "missing": 0, "max_error": 0.0})
        if expected is None:
            if actual is not None:
                raise ValueError(f"tick {index}, {name}: unexpected value {actual}")
            row["missing"] += 1
        else:
            if actual is None or not math.isfinite(actual):
                raise ValueError(f"tick {index}, {name}: missing or nonfinite")
            difference = abs(actual - expected)
            if difference > tolerance + 1e-9:
                raise ValueError(f"tick {index}, {name}: {actual} vs IBT {expected} (tolerance {tolerance})")
            row["max_error"] = max(row["max_error"], difference)
        row["checked"] += 1

    for tick, line in zip(sample_ticks(ibt, recorded), recorded, strict=True):
        timestamp, packet = line.split("\t", 1)
        version, track, elapsed, player_id, *roster = packet.split("|")
        id_text, separator, name = track.partition(":")
        if version not in ("REPLAY1", "REPLAY2", "REPLAY3", "REPLAY4", "REPLAY5", "REPLAY6") or id_text != str(ibt.track_id):
            raise ValueError(f"tick {tick}: replay version or source track ID mismatch")
        frame = expected_frame(ibt, tick, version)
        frames.append(frame)
        if ibt.spa_gp:
            if separator:
                raise ValueError(f"tick {tick}: expected Spa GP track header 523")
        elif not separator or not 1 <= len(name) <= 63 or not all(" " <= c <= "~" for c in name):
            raise ValueError(f"tick {tick}: expected track ID and a printable circuit name")
        compare(tick, "at", float(timestamp), frame["at"], .0005)
        compare(tick, "session_time", float(elapsed), frame["session_time"], .0005)
        compare(tick, "player_id", int(player_id), frame["player_id"], 0)
        if version != "REPLAY1":
            if not roster:
                raise ValueError(f"tick {tick}: missing car data block")
            values = roster.pop(0).split(",")
            if version != "REPLAY2":
                pit = frame["pit"]
                checks = [(k,pit[k],tol) for k,tol in (("fuel_l",.005),("water_c",.05),
                                                        ("oil_c",.05),("pit_state",0))]
                for wheel, tire in zip(("LF","RF","LR","RR"), pit["tires"]):
                    checks.extend((wheel+"."+k, tire[k], .05)
                                  for k in ("pressure_kpa","carcass_mid_c","min_tread_pct"))
            else:
                checks = [(key,frame["vehicle"][key],tol) for key,_,_,_,_,tol in VEHICLE]
            if len(values) != len(checks):
                raise ValueError(f"tick {tick}: incomplete car data block")
            for (key, expected, tolerance), v in zip(checks, values):
                compare(tick, key, None if v == "?" else float(v), expected, tolerance)
        if version in ("REPLAY4", "REPLAY5", "REPLAY6"):
            readings = roster.pop(0).split(",") if roster else []
            if len(readings) != len(WHEEL):
                raise ValueError(f"tick {tick}: incomplete wheel data block")
            for (key,_,_,_,_,tol), text in zip(WHEEL,readings):
                compare(tick, "wheel."+key, None if text == "?" else float(text), frame["wheel"][key],tol)
        if version in ("REPLAY5", "REPLAY6"):
            readings = roster.pop(0).split(",") if roster else []
            keys = DRIVE + (("laps_left", 0),) if version == "REPLAY6" else DRIVE
            if len(readings) != len(keys):
                raise ValueError(f"tick {tick}: incomplete drive data block")
            for (key, tol), value in zip(keys, readings):
                if value != "?" and tol in (0, .5) and not value.isdecimal():
                    raise ValueError(f"tick {tick}: expected integer drive.{key}")
                compare(tick, "drive."+key, None if value == "?" else float(value), frame["drive"][key], tol)
        rows = [r.split(",") for r in roster]
        matches = [r for r in rows if int(r[0]) == frame["player_id"]]
        player = frame["player"]
        should_have_row = frame["player_id"] >= 0 and (bool(player["position"]) or player["progress"] is not None)
        if len(matches) > 1 or bool(matches) != should_have_row:
            raise ValueError(f"tick {tick}: player standings row mismatch")
        if matches:
            row = matches[0]
            if len(row) != 10:
                raise ValueError(f"tick {tick}: incomplete standings row")
            for key, _, _, _, _, col, tolerance in STANDINGS:
                number = float(row[col])
                expected = player[key]
                if key == "position" and expected is None:
                    expected = 0  # Unclassified drivers have rank zero in the wire format.
                compare(tick, key, None if number == -1 else number, expected, tolerance)
    return frames, stats


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ibt", type=Path)
    parser.add_argument("race", type=Path)
    parser.add_argument("--json", type=Path, help="Save unrounded reference values in screen units")
    args = parser.parse_args()
    if args.json and args.json.exists() and any(args.json.samefile(p) for p in (args.ibt, args.race)):
        parser.error("--json must differ from both input files")
    with ExitStack() as resources:
        disk = resources.enter_context(args.ibt.open("rb"))
        data = resources.enter_context(mmap.mmap(disk.fileno(), 0, access=mmap.ACCESS_READ))
        ibt = DiskTelemetry(data)
        frames, stats = verify(ibt, args.race.read_text(encoding="ascii").splitlines())
        reference = {"source": args.ibt.name, "tick_rate": ibt.tick_rate, "raw_samples": ibt.count,
                     "frames": frames}
    if args.json:
        args.json.write_text(json.dumps(reference, allow_nan=False, indent=2) + "\n", encoding="utf-8")
    print(f"PASS {len(frames)} replay frames from {ibt.count} IBT samples, {ibt.tick_rate} Hz")
    for key, entry in stats.items():
        print(f"{key:16} checks {entry['checked']:3}  missing {entry['missing']:3}  max error {entry['max_error']:.9g}")
    print(f"Total field checks: {sum(entry['checked'] for entry in stats.values())}")


if __name__ == "__main__":
    main()
