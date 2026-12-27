"""Optional driving data appended to a single iRacing telemetry snapshot."""
import math
import re

UNKNOWN = "?"
PIT_SPEED_LIMITER = 0x10  # irsdk_EngineWarnings
UNLIMITED_SECONDS = 604800
_LIMIT = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(kph|km/h|kmh|mph)", re.I)


def _valid(value, low, high):
    return type(value) in (int, float) and low <= value <= high and math.isfinite(value)


def _whole(value, high):
    return _valid(value, 0, high) and value == int(value)


def _bit(value):
    return str(int(value)) if type(value) is bool or _whole(value, 1) else UNKNOWN


def _pedal(value):
    # The IBT recorder can overshoot both endpoints by a float32 rounding error.
    if not _valid(value, -1e-6, 1 + 1e-6):
        return UNKNOWN
    return str(round(min(1, max(0, value)) * 100))


def pedal_input(get, channel):
    # Pit auto-hold and driving aids can apply the brake with the pedal released.
    value = _pedal(get(channel + "Raw"))
    return _pedal(get(channel)) if value == UNKNOWN else value


def _limit(text):
    match = _LIMIT.fullmatch(text.strip()) if isinstance(text, str) else None
    if not match:
        return UNKNOWN
    speed = float(match[1]) * (1.609344 if match[2].lower() == "mph" else 1)
    return str(round(speed)) if _valid(speed, 1, 1200) else UNKNOWN


def session_laps_left(get):
    """Full laps after the current lap. Ignore iRacing's unlimited session."""
    player = get("PlayerCarIdx")
    in_pit = any(get(k) == 1 for k in ("OnPitRoad", "PlayerCarInPitStall", "PitstopActive"))
    if not _whole(player, 63) or (get("IsOnTrack") == 0 and not in_pit):
        return UNKNOWN
    lap, total = get("Lap"), get("SessionLapsTotal")
    if type(total) in (int, float) and total >= 32767:
        return UNKNOWN
    if _whole(total, 32766) and total and _whole(lap, total) and lap:
        return str(int(total - lap))
    left = get("SessionLapsRemainEx")
    if left is None:
        left = get("SessionLapsRemain")
    return str(int(left)) if _whole(left, 32766) and left else UNKNOWN


def drive_block(get, weekend, drivers):
    """Return throttle, brake, bias, ABS active, session delta, pit limit,
    limiter, flags, first shift light RPM, current lap and seconds remaining.
    The caller supplies a frozen SDK frame or the current IBT row.
    """
    player = get("PlayerCarIdx")
    in_pit = any(get(k) == 1 for k in ("OnPitRoad", "PlayerCarInPitStall", "PitstopActive"))
    if not _whole(player, 63) or (get("IsOnTrack") == 0 and not in_pit):
        return ",".join([UNKNOWN] * 11)

    bias = get("dcBrakeBias")
    delta = get("LapDeltaToSessionBestLap")
    delta_text = UNKNOWN
    if get("LapDeltaToSessionBestLap_OK") == 1 and _valid(delta, -86400, 86400):
        delta_text = f"{delta:.3f}"
        if delta_text == "-0.000":
            delta_text = "0.000"

    warnings = get("EngineWarnings")
    # Being on pit road alone does not imply the speed limiter is engaged.
    if _whole(warnings, 0xffffffff):
        limiter = str(int(bool(int(warnings) & PIT_SPEED_LIMITER)))
    else:
        limiter = _bit(get("dcPitSpeedLimiterToggle"))
    flags = get("SessionFlags")
    first = (drivers or {}).get("DriverCarSLFirstRPM")
    lap = get("Lap")
    left = get("SessionTimeRemain")
    timed = (_valid(left, 0, UNLIMITED_SECONDS) and round(left) < UNLIMITED_SECONDS
             and get("SessionTimeTotal") != UNLIMITED_SECONDS)

    return ",".join((
        pedal_input(get, "Throttle"),
        pedal_input(get, "Brake"),
        f"{bias:.1f}" if _valid(bias, 0, 100) else UNKNOWN,
        _bit(get("BrakeABSactive")),
        delta_text,
        _limit((weekend or {}).get("TrackPitSpeedLimit")),
        limiter,
        str(int(flags)) if _whole(flags, 0xffffffff) else UNKNOWN,
        str(round(first)) if _valid(first, 1, 40000) else UNKNOWN,
        str(int(lap)) if _whole(lap, 100000) else UNKNOWN,
        str(round(left)) if timed else UNKNOWN,
    ))
