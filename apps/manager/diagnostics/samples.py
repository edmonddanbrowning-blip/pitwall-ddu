"""Rebuild the two anonymous, 20 Hz driving previews from local Spa IBTs.

Run with python -B and optionally pass the telemetry directory.
The generated REPLAY5 packets require a v5 receiver.
"""
import argparse
import ctypes
from functools import partial
import json
import itertools
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

import irsdk
import telemetry
from check_recording import DiskTelemetry, verify

PREFIX = "bmwm4gt3_spa 2024 up 2026-09-26 "
# First/last filenames, number of files, first session tick, raw samples.
CLIPS = {
    "drive": ("17-17-47", "17-19-38", 112, 78526, 6666),
    "pit": ("17-22-21", "17-22-39", 19, 94931, 1130),
}


def default_directory():
    docs = ctypes.create_unicode_buffer(260)
    if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, docs):
        raise OSError("Pass the path to the iRacing telemetry directory")
    return Path(docs.value) / "iRacing" / "telemetry"


class JoinedReference:
    """Let the independent disk checker read a continuous sequence of ticks."""

    def __init__(self, parts):
        self.rows = [(part, i) for part in parts for i in range(part.count)]
        self.count = len(self.rows)
        self.tick_rate = parts[0].tick_rate
        self.track_id = parts[0].track_id
        self.spa_gp = parts[0].spa_gp
        self.units = parts[0].units
        self.driver_rpm = parts[0].driver_rpm
        self.pit_limit_kph = parts[0].pit_limit_kph

    def get(self, index, *args):
        part, i = self.rows[index]
        return part.get(i, *args)


def check_drive(source, tick, block):
    """Check these two Spa clips using scalar IBT values and their known setup."""
    raw = partial(source.get, tick)
    # Use the independently recorded limiter switch to cross-check EngineWarnings.
    expected = (
        round(raw("ThrottleRaw") * 100), round(raw("BrakeRaw") * 100),
        raw("dcBrakeBias"), int(raw("BrakeABSactive")),
        raw("LapDeltaToSessionBestLap") if raw("LapDeltaToSessionBestLap_OK") else None,
        72, int(raw("dcPitSpeedLimiterToggle")), raw("SessionFlags"),
        6000, raw("Lap"), round(raw("SessionTimeRemain")),
    )
    for col, (text, target) in enumerate(zip(block.split(","), expected, strict=True)):
        if target is None:
            valid = text == "?"
        else:
            valid = text != "?" and abs(float(text) - target) <= .000501
        if not valid:
            raise ValueError(f"Drive field {col} differs from IBT at tick {tick}")


def event_counts(source):
    """Count contiguous runs in raw 60 Hz data, before the 20 Hz conversion."""
    forward = [source.get(i, "Gear") > 0 for i in range(source.count)]
    rpm = [source.get(i, "RPM") for i in range(source.count)]
    events = {"shift": [g and r >= 6800 for g, r in zip(forward, rpm)],
              "blink": [g and r >= 7200 for g, r in zip(forward, rpm)],
              "abs": [source.get(i, "BrakeABSactive") for i in range(source.count)]}
    stats = {}
    for name, active in events.items():
        runs = [[i for i, _ in group] for on, group in
                itertools.groupby(enumerate(active), key=lambda pair: pair[1]) if on]
        observed = {}
        for hz in (10, 20, 30):
            stride = 60 // hz
            observed[hz] = [sum(any(i % stride == phase for i in run) for run in runs)
                            for phase in range(stride)]
        stats[name] = dict(runs=len(runs), raw_ticks=sum(active),
                           seen_by_hz_and_sampling_phase=observed)
    return stats


def clip(directory, name):
    start, end, file_count, first_tick, raw_count = CLIPS[name]
    files = sorted(p for p in directory.glob(PREFIX + "*.ibt")
                   if PREFIX + start <= p.stem <= PREFIX + end)
    if len(files) != file_count:
        raise ValueError(f"{name}: expected {file_count} source files, found {len(files)}")
    source = JoinedReference([DiskTelemetry(path.read_bytes()) for path in files])
    if source.count != raw_count:
        raise ValueError(f"{name}: unexpected number of ticks")
    origin = source.get(0, "SessionTime")
    for n, (part, i) in enumerate(source.rows):
        if (part.tick_rate != 60 or not part.spa_gp or part.get(i, "SessionNum") != 2
                or part.get(i, "SessionUniqueID") != 3 or part.get(i, "PlayerCarIdx") != 0
                or part.get(i, "SessionTick") != first_tick + n
                or abs(part.get(i, "SessionTime") - origin - n / 60) > 1e-6):
            raise ValueError(f"{name}: discontinuous or mismatched IBT at tick {n}")

    lines = []
    offset = 0
    for path in files:
        info, ibt = telemetry.SessionSDK(), irsdk.IBT()
        try:
            if not info.startup(test_file=str(path)):
                raise ValueError(f"{name}: unreadable metadata at tick {offset}")
            ibt.open(str(path))
            weekend, drivers, sessions = (info[k] for k in ("WeekendInfo", "DriverInfo", "SessionInfo"))
            drivers = dict(drivers, Drivers=[
                dict(d, AbbrevName="DRIVER", UserName="DRIVER") for d in drivers["Drivers"]
            ])
            unit = telemetry.battery_unit(ibt)
            count = ibt._disk_header.session_record_count
            # Keep the 20 Hz sampling phase across file boundaries.
            for i in range(-offset % 3, count, 3):
                at = (offset + i) / 60
                get = partial(ibt.get, i)
                packet, _ = telemetry.make_packet(get, weekend, drivers, sessions, unit)
                packet = packet.decode("ascii").replace("RACE5|", "REPLAY5|", 1)
                parts = packet.split("|")
                if (len(parts) != 8 or parts[:2] != ["REPLAY5", "523"]
                        or parts[7].split(",")[3] != "DRIVER"
                        or not re.fullmatch(r"[0-9.,?|-]+", "|".join(parts[2:]).replace(",DRIVER,", ","))):
                    raise ValueError(f"{name}: unexpected packet fields at {at}s")
                check_drive(source, offset + i, parts[6])
                lines.append(f"{at:.3f}\t{packet}")
            offset += count
        finally:
            ibt.close()
            info.shutdown()
    _, stats = verify(source, lines)
    checks = sum(s["checked"] for s in stats.values())
    print(f"{name}: {source.count} continuous ticks, {len(lines)} frames, {checks} checks")
    return lines, dict(ticks=source.count, frames=len(lines), checks=checks, events=event_counts(source))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path)
    directory = parser.parse_args().directory or default_directory()
    samples, stats = {}, {}
    for key in CLIPS:
        samples[key], stats[key] = clip(directory, key)
    # Local captures need review before they can replace anonymous fixtures.
    verification = HERE.parents[2] / "build/tests/samples"
    verification.mkdir(parents=True, exist_ok=True)
    for key,filename in (("drive","spa-recording.race"),("pit","spa-pit.race")):
        (verification / filename).write_text("\n".join(samples[key])+"\n", encoding="ascii", newline="\n")
    print("Local samples in", verification)
    (verification / "recordings.json").write_text(json.dumps(stats, indent=2)+"\n", encoding="ascii")


if __name__ == "__main__":
    main()
