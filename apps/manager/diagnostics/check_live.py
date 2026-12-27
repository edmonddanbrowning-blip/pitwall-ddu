"""Read-only iRacing LIVE probe. Only aggregate dashboard statistics leave memory.

Run from the project root with python -B and this script's path.
Exit 0 means advancing LIVE data, 2 means waiting, 1 means the check failed.
The optional JSON report is replaced only after a successful capture.
"""
import argparse
from collections import Counter
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))
import telemetry


# Wire order, inclusive limits in dashboard units, SDK channel or metadata keys.
V4 = [
    ("fuel_l", 0, 2000, "FuelLevel"),
    ("water_c", -100, 350, "WaterTemp"),
    ("oil_c", -100, 350, "OilTemp"),
    ("pit_state", 0, 3, "PitstopActive PlayerCarInPitStall OnPitRoad IsOnTrack"),
]
for wheel in telemetry.WHEELS:
    V4.extend([
        (wheel + "_pressure_kpa", 0, 2000, wheel + "pressure"),
        (wheel + "_carcass_c", -100, 350, wheel + "tempCM"),
        (wheel + "_tread_pct", 0, 100, " ".join(wheel + "wear" + s for s in "LMR")),
    ])
V4.extend([
    ("speed_kmh", 0, 1200, "Speed"),
    ("gear", -1, 15, "Gear"),
    ("rpm", 0, 40000, "RPM"),
    ("shift_rpm", 1, 40000, "DriverInfo.DriverCarSLShiftRPM"),
    ("blink_rpm", 1, 40000, "DriverInfo.DriverCarSLBlinkRPM"),
    ("current_lap_s", 0, 86400, "LapCurrentLapTime"),
    ("last_lap_s", .001, 86400, "LapLastLapTime"),
    ("best_lap_s", .001, 86400, "LapBestLapTime"),
    ("tc_level", 0, 99, "dcTractionControl"),
    ("abs_level", 0, 99, "dcABS"),
    ("battery_pct", 0, 100, "EnergyERSBatteryPct"),
    ("voltage_v", 0, 100, "Voltage"),
])
V5 = [
    ("throttle_pct", 0, 100, "ThrottleRaw Throttle"),
    ("brake_pct", 0, 100, "BrakeRaw Brake"),
    ("bias_pct", 0, 100, "dcBrakeBias"),
    ("abs_active", 0, 1, "BrakeABSactive"),
    ("delta_s", -86400, 86400, "LapDeltaToSessionBestLap LapDeltaToSessionBestLap_OK"),
    ("pit_limit_kph", 1, 1200, "WeekendInfo.TrackPitSpeedLimit"),
    ("limiter", 0, 1, "EngineWarnings dcPitSpeedLimiterToggle"),
    ("flags", 0, 0xffffffff, "SessionFlags"),
    ("first_rpm", 1, 40000, "DriverInfo.DriverCarSLFirstRPM"),
    ("lap", 0, 100000, "Lap"),
    ("time_left_s", 0, 604799, "SessionTimeRemain SessionTimeTotal"),
]
ROSTER = ("CarIdxLapDistPct", "CarIdxPosition", "CarIdxLapCompleted",
          "CarIdxLastLapTime", "CarIdxBestLapTime", "CarIdxF2Time")
INTEGER = {"gear", "pit_state", "tc_level", "abs_level", "abs_active", "limiter", "flags", "lap"}


class Waiting(Exception):
    """A fixed, non-identifying explanation for the absence of LIVE data."""


def snapshot(sdk):
    """Extract both blocks from one frozen tick, discarding metadata races."""
    if not sdk.is_connected:
        raise Waiting("SDK disconnected. Enter a live driving session.")
    sdk.freeze_var_buffer_latest()
    try:
        revision = sdk.session_info_update
        tick = sdk.frozen_tick
        if tick is None:
            return None
        names = set(sdk.var_headers_names)
        def get(key):
            return sdk[key] if key in names else None

        weekend = sdk["WeekendInfo"] or {}
        if get("IsReplayPlaying") or str(weekend.get("SimMode", "")).lower().strip() == "replay":
            raise Waiting("Replay detected. Enter live driving mode.")
        if get("IsOnTrack") != 1 and not any(get(k) == 1 for k in (
                "PitstopActive", "PlayerCarInPitStall", "OnPitRoad")):
            raise Waiting("No active player car. Enter the cockpit or pit stall.")
        player, clock = get("PlayerCarIdx"), get("SessionTime")
        if telemetry.finite(player, 63) < 0 or telemetry.finite(clock, 1e8) < 0:
            return None

        # Isolate only RPM metadata. No driver names, standings or identifiers
        # are copied into the packet or the report. Check array headers separately.
        metadata = sdk["DriverInfo"] or {}
        drivers = {k: metadata[k] for k in (
            "DriverCarSLFirstRPM", "DriverCarSLShiftRPM", "DriverCarSLBlinkRPM") if k in metadata}
        packet, _ = telemetry.make_packet(get, weekend, drivers, {}, telemetry.battery_unit(sdk))
        if revision != sdk.session_info_update or packet == telemetry.WAIT:
            return None
        _, _, _, _, pit, wheel, drive = packet.decode("ascii").split("|")
        values = pit.split(",") + wheel.split(",") + drive.split(",")
        names.update("DriverInfo." + key for key in drivers)
        if "TrackPitSpeedLimit" in weekend:
            names.add("WeekendInfo.TrackPitSpeedLimit")
        session = (weekend.get("TrackID"), get("SessionNum"), get("SessionUniqueID"))
        return tick, clock, session, names, values
    finally:
        sdk.unfreeze_var_buffer_latest()


def sample(sdk, seconds):
    if not sdk.startup() or not sdk.is_connected:
        raise Waiting("No live iRacing SDK connection. Enter the cockpit and run again.")
    fields = V4 + V5
    channels = {key: dict(sources=src.split(), valid=0, missing=0, min=None, max=None, changed=False)
                for key, _, _, src in fields}
    published = set()
    skipped = Counter()
    frames = 0
    start = time.perf_counter()
    first = last = last_tick = session = None
    last_fresh = start
    while time.perf_counter() - start < seconds:
        before = time.perf_counter()
        row = snapshot(sdk)
        if row is None:
            skipped["unstable_or_loading"] += 1
        else:
            tick, clock, identity, names, values = row
            if session is not None and (identity != session or clock < last):
                raise Waiting("Session changed. Run again in a single live session.")
            if tick == last_tick or clock == last:
                skipped["repeated_tick_or_time"] += 1
            else:
                if frames == 0:
                    first, session = clock, identity
                last_tick, last = tick, clock
                frames += 1
                last_fresh = before
                published.update(names)
                for (key, lo, hi, _), raw in zip(fields, values, strict=True):
                    stats = channels[key]
                    if raw == "?":
                        stats["missing"] += 1
                        continue
                    n = float(raw)
                    if not lo <= n <= hi or (key in INTEGER and not n.is_integer()):
                        raise ValueError("Out of range: " + key)
                    stats["valid"] += 1
                    if stats["min"] is None or n < stats["min"]:
                        stats["min"] = n
                    if stats["max"] is None or n > stats["max"]:
                        stats["max"] = n
                    stats["changed"] = stats["min"] != stats["max"]
        time.sleep(max(0, min(before + .05, start + seconds) - time.perf_counter()))

    end = time.perf_counter()
    if frames < 2 or last - first < seconds * .5 or end - last_fresh >= 2 or not sdk.is_connected:
        raise Waiting("Insufficient advancing live ticks. Check the session and retry.")
    keys = sorted({k for stats in channels.values() for k in stats["sources"]})
    return dict(status="live", utc=datetime.now(timezone.utc).isoformat(timespec="seconds"),
                frames=frames, wall_s=round(end-start, 3),
                game_span_s=round(last-first, 3), skipped=dict(skipped),
                sdk_published={k: k in published for k in keys},
                roster_published={k: k in published for k in ROSTER},
                v4={k: channels[k] for k, *_ in V4}, v5={k: channels[k] for k, *_ in V5})


def save_report(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as out:
        temp = Path(out.name)
        try:
            out.write(text + "\n")
            out.close()
            temp.replace(path)
        finally:
            temp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seconds", type=float, default=10)
    parser.add_argument("--output", type=Path, help="Optional aggregate JSON, written only on success")
    args = parser.parse_args()
    if not math.isfinite(args.seconds) or args.seconds < .5:
        parser.error("--seconds must be finite and at least 0.5")
    try:
        sdk = telemetry.live_sdk()
        try:
            report = sample(sdk, args.seconds)
        finally:
            sdk.shutdown()
        text = json.dumps(report, indent=2, allow_nan=False)
        if args.output:
            save_report(args.output, text)
        print(text)
        return 0
    except Waiting as exc:
        print(json.dumps(dict(status="waiting", reason=str(exc), frames_saved=0)))
        return 2
    except Exception as exc:
        # SDK/YAML exceptions may contain personal data. Never echo their text.
        print(json.dumps(dict(status="error", error=type(exc).__name__)))
        return 1


if __name__ == "__main__":
    sys.exit(main())
