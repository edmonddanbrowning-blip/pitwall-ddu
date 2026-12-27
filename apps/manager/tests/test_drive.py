"""Exercise the driving block without shared memory or hardware."""
from pathlib import Path
import sys
import unittest

# Allow running this file directly as well as through test discovery.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from drive import drive_block


class DriveTests(unittest.TestCase):
    def setUp(self):
        self.d = dict(PlayerCarIdx=0, IsOnTrack=True, Throttle=.416, Brake=.661,
                      dcBrakeBias=51., BrakeABSactive=True, LapDeltaToSessionBestLap=5.549447,
                      LapDeltaToSessionBestLap_OK=True, EngineWarnings=0, SessionFlags=268697600,
                      Lap=6, SessionTimeRemain=406.8, SessionTimeTotal=1200.)
        self.weekend = {"TrackPitSpeedLimit": "72.00 kph"}
        self.drivers = {"DriverCarSLFirstRPM": 6000.}

    def fields(self, **values):
        block = drive_block((self.d | values).get, self.weekend, self.drivers)
        self.assertTrue(block.isascii())
        fields = block.split(",")
        self.assertEqual(len(fields), 11)
        return fields

    def test_order_and_precision(self):
        self.assertEqual(self.fields(), [
            "42", "66", "51.0", "1", "5.549", "72", "0", "268697600", "6000", "6", "407"])

    def test_pedal_float_rounding(self):
        self.assertEqual(self.fields(Throttle=1.000000119, Brake=-2.24e-8)[:2], ["100", "0"])
        self.assertEqual(self.fields(Throttle=1.01, Brake=-.01)[:2], ["?", "?"])
        self.assertEqual(self.fields(Throttle=True, Brake=float("nan"))[:2], ["?", "?"])

    def test_actual_pedals_override_assisted_inputs(self):
        self.assertEqual(self.fields(ThrottleRaw=.3, Throttle=0, BrakeRaw=0., Brake=1.,
                                     PlayerCarInPitStall=True)[:2], ["30","0"])
        self.assertEqual(self.fields(ThrottleRaw=None, BrakeRaw=float("nan"))[:2], ["42","66"])

    def test_delta_requires_session_reference(self):
        for valid in (False, None):
            self.assertEqual(self.fields(LapDeltaToSessionBestLap_OK=valid,
                                         LapDeltaToBestLap_OK=True, LapDeltaToBestLap=1)[4], "?")
        self.assertEqual(self.fields(LapDeltaToSessionBestLap=-.0001)[4], "0.000")
        self.assertEqual(self.fields(LapDeltaToSessionBestLap=-.321)[4], "-0.321")
        self.assertEqual(self.fields(LapDeltaToSessionBestLap=float("inf"))[4], "?")

    def test_road_limiter_and_abs_are_separate(self):
        self.assertEqual(self.fields(OnPitRoad=True, dcPitSpeedLimiterToggle=True)[6], "0")
        self.assertEqual(self.fields(OnPitRoad=False, EngineWarnings=0x14)[6], "1")
        self.assertEqual(self.fields(EngineWarnings=None, dcPitSpeedLimiterToggle=True)[6], "1")
        self.assertEqual(self.fields(EngineWarnings=None, OnPitRoad=True)[6], "?")
        self.assertEqual(self.fields(BrakeABSactive=None, dcABS=3)[3], "?")
        self.assertEqual(self.fields(BrakeABSactive=False)[3], "0")

    def test_pit_limit_units(self):
        for raw, expected in (("45 mph", "72"), (" 80 km/h ", "80"), ("0 kph", "?"),
                              ("60", "?"), ("unlimited", "?"), (None, "?")):
            self.weekend["TrackPitSpeedLimit"] = raw
            self.assertEqual(self.fields()[5], expected)

    def test_session_fields(self):
        self.assertEqual(self.fields(Lap=0, SessionTimeRemain=0)[9:], ["0", "0"])
        self.assertEqual(self.fields(Lap=-1, SessionTimeRemain=-1)[9:], ["?", "?"])
        self.assertEqual(self.fields(SessionTimeRemain=604800)[10], "?")
        self.assertEqual(self.fields(SessionTimeRemain=604799.9)[10], "?")
        self.assertEqual(self.fields(SessionTimeTotal=604800)[10], "?")
        self.assertEqual(self.fields(SessionFlags=0x80040004)[7], "2147745796")
        self.assertEqual(self.fields(SessionFlags=0xffffffff)[7], "4294967295")
        self.assertEqual(self.fields(SessionFlags=2**32)[7], "?")

    def test_missing_and_invalid_values(self):
        self.assertEqual(self.fields(IsOnTrack=False), ["?"] * 11)
        self.assertEqual(self.fields(PlayerCarIdx=-1), ["?"] * 11)
        self.assertEqual(self.fields(IsOnTrack=False, PlayerCarInPitStall=True)[0], "42")
        self.assertEqual(drive_block({"PlayerCarIdx": 0}.get, None, None), ",".join(["?"] * 11))
        self.drivers["DriverCarSLFirstRPM"] = 0
        self.assertEqual(self.fields()[8], "?")
        self.assertEqual(self.fields(dcBrakeBias=float("nan"))[2], "?")


if __name__ == "__main__":
    unittest.main()
