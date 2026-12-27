"""Exercise the manager's real polling/publishing threads without a game, COM port or GUI."""
from pathlib import Path
from http.server import ThreadingHTTPServer
import json
import tempfile
from threading import Event, Thread
import time
import unittest
from unittest.mock import patch
from urllib.request import urlopen

import serial
from bindings import Bindings
from telemetry import WAIT
from runtime_paths import DATA, resources
from manager import Manager, board_report, board_matches_sent, load_replay, handler_for

LIVE_FRAME = b"RACE2|523|35.250|0|80,2,3500,12,10,0,85,92"
PIT = b"16.94,81.2,93.7,2,?,?,?,?,?,?,?,?,?,?,?,?"
WHEEL = b"99,2,4200,6800,7200,90,140,139,3,3,?,13.4"
DRIVE = b"38,0,51.0,0,-0.125,72,0,2,6000,3,242"
ROW = b"0,1,64,YOU,2,0.2,0,0,140,139"
LIVE6 = b"|".join((b"RACE6", b"523", b"30.000", b"0", PIT, WHEEL, DRIVE+b",9", ROW))
LIVE5 = b"|".join((b"RACE5", b"523", b"30.000", b"0", PIT, WHEEL, DRIVE, ROW))
LIVE4 = b"|".join((b"RACE4", b"523", b"30.000", b"0", PIT, WHEEL, ROW))
REPORT = b"RACEINFO|1.6.0-drive|3|LIVE|1|2|30.000|93.7|81.2|16.94"


class ResourceLayout(unittest.TestCase):
    def test_checkout_and_unpacked_distribution(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            app = root / "apps/manager"
            app.mkdir(parents=True)
            self.assertEqual(resources(app), (root / "shared", root / "build/web/RaceDisplay.html"))
            (root / "data").mkdir()
            self.assertEqual(resources(root), (root / "data", root / "RaceDisplay.html"))


class TestInput:
    def __init__(self):
        self.down = set()
        self.polled = Event()

    def poll(self, _keys):
        self.polled.set()
        return self.down.copy(), {}

    def close(self):
        pass


class DuplexPort:
    def __init__(self):
        self.port = None
        self.sent = bytearray()
        self.incoming = bytearray()
        self.closed = True

    def open(self):
        self.closed = False

    def close(self):
        self.closed = True

    def write(self, data):
        self.sent.extend(data)
        return len(data)

    @property
    def in_waiting(self):
        return len(self.incoming)

    def read(self, size):
        data = bytes(self.incoming[:size])
        del self.incoming[:size]
        return data


class ManagerTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "buttons.json"
        self.input = TestInput()
        self.publish = None
        self.live_started = Event()
        def live(publish, stop_event, version):
            self.assertEqual(version, 6)
            self.publish = publish
            self.live_started.set()
            stop_event.wait()
        for target, replacement in (("manager.InputDevices", lambda: self.input), ("manager.send_live", live)):
            mock = patch(target, replacement)
            mock.start()
            self.addCleanup(mock.stop)
        self.manager = Manager(self.path)
        self.addCleanup(self.manager.close)
        self.assertTrue(self.live_started.wait(1))
        self.sample_keys()

    def sample_keys(self, *keys):
        with self.manager.lock:
            self.input.down = set(keys)
            self.input.polled.clear()
        self.assertTrue(self.input.polled.wait(1))
        with self.manager.lock:  # Worker releases this after processing the sampled keys.
            return self.manager.nav

    def connect_loop(self):
        port = serial.serial_for_url("loop://", timeout=.3)
        with self.manager.lock:
            self.manager.usb = port
        return port

    def wait_for(self, manager, predicate):
        limit = time.monotonic() + 2
        while time.monotonic() < limit:
            with manager.lock:
                if predicate(): return
            time.sleep(.005)
        self.fail("Manager thread did not reach the requested state")

    def test_three_panel_status_and_legacy_four_page_status(self):
        self.assertEqual(board_report(REPORT)["page"],3)
        status = REPORT.replace(b"1.6.0-drive", b"1.7.0-drive")
        self.assertIsNone(board_report(status))
        for page in range(3):
            self.assertEqual(board_report(status.replace(b"|3|LIVE", f"|{page}|LIVE".encode()))["page"],page)

    def test_twenty_car_status_matches_only_capable_versions(self):
        for version in ("1.7.0-grid20", "1.8.0-drive20", "1.9.0-drive20","2.1.0-pitwall"):
            raw=f"RACEINFO|{version}|2|LIVE|20|0|1|nan|nan|nan".encode()
            self.assertEqual(board_report(raw)["count"],20)
            self.assertIsNone(board_report(raw.replace(b"|20|",b"|21|")))
            self.assertEqual(board_report(raw.replace(b"|2|",b"|3|")) is None,version in ("1.8.0-drive20","1.9.0-drive20","2.1.0-pitwall"))
            self.assertIsNone(board_report(raw.replace(version.encode(),b"1.7.0-drive")))

    def test_protocol_is_per_connection_and_requires_fresh_exact_firmware(self):
        m = self.manager
        first, second = DuplexPort(), DuplexPort()
        self.publish(LIVE5)
        with patch("manager.port_list", return_value=[{"port":"TEST"}]), patch(
                "manager.serial.Serial", side_effect=[first, second]):
            with m.lock:
                m.set_port("TEST")
                self.assertEqual(m.status()["board_protocol"], 4)
                self.assertIn(LIVE4, first.sent.splitlines())
                self.assertNotIn(LIVE5, first.sent.splitlines())
            for version in (b"1.5.2-car", b"1.6.0-drive-beta", b"1.6.0-drive", b"1.7.0-drive-beta", b"1.7.0-drive", b"1.7.0-grid20", b"1.8.0-drive20-rc", b"1.8.0-drive20", b"1.9.0-drive20-rc", b"2.1.0-pitwall-beta", b"1.9.0-drive20", b"2.1.0-pitwall"):
                with m.lock:
                    report = REPORT.replace(b"1.6.0-drive", version)
                    if version in (b"1.7.0-drive", b"1.8.0-drive20", b"1.9.0-drive20", b"2.1.0-pitwall"):
                        report = report.replace(b"|3|LIVE", b"|0|LIVE")
                    first.incoming.extend(report + b"\n")
                self.wait_for(m, lambda: m.board and m.board["firmware"] == version.decode())
                expected = 6 if version in (b"1.9.0-drive20", b"2.1.0-pitwall") else 5 if version in (b"1.6.0-drive",b"1.7.0-drive",b"1.8.0-drive20") else 4
                with m.lock:
                    self.assertEqual(m.status()["board_protocol"], expected)
                    self.assertTrue(m.status()["board_match"])
                    for src in (b"REPLAY", b"RACE"):
                        packet = LIVE6.replace(b"RACE", src)
                        self.publish(packet)
                        self.assertEqual(m.frame()[0], packet)
                        self.assertEqual(m.status()["feed"], "REPLAY" if src == b"REPLAY" else "LIVE")
                        wire = ({4:LIVE4,5:LIVE5,6:LIVE6}[expected]).replace(b"RACE", src)
                        self.assertEqual(first.sent.splitlines()[-1], wire)
                        self.assertEqual(m.board_sent[-1][1], wire)
            with m.lock:
                m.board_at -= 4
                self.publish(LIVE6)  # A stale port must downgrade even before /status is read.
                self.assertEqual(first.sent.splitlines()[-1], LIVE4)
                self.assertEqual(m.status()["board_state"], "timeout")
                self.assertEqual(m.status()["board_protocol"], 4)
                first.incoming.extend(REPORT + b"\n")
            self.wait_for(m, lambda: m.status()["board_protocol"] == 5)
            with m.lock:
                m.set_port("")
                self.assertTrue(first.closed)
                self.assertIsNone(m.status()["board_protocol"])
                m.set_port("TEST")
                self.assertEqual(m.status()["board_protocol"], 4)
                self.assertIn(LIVE4, second.sent.splitlines())
                self.assertNotIn(LIVE5, second.sent.splitlines())
                self.assertIsNone(m.status()["board"])

    def test_v5_board_match_accounts_for_extra_block_and_tick(self):
        report = board_report(REPORT)
        for packet in (LIVE4, LIVE5, LIVE6):
            self.assertTrue(board_matches_sent(report, [(8.1, packet)], 11))
            self.assertIsNone(board_matches_sent(report, [(7.9, packet)], 11))
            self.assertIsNone(board_matches_sent(report, [(10, packet.replace(b"30.000",b"30.050"))], 11))
            self.assertFalse(board_matches_sent(report, [(10, packet.replace(b"16.94",b"16.95"))], 11))
            self.assertFalse(board_matches_sent(report, [(10, packet.replace(b"RACE",b"REPLAY"))], 11))
            self.assertFalse(board_matches_sent(report, [(10, packet.rsplit(b"|",1)[0])], 11))
        self.assertEqual(board_report(REPORT.replace(b"LIVE", b"WAIT"))["source"],"WAIT")

    def test_feed_timeout_wait_and_recovery(self):
        m = self.manager
        with m.lock:
            self.assertEqual(m.status()["feed"],"WAIT")
            self.publish(LIVE5)
            self.assertEqual(m.status()["feed"],"LIVE")
            m.packet_at -= 2.1
            self.assertEqual(m.frame()[0],WAIT)
            self.assertEqual(m.status()["feed"],"WAIT")
            self.assertIsNone(m.status()["age_ms"])
            self.assertIsNone(m.status()["game_time"])
            self.publish(LIVE5)
            self.assertTrue(m.status()["active"])
            self.publish(WAIT)
            self.assertFalse(m.status()["active"])
            self.assertEqual(m.status()["frames"],2)

    def test_http_preview_keeps_v5_when_board_receives_v4(self):
        m = self.manager
        loop = self.connect_loop()
        self.publish(LIVE5)
        self.assertEqual(loop.read(loop.in_waiting), LIVE4 + b"\n")
        # Build a local fixture so this runs even before the Wasm bundle is linked.
        root = self.path.parent
        preview = root / "RaceDisplay.html"
        preview.write_text("preview", encoding="utf-8")
        with patch("manager.PREVIEW", preview):
            handler = handler_for(m,"temporary")
        with ThreadingHTTPServer(("127.0.0.1",0),handler) as server:
            url = f"http://127.0.0.1:{server.server_port}"
            thread = Thread(target=server.serve_forever, args=(.01,), daemon=True)
            thread.start()
            try:
                with urlopen(url+"/manage", timeout=2) as response:
                    html = response.read().decode()
                    self.assertIn('href="/#wheel"',html)
                    self.assertIn("驾驶版",html)
                with urlopen(url+"/frame", timeout=2) as response:
                    self.assertEqual(response.read(),LIVE5)
                    self.assertEqual(response.headers["X-Race-Nav-Count"],"0")
                with urlopen(url+"/status",timeout=2) as response:
                    data = json.load(response)
                    self.assertEqual(data["board_protocol"],4)
                    self.assertEqual(data["feed"],"LIVE")
                self.publish(LIVE5.replace(b"523",b"498:Mugello GP"))
                with urlopen(url+"/frame",timeout=2) as response:
                    self.assertEqual(response.headers["X-Race-Map-Id"],"498")
                with urlopen(url+"/map-packets",timeout=2) as response:
                    self.assertEqual(response.headers["X-Race-Map-Revision"],"498")
                    self.assertEqual(response.read().count(b"MAP1|498|256|"),4)
                self.publish(WAIT)
                with urlopen(url+"/frame", timeout=2) as response:
                    self.assertEqual(response.read(),WAIT)
                    self.assertEqual(response.headers["X-Race-Map-Id"],"0")
                with urlopen(url+"/map-packets",timeout=2) as response:
                    self.assertEqual(response.read(),b"")
            finally:
                server.shutdown()
                thread.join(timeout=1)

    def test_initial_replay_sources_and_timing(self):
        for mode, name in (("sample", "spa-recording.race"), ("pit", "spa-pit.race")):
            rows, duration = load_replay(DATA / "samples" / name)
            self.assertAlmostEqual(duration, rows[-1][0] + rows[1][0])
            with patch("manager.send_live") as live:
                m = Manager(self.path,source=mode)
                try:
                    self.wait_for(m, lambda: m.frames >= 2)
                    with m.lock:
                        self.assertEqual(m.status()["feed"],"REPLAY")
                        self.assertEqual(m.mode, mode)
                        self.assertEqual(m.frame()[0],rows[m.frames-1][1])
                        self.assertTrue(m.frame()[0].startswith(b"REPLAY5|"))
                    live.assert_not_called()
                finally:
                    m.close()

    def test_replay_error_clears_previous_frame_and_allows_retry(self):
        m = self.manager
        self.publish(LIVE5)
        with patch("manager.load_replay", side_effect=ValueError("bad replay")):
            m.set_source("pit")
            self.wait_for(m, lambda: bool(m.source_error))
            self.assertEqual(m.status()["source_error"],"bad replay")
            self.assertEqual(m.status()["feed"],"WAIT")
            self.assertEqual(m.frame()[0],WAIT)
        m.set_source("pit")
        self.wait_for(m, lambda: m.frames > 0)
        self.assertEqual(m.status()["feed"],"REPLAY")
        self.assertEqual(m.source_error,"")

    def test_offline_circuits_follow_the_sdk_and_clear_on_exit(self):
        from circuit_cache import catalog, packets
        self.assertGreaterEqual(len(catalog()),389)
        for ident in catalog():
            key, lines = packets(ident)
            self.assertEqual(key, ident)
            self.assertEqual(lines.count(b"MAP1|"),4)
        self.assertEqual(packets(88776),(0,b""))
        device = self.connect_loop()
        m = self.manager
        with m.lock:
            wire = LIVE6.replace(b"523",b"168:Suzuka")
            self.publish(wire)
            self.assertEqual(device.read(device.in_waiting),LIVE4.replace(b"523",b"168:Suzuka")+b"\n")
            m.board = board_report(REPORT.replace(b"1.6.0-drive|3", b"2.1.0-pitwall|2"))
            m.board_at = time.monotonic()
            self.publish(wire)
            self.assertEqual(device.read(device.in_waiting),packets(168)[1]+wire+b"\n")
            self.publish(wire)
            self.assertEqual(device.read(device.in_waiting),wire+b"\n")
            self.publish(WAIT)
            self.assertEqual(device.read(device.in_waiting),b"MAP1|0|0|0|\n"+WAIT+b"\n")
            self.assertEqual(m.sent_map,0)

    def test_background_navigation_and_usb_lines(self):
        port = self.connect_loop()
        self.publish(LIVE_FRAME)
        self.assertEqual(self.sample_keys("key:39"), 1)
        self.assertEqual(self.sample_keys("key:39"), 1)
        self.sample_keys()
        self.assertEqual(self.sample_keys("key:37"), 0)
        self.assertEqual(port.read(port.in_waiting), LIVE_FRAME + b"\nNAV1|NEXT\nNAV1|PREV\n")

    def test_switch_source_resets_and_invalidates_previous_publisher(self):
        port = self.connect_loop()
        old_source = self.publish
        old_source(LIVE_FRAME)
        self.manager.set_source("sample")
        old_source(LIVE_FRAME)  # An SDK frame may finish processing after a session switch.
        limit = time.monotonic() + 1
        while time.monotonic() < limit:
            with self.manager.lock:
                if self.manager.frames: break
            time.sleep(.005)
        with self.manager.lock:
            packet, _ = self.manager.frame()
            self.assertTrue(packet.startswith(b"REPLAY"))
            self.assertEqual(self.manager.mode, "sample")
        self.live_started.clear()
        self.manager.set_source("live")
        self.assertTrue(self.live_started.wait(1))
        with self.manager.lock:
            self.assertEqual(self.manager.frame()[0], WAIT)
            self.assertEqual(self.manager.frames, 0)
            sent = port.read(port.in_waiting).splitlines()
        self.assertEqual(sent[:2], [LIVE_FRAME, WAIT])
        self.assertNotIn(LIVE_FRAME, sent[2:])
        self.assertEqual(sent[-1], WAIT)

    def test_learning_save_error_preserves_working_binding_and_keeps_polling(self):
        with self.manager.lock:
            self.manager.bindings.save("next", "key:113")
            self.manager.bindings.learn("next")
        self.sample_keys()
        with patch("bindings.os.replace", side_effect=PermissionError("read only")):
            self.sample_keys("key:114")
        with self.manager.lock:
            state = self.manager.status()
            self.assertIsNone(state["learning"])
            self.assertIn("read only", state["note"])
        self.assertEqual(Bindings(self.path).keys["next"], "key:113")
        self.sample_keys()
        self.assertEqual(self.sample_keys("key:113"), 1)

    def test_serial_exception_does_not_break_browser_navigation(self):
        class Broken:
            def write(self, _data):
                raise serial.SerialException("USB disconnected")
            def close(self):
                pass
        with self.manager.lock:
            self.manager.usb = Broken()
        self.assertEqual(self.sample_keys("key:39"), 1)
        with self.manager.lock:
            self.assertIsNone(self.manager.usb)
            self.assertIn("USB disconnected", self.manager.usb_error)
        self.sample_keys()
        self.assertEqual(self.sample_keys("key:39"), 2)

    def test_short_serial_write_finishes_frame_or_disconnects(self):
        class ShortWriter:
            def __init__(self):
                self.sent = bytearray()
            def write(self, data):
                count = len(data) if self.sent else 3
                self.sent.extend(data[:count])
                return count
            def close(self):
                pass
        port = ShortWriter()
        with self.manager.lock:
            self.manager.usb = port
            self.manager.step("prev")
            if self.manager.usb is None:
                self.assertTrue(self.manager.usb_error)
            else:
                self.assertEqual(port.sent, b"NAV1|PREV\n")

    def test_board_reports_are_async_matched_to_the_correct_tick_and_expire(self):
        port = DuplexPort()
        m = self.manager
        with patch("manager.port_list", return_value=[{"port":"TEST"}]), patch(
                "manager.serial.Serial", return_value=port) as factory, m.lock:
            m.set_port("TEST")
            self.assertEqual(factory.call_args.kwargs["timeout"], 0)
            self.assertEqual(m.status()["board_state"], "waiting")
        def frame(elapsed, fuel):
            return f"REPLAY4|523|{elapsed}|0|{fuel},81.2,93.7,2,?,?,?,?,?,?,?,?,?,?,?,?|99,2,4200,6800,7200,90,140,139,3,3,?,13.4|0,1,64,YOU,1,0.2,0,0,140,139".encode()
        self.publish(frame(30,16.94))
        self.publish(frame(30.1,16.80))
        with m.lock:
            m.step("next")
            port.incoming.extend(b"boot log\nRACEINFO|1.1.0-pit|2|REPLAY|1|")
        time.sleep(.12)
        with m.lock:
            self.assertIsNone(m.status()["board"])
            port.incoming.extend(b"2|30.000|93.7|81.2|16.94\r\n")
        deadline = time.monotonic()+1
        while time.monotonic() < deadline:
            with m.lock:
                if m.board is not None: break
            time.sleep(.02)
        with m.lock:
            result = m.status()
            self.assertEqual(result["board_state"], "online")
            self.assertTrue(result["board_match"])
            self.assertEqual(result["board"]["page"], 2)
            self.assertEqual(result["board"]["game_time"], 30)
            self.assertEqual(result["game_time"], 30.1)
            self.assertLess(result["board_reply_age_ms"], 1000)
            lines = port.sent.splitlines()
            self.assertEqual(lines.count(b"RACEINFO?"),1)
            self.assertIn(b"NAV1|NEXT",lines)
            self.assertIn(frame(30.1,16.80),lines)
            m.board_at -= 4
            self.assertEqual(m.status()["board_state"], "timeout")
            self.assertIsNone(m.status()["board"])
            m.disconnect()
            self.assertEqual(m.status()["board_state"], "disconnected")
            self.assertIsNone(m.status()["board_reply_age_ms"])
            self.assertTrue(port.closed)

    def test_board_report_converts_missing_values_and_rejects_malformed_logs(self):
        sample = board_report(b"RACEINFO|1.1.0-pit|1|LIVE|0|-1|0.000|nan|nan|nan\r")
        self.assertIsNone(sample["oil_c"])
        self.assertIsNone(sample["water_c"])
        self.assertIsNone(sample["fuel_l"])
        for line in (b"RACEINFO?", b"bootloader", b"RACEINFO|v|2|LIVE|0|0|nan|91|82|13",
                     b"RACEINFO|v|4|LIVE|0|0|0|91|82|13", b"RACEINFO|v|2|LIVE|0|0|0|inf|82|13"):
            self.assertIsNone(board_report(line))


if __name__ == "__main__":
    unittest.main()
