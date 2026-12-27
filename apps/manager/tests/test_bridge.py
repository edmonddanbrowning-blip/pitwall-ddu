"""Run with python tools/test.py --manager. No running game or serial port required."""
import unittest
import struct
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest.mock import MagicMock, patch
from check_recording import verify
from telemetry import WAIT, downconvert_v4, downconvert_v5, export_recording, live_sdk, main, make_packet, send_live, track_field, write_packet


class RosterTest(unittest.TestCase):
    def test_empty_quoted_initials_with_real_yaml_parser(self):
        from telemetry import SessionSDK
        import irsdk
        for sdk in (SessionSDK(), live_sdk()):
            meta = (b'DriverInfo:\n DriverCarSLFirstRPM: 6000\n DriverSetupName: ""\n'
                    b' Drivers:\n - CarIdx: 0\n   UserName: "Test"\n   Initials: ""\n'
                    b'   AbbrevName: ""\n   TeamName: ""\n')
            sdk._header = SimpleNamespace(session_info_update=1)
            with patch.object(irsdk.IRSDK, "_get_session_info_binary", return_value=meta):
                info = sdk._get_session_info("DriverInfo")
            self.assertEqual(info["DriverCarSLFirstRPM"],6000)
            self.assertEqual(info["DriverSetupName"],"")
            self.assertEqual(info["Drivers"][0],dict(CarIdx=0,UserName="Test",Initials="",AbbrevName="",TeamName=""))

    def test_single_tick_remains_fixed_while_sdk_buffers_rotate(self):
        import irsdk
        mem = bytearray(128)
        for i in range(3):
            struct.pack_into("<ii", mem, 16*i, 100+i, 64+4*i)
            struct.pack_into("<i", mem, 64+4*i, 3000+i)
        sdk = live_sdk()
        sdk._header = SimpleNamespace(var_buf=[irsdk.VarBuffer(mem, i*16, buf_len=4) for i in range(3)])
        sdk.freeze_var_buffer_latest()
        struct.pack_into("<i", mem, 16, 104)
        struct.pack_into("<i", mem, 68, 8000)
        self.assertEqual(sdk.frozen_tick, 101)
        self.assertEqual(struct.unpack("<i", sdk._var_buffer_latest.get_memory())[0], 3001)
        sdk.unfreeze_var_buffer_latest()
        self.assertIsNone(sdk.frozen_tick)
        self.assertFalse(any(slot.is_memory_frozen for slot in sdk._header.var_buf))

    def setUp(self):
        self.weekend = {"TrackID": 523, "TrackConfigName": "Grand Prix"}
        self.drivers = {"Drivers": [{"CarIdx": i, "AbbrevName": f"D{i}, X", "CarNumber": str(i)}
                                    for i in range(12)]}
        self.sessions = {"Sessions": [{"SessionNum": 2, "SessionType": "Race"}]}
        self.data = {"PlayerCarIdx": 11, "SessionNum": 2, "SessionTime": 100,
                     "CarIdxPosition": list(range(1, 13)), "CarIdxLapCompleted": [4] + [3] * 11,
                     "CarIdxLapDistPct": [0.02] + [0.98] * 10 + [0.01],
                     "CarIdxF2Time": [0] + [9.2] * 11}

    def sample(self):
        packet, _ = make_packet(self.data.get, self.weekend, self.drivers, self.sessions)
        return [s.split(b",") for s in packet.split(b"|")[7:]]

    def status(self):
        packet, _ = make_packet(self.data.get, self.weekend, self.drivers, self.sessions)
        self.assertTrue(packet.startswith(b"RACE5|523|"))
        return packet.split(b"|")[4].split(b",")

    def wheel(self, unit=None):
        packet,_ = make_packet(self.data.get, self.weekend, self.drivers, self.sessions, unit)
        return packet.split(b"|")[5].split(b",")

    def test_wheel_units_and_zero(self):
        self.drivers.update(DriverCarSLShiftRPM=6800, DriverCarSLBlinkRPM=7200)
        self.data.update(Speed=10, Gear=-1, RPM=0, LapCurrentLapTime=0, LapLastLapTime=70.4,
                         LapBestLapTime=68.5, dcTractionControl=0, dcABS=3, Voltage=13.4)
        self.assertEqual(self.wheel(), [b"36.0", b"-1", b"0", b"6800", b"7200", b"0.000",
                                        b"70.400", b"68.500", b"0", b"3", b"?", b"13.40"])
        self.data.update(Gear=0, LapLastLapTime=-1, LapBestLapTime=0)
        self.assertEqual(self.wheel()[1], b"0")
        self.assertEqual(self.wheel()[6:8], [b"?", b"?"])

    def test_limits_and_separate_charge_from_consumption_and_voltage(self):
        self.data.update(BrakeABSactive=True, dcTractionControlToggle=True, EnergyMGU_KLapDeployPct=.8,
                         FuelLevelPct=.4, Voltage=13.4, EnergyERSBatteryPct=.55)
        self.assertEqual(self.wheel("%")[8:], [b"?", b"?", b"55.0", b"13.40"])
        self.assertEqual(self.wheel("kWh")[10], b"?")
        self.data["EnergyERSBatteryPct"] = 75
        self.assertEqual(self.wheel("%")[10], b"?")
        self.assertEqual(self.wheel("0..100%")[10], b"75.0")
        self.data.update(EnergyERSBatteryPct=None, Gear=3.7, RPM=float('nan'), dcABS=True,
                         dcTractionControl=.3, Voltage=float('inf'))
        self.assertEqual(self.wheel("%"), [b"?"]*12)
        self.data.update(Speed=0, IsOnTrack=False)
        self.assertEqual(self.wheel(), [b"?"]*12)
        self.data["PlayerCarInPitStall"] = True
        self.assertEqual(self.wheel()[0], b"0.0")

    def test_pit_units_and_four_wheel_order(self):
        self.data.update(IsOnTrack=True, OnPitRoad=False, FuelLevel=35.123, WaterTemp=-1, OilTemp=91.2)
        for i, wheel in enumerate(("LF", "RF", "LR", "RR")):
            self.data.update({wheel+"pressure": 167.25 + i, wheel+"tempCM": 61+i,
                              wheel+"wearL": .88-i*.01, wheel+"wearM": .96, wheel+"wearR": .99})
        self.assertEqual(self.status(), [b"35.12",b"-1.0",b"91.2",b"0",
                                         b"167.2",b"61.0",b"88.0",b"168.2",b"62.0",b"87.0",
                                         b"169.2",b"63.0",b"86.0",b"170.2",b"64.0",b"85.0"])

    def test_sparse_wear_or_missing_working_pressure(self):
        self.data.update(LFcoldPressure=179, PitSvLFP=165, LFtempM=60,
                         LFwearM=.9, LFwearL=1.0, RFpressure=float("nan"), RFtempCM=float("inf"),
                         RFwearM=True, RFwearL=.97, RFwearR=.98, FuelLevel=0, OilTemp=0)
        self.assertEqual(self.status(), [b"0.00",b"?",b"0.0",b"?"] + [b"?"]*12)
        self.data.update(LFwearR=0, LFpressure=0, LFtempCM=-4)
        self.assertEqual(self.status()[4:7], [b"0.0",b"-4.0",b"0.0"])

    def test_service_state_priority_and_garage(self):
        self.data.update(IsOnTrack=False, OnPitRoad=False, PlayerCarInPitStall=False,
                         PitstopActive=False, OilTemp=85)
        self.assertEqual(self.status(), [b"?"] * 16)
        for key, expected in (("OnPitRoad", b"1"), ("PlayerCarInPitStall",b"2"), ("PitstopActive",b"3")):
            self.data[key] = True
            self.assertEqual(self.status()[2:4], [b"85.0",expected])
        self.data["PlayerCarIdx"] = -1
        self.assertEqual(self.status(), [b"?"] * 16)

    def test_frozen_live_tick_clears_and_recovers(self):
        sdk = MagicMock()
        sdk.is_initialized = sdk.is_connected = True
        sdk.frozen_tick = 4
        fields = dict(self.data, WeekendInfo=self.weekend, DriverInfo=self.drivers,
                      SessionInfo=self.sessions, Gear=3)
        sdk._var_headers_dict = self.data | {"Gear": 3}
        sdk.__getitem__.side_effect = fields.get
        stopped = Event()
        now = [100.0]
        packets = []

        def virtual_wait(delay):
            self.assertGreater(delay, 0)
            now[0] += delay

        def send(packet):
            packets.append(packet)
            if packet == WAIT:
                sdk.frozen_tick = 5
            if len(packets) >= 50 or (WAIT in packets and packet != WAIT):
                stopped.set()

        with patch("telemetry.live_sdk", return_value=sdk), patch("telemetry.time.perf_counter", side_effect=lambda: now[0]), \
             patch.object(stopped, "wait", side_effect=virtual_wait):
            send_live(send, stop_event=stopped)
        self.assertIn(WAIT, packets)
        self.assertIn(packets.index(WAIT), (40, 41))
        self.assertEqual(packets[-1].split(b"|")[5].split(b",")[1], b"3")
        self.assertNotEqual(packets[-1], WAIT)
        self.assertGreaterEqual(now[0], 102)
        self.assertLess(now[0], 102.5)
        self.assertEqual(sdk.freeze_var_buffer_latest.call_count, sdk.unfreeze_var_buffer_latest.call_count)
        sdk.shutdown.assert_called_once_with()

    def test_relative_window_keeps_leader_and_nearby_drivers(self):
        for car, expected in ((0, list(range(8))), (6, [0,*range(3,10)]),
                              (9, [0,*range(5,12)]), (11, [0,*range(5,12)])):
            self.data["PlayerCarIdx"] = car
            rows = self.sample()
            self.assertEqual([int(row[0]) for row in rows], expected)
            self.assertEqual([int(row[1]) for row in rows], [n+1 for n in expected])

    def test_leader_and_own_car(self):
        rows = self.sample()
        self.assertEqual(len(rows), 8)
        self.assertEqual(rows[-1][0:4], [b"11", b"12", b"11", b"D11 X"])
        self.assertEqual(rows[0][7], b"0.000")
        self.assertEqual(rows[1][6], b"0")  # Across finish line, still on the lead lap.
        self.assertEqual(rows[-1][6], b"1")
        self.assertEqual(rows[-1][8:], [b"-1.000", b"-1.000"])

    def test_live_only_in_cockpit_and_no_clock_drift(self):
        fields = dict(self.data, WeekendInfo=self.weekend, DriverInfo=self.drivers,
                      SessionInfo=self.sessions, IsOnTrack=True, IsReplayPlaying=True)
        sdk = MagicMock(is_initialized=True, is_connected=True, frozen_tick=0)
        sdk._var_headers_dict = fields
        sdk.__getitem__.side_effect = fields.get
        now, sent, stop = [0.], [], Event()
        def wait(delay):
            now[0] += delay + .009
            sdk.frozen_tick += 1
        def publish(packet):
            sent.append(packet)
            if len(sent)==1:
                fields.update(IsReplayPlaying=False, WeekendInfo=dict(self.weekend, SimMode="Replay"))
            elif len(sent)==2:
                fields.update(WeekendInfo=self.weekend, IsOnTrack=False)
            elif len(sent)==3:
                fields.update(PlayerCarInPitStall=True)
            elif len(sent)==101:
                stop.set()
        with patch("telemetry.live_sdk",return_value=sdk), patch.object(stop,"wait",side_effect=wait), \
             patch("telemetry.time.perf_counter",side_effect=lambda:now[0]):
            send_live(publish, stop)
        self.assertEqual(sent[:3], [WAIT]*3)
        self.assertTrue(all(p.startswith(b"RACE5|") for p in sent[3:]))
        self.assertAlmostEqual(now[0],5.059,places=5)

    def test_duplicate_rank_is_unclassified(self):
        self.data["CarIdxPosition"][-1] = 11
        self.assertEqual(self.sample()[-1][1], b"0")

    def test_practice_f2_time_is_not_a_race_gap(self):
        self.sessions["Sessions"][0]["SessionType"] = "Practice"
        self.assertEqual(self.sample()[1][7], b"-1.000")

    def test_unknown_and_sparse_fields(self):
        self.data.update(CarIdxPosition=None, CarIdxLapDistPct=None, CarIdxLapCompleted=None,
                         LapDistPct=0.123, PlayerCarPosition=0)
        rows = self.sample()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0][:2], [b"11", b"0"])
        self.assertEqual(rows[0][5], b"0.123000")

    def test_other_track_has_vehicle_and_standings(self):
        self.weekend.update(TrackID="25", TrackDisplayName="Nürburgring | GP", TrackConfigName="Sprint")
        self.data.update(FuelLevel=25, WaterTemp=85)
        packet, _ = make_packet(self.data.get, self.weekend, self.drivers, self.sessions, version=4)
        fields = packet.split(b"|")
        self.assertEqual(fields[:2], [b"RACE4", b"25:Nurburgring GP - Sprint"])
        self.assertEqual(fields[4].split(b",")[:2], [b"25.00", b"85.0"])
        self.assertEqual(len(fields[6:]), 8)

    def test_other_spa_layout_and_name_fallback(self):
        self.assertEqual(track_field(self.weekend), "523")
        self.weekend.update(TrackConfigName="Endurance", TrackDisplayName="Spa")
        self.assertEqual(track_field(self.weekend), "523:Spa - Endurance")
        self.assertEqual(track_field({"TrackID":25}), "25:Track 25")
        name = track_field({"TrackID":25, "TrackDisplayName":"x"*80, "TrackConfigName":"Grand Prix"})
        self.assertEqual(len(name.split(":",1)[1]), 63)
        self.assertTrue(name.endswith(" - Grand Prix"))

    def test_invalid_track_waits_for_metadata(self):
        for track in (0, -1, True, None, "not an ID", "523|Spa", 21.5, 1e20):
            self.weekend["TrackID"] = track
            self.assertEqual(make_packet(self.data.get, self.weekend, self.drivers, self.sessions)[0], WAIT)

    def test_v5_and_v4_share_all_vehicle_fields_and_rows(self):
        self.weekend["TrackPitSpeedLimit"] = "72.00 kph"
        self.drivers["DriverCarSLFirstRPM"] = 6000
        self.data.update(Throttle=.42, Brake=.125, dcBrakeBias=51., BrakeABSactive=False,
                         LapDeltaToSessionBestLap_OK=True, LapDeltaToSessionBestLap=-.209,
                         EngineWarnings=16, SessionFlags=2, Lap=7, SessionTimeRemain=304)
        packet, _ = make_packet(self.data.get, self.weekend, self.drivers, self.sessions)
        self.assertEqual(packet.split(b"|")[6], b"42,12,51.0,0,-0.209,72,1,2,6000,7,304")
        self.assertEqual(len(packet.split(b"|")), 15)
        old, _ = make_packet(self.data.get, self.weekend, self.drivers, self.sessions, version=4)
        self.assertEqual(downconvert_v4(packet), old)
        self.assertEqual(downconvert_v4(b"REPLAY"+packet[4:]), b"REPLAY"+old[4:])
        for value in (WAIT, b"NAV1|NEXT", old, b"REPLAY4|523|10|0"):
            self.assertEqual(downconvert_v4(value), value)
        with self.assertRaises(ValueError):
            downconvert_v4(b"RACE5|523|2")
        with self.assertRaises(ValueError):
            make_packet(self.data.get, self.weekend, self.drivers, self.sessions, version=7)

    def test_limited_and_unlimited_session_frames(self):
        self.data.update(IsOnTrack=True, Lap=5, SessionLapsTotal=12, SessionLapsRemainEx=8,
                         SessionTimeRemain=1088, SessionTimeTotal=1800)
        def sample(version=6, **changes):
            data = dict(self.data, **changes)
            return make_packet(data.get, self.weekend, self.drivers, self.sessions, version=version)[0]
        current = sample()
        self.assertEqual(current.split(b"|")[6].split(b",")[-3:], [b"5", b"1088", b"7"])
        for change, wanted in [
            ({"Lap": 12}, b"0"), ({"SessionLapsTotal": None}, b"8"),
            ({"SessionLapsTotal": 32767}, b"?"),
            ({"SessionLapsTotal": None, "SessionLapsRemainEx": 32767}, b"?"),
            ({"SessionLapsTotal": None, "SessionLapsRemainEx": 0}, b"?"),
            ({"SessionLapsTotal": None, "SessionLapsRemainEx": 1.5}, b"?"),
            ({"SessionLapsTotal": None, "SessionLapsRemainEx": None, "SessionLapsRemain": 3}, b"3"),
            ({"IsOnTrack": False}, b"?"), ({"PlayerCarIdx": None}, b"?")
        ]:
            self.assertEqual(sample(**change).split(b"|")[6].split(b",")[-1], wanted)
        self.assertEqual(downconvert_v5(current), sample(5))
        self.assertEqual(downconvert_v4(current), sample(4))
        self.assertEqual(downconvert_v5(b"REPLAY"+current[4:]), b"REPLAY"+sample(5)[4:])
        with self.assertRaises(ValueError):
            downconvert_v5(b"RACE6|523|2")

    def test_partial_session_metadata_and_duplicate_driver(self):
        self.assertEqual(make_packet(self.data.get, None, None, None)[0], WAIT)
        for broken in (None, [], 1, "loading", [None, 1]):
            packet, _ = make_packet(self.data.get, self.weekend,
                                    {"Drivers": broken}, {"Sessions": broken})
            self.assertEqual(len(packet.split(b"|")), 7)
            self.assertEqual(len(downconvert_v4(packet).split(b"|")), 6)
        self.drivers["Drivers"] = [None, {"CarIdx": True}, {"CarIdx": 0}, {"CarIdx": 0}]
        self.sessions["Sessions"] = [None, "incomplete"]
        self.assertEqual(len(self.sample()), 1)

    def test_transient_metadata_and_revision_change_recover(self):
        sdk = MagicMock(is_initialized=True, is_connected=True, frozen_tick=42)
        sdk._var_headers_dict = self.data | {"Throttle": 1}
        fields = dict(self.data, WeekendInfo=self.weekend, DriverInfo=self.drivers,
                      SessionInfo=self.sessions, Throttle=.64)
        packets, stop = [], Event()
        def read(key):
            if key == "DriverInfo":
                if not packets:
                    raise struct.error("partial session")
                if len(packets) == 1:
                    sdk.session_info_update = 4
            if key in self.data or key == "Throttle":
                self.assertGreater(sdk.freeze_var_buffer_latest.call_count,
                                   sdk.unfreeze_var_buffer_latest.call_count)
            return fields.get(key)
        def send(packet):
            packets.append(packet)
            if len(packets) == 3:
                stop.set()
        sdk.__getitem__.side_effect = read
        sdk.session_info_update = 3
        with patch("telemetry.live_sdk", return_value=sdk), patch.object(stop, "wait"):
            send_live(send, stop_event=stop)
        self.assertEqual(packets[0], WAIT)
        self.assertTrue(packets[1].startswith(b"RACE5|"))
        self.assertEqual(packets[-1].split(b"|")[6].split(b",")[0], b"64")
        self.assertEqual(sdk.unfreeze_var_buffer_latest.call_count, 4)
        self.assertEqual(sdk.shutdown.call_count, 2)

    def test_sdk_event_released_on_startup_timeout_and_shutdown(self):
        import ctypes
        if not hasattr(ctypes, "windll"):
            self.skipTest("Windows only")
        with patch.object(ctypes.windll, "kernel32") as kernel:
            sdk = live_sdk()
            kernel.OpenEventW.return_value = 12
            kernel.WaitForSingleObject.return_value = 258
            with patch.object(sdk, "_check_sim_status", return_value=True):
                self.assertFalse(sdk.startup())
            sdk.shutdown()
            kernel.CloseHandle.assert_called_once_with(12)
            sdk._data_valid_event = 36
            sdk.shutdown()
            kernel.CloseHandle.assert_called_with(36)
            self.assertEqual(kernel.CloseHandle.call_count, 2)

    def test_output_errors_do_not_trigger_reconnect(self):
        sdk = MagicMock(is_initialized=True, is_connected=True, frozen_tick=42)
        send = MagicMock(side_effect=TimeoutError("test"))
        with patch("telemetry.live_sdk", return_value=sdk):
            with self.assertRaises(TimeoutError):
                send_live(send, version=4, hz=10)
        send.assert_called_once()
        sdk.shutdown.assert_called_once()


class OutputTest(unittest.TestCase):
    def test_disk_verification_supports_every_version_and_rate(self):
        def raw(tick, key, element=0):
            fields = {"PlayerCarIdx": 0, "SessionTime": tick/60, "IsOnTrack": True,
                      "OnPitRoad": False, "Throttle": .1, "Brake": .2, "dcBrakeBias": 51.,
                      "BrakeABSactive": True, "LapDeltaToSessionBestLap": -.75,
                      "LapDeltaToSessionBestLap_OK": True, "SessionFlags": 2, "Lap": 4,
                      "SessionTimeRemain": 12., "SessionLapsTotal": 10, "EngineWarnings": 16}
            return fields.get(key)
        disk = SimpleNamespace(get=raw, tick_rate=60, count=60, track_id=523, spa_gp=True,
                               driver_rpm={"DriverCarSLFirstRPM": 6000}, pit_limit_kph=72, units={})
        pit = ["?"] * 16
        pit[3] = "0"
        blocks = [",".join(pit), ",".join(["?"]*12), "10,20,51.0,1,-0.750,72,1,2,6000,4,12"]
        for version in range(1, 7):
            tail = blocks[:max(0, version-2)] if version != 2 else ["?,?,?,?,10.0,20.0,?,?"]
            if version == 6:
                tail[-1] += ",6"
            for hz in (10, 20):
                lines = ["|".join([f"{i/hz:.3f}\tREPLAY{version}", "523", f"{i/hz:.3f}", "0", *tail])
                         for i in range(hz)]
                frames, stats = verify(disk, lines)
                self.assertEqual(len(frames), hz)
                self.assertEqual(frames[1]["tick_index"], 60//hz)
                if version >= 5:
                    self.assertEqual(stats["drive.abs_active"]["checked"], hz)
                    for j in range(12 if version==6 else 11):
                        corrupt = tail[2].split(",")
                        corrupt[j] = "?"
                        bad = lines[:]
                        bad[0] = bad[0].replace(tail[2], ",".join(corrupt))
                        with self.assertRaisesRegex(ValueError, r"drive\."):
                            verify(disk, bad)

    def test_short_writes_resume_and_zero_times_out(self):
        port = MagicMock()
        buf = bytearray()
        def two(data):
            buf.extend(data[:2])
            return min(len(data), 2)
        port.write.side_effect = two
        write_packet(port, WAIT)
        self.assertEqual(buf, WAIT+b"\n")
        port.write.side_effect = [2, 0]
        with self.assertRaises(TimeoutError):
            write_packet(port, WAIT)

    def test_cli_serial_legacy_default_and_v5_opt_in(self):
        for extra, version, hz in (([], 4, 10), (["--version", "5", "--hz", "20"], 5, 20)):
            with patch("sys.argv", ["telemetry.py","--serial","TEST",*extra]), \
                    patch("serial.Serial") as serial, patch("telemetry.send_live") as live:
                main()
                self.assertEqual(live.call_args.kwargs, dict(version=version, hz=hz))
                serial.return_value.close.assert_called_once()

    def test_invalid_source_and_alias_never_truncate_files(self):
        with TemporaryDirectory() as directory:
            source, target = Path(directory)/"test.ibt", Path(directory)/"test.race"
            source.write_bytes(b"incomplete")
            target.write_bytes(b"existing")
            with self.assertRaisesRegex(ValueError, "different files"):
                export_recording(source, source)
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                export_recording(source, target)
            self.assertEqual(source.read_bytes(), b"incomplete")
            self.assertEqual(target.read_bytes(), b"existing")
            self.assertCountEqual(Path(directory).iterdir(), [source, target])

    def test_failed_stream_preserves_previous_export(self):
        with TemporaryDirectory() as directory:
            source, target = Path(directory)/"test.ibt", Path(directory)/"test.race"
            source.write_bytes(b"source")
            target.write_bytes(b"previous")
            def stream(path, send, file, *, version, hz):
                self.assertEqual((version, hz), (5,20))
                file.write("next")
                self.assertEqual(target.read_bytes(), b"previous")
                if failing:
                    raise OSError("read failed")
            with patch("telemetry.send_recording", side_effect=stream):
                failing = True
                with self.assertRaises(OSError):
                    export_recording(source, target)
                self.assertEqual(target.read_bytes(), b"previous")
                self.assertCountEqual(Path(directory).iterdir(), [source, target])
                failing = False
                export_recording(source, target)
                self.assertEqual(target.read_bytes(), b"next")


if __name__ == "__main__":
    unittest.main()
