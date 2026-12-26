"""Windows desktop manager for race telemetry, physical controls and USB."""
import argparse
from collections import deque
from contextlib import suppress
import ctypes
import json
import math
import os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import secrets
import subprocess
from threading import Event, RLock, Thread
import time
import urllib.request
import webbrowser

import serial
from serial.tools import list_ports
from telemetry import WAIT, display_text, downconvert_v4, downconvert_v5, send_live
from bindings import Bindings
from circuit_cache import map_for_frame
from win_input import InputDevices, LEARN_KEYS, key_name

ROOT = Path(__file__).resolve().parents[1]
PORT = 47685
URL = f"http://127.0.0.1:{PORT}"
BOARD_QUERY_INTERVAL = 1.0
BOARD_REPLY_TIMEOUT = 3.0
DRIVE_FIRMWARE = "2.1.0-pitwall"
V6_FIRMWARE = frozenset(("1.9.0-drive20", DRIVE_FIRMWARE))
THREE_PANELS = frozenset(("1.7.0-drive", "1.8.0-drive20")) | V6_FIRMWARE
V5_FIRMWARE = THREE_PANELS | {"1.6.0-drive"}
TWENTY_CARS = frozenset(("1.7.0-grid20", "1.8.0-drive20")) | V6_FIRMWARE
SOURCES = ("live", "sample", "pit")
FIRST_ROW = {prefix + version: offset for prefix in (b"RACE", b"REPLAY")
             for version, offset in ((b"3", 5), (b"4", 6), (b"5", 7), (b"6", 7))}


def board_report(line):
    """Decode a complete status line emitted after the board's UI update."""
    prefix = b"RACEINFO|"
    start = line.find(prefix)
    if start < 0:
        return None
    fields = line[start + len(prefix):].decode("ascii", errors="replace").strip().split("|")
    if len(fields) != 9: return None
    firmware, page, source, count, state, session_time, *sensors = fields
    try:
        page, count, state = int(page), int(count), int(state)
        session_time = float(session_time)
        values = [float(s) for s in sensors]
    except ValueError:
        return None
    if (not firmware or len(firmware) > 31 or not firmware.isascii() or not firmware.isprintable()
            or page not in range(3 if firmware in THREE_PANELS else 4)
            or count not in range(21 if firmware in TWENTY_CARS else 9) or state not in range(-1, 4)
            or source not in ("LIVE","REPLAY","DEMO","WAIT") or not math.isfinite(session_time)
            or session_time < 0 or any(math.isinf(v) for v in values)):
        return None
    oil, water, fuel = [None if math.isnan(v) else v for v in values]
    return dict(firmware=firmware, page=page, source=source, count=count,
                pit_state=state, game_time=session_time, oil_c=oil, water_c=water, fuel_l=fuel)


def board_matches_sent(board, sent, now):
    """Compare the physical reply with the host packet from the same session tick."""
    for timestamp, packet in reversed(sent):
        if now-timestamp > BOARD_REPLY_TIMEOUT:
            break
        fields = packet.split(b"|")
        first_row = FIRST_ROW.get(fields[0])
        if first_row is None or len(fields) < first_row:
            continue
        try:
            if abs(float(fields[2])-board["game_time"]) > 0.00051:
                continue
            fuel, water, oil, state = fields[4].split(b",")[:4]
            actual_state = -1 if state == b"?" else int(state)
            for raw, key, tol in ((oil, "oil_c", .051), (water, "water_c", .051), (fuel, "fuel_l", .0051)):
                value = board[key]
                if raw == b"?":
                    if value is not None: return False
                elif value is None or abs(float(raw)-value) > tol:
                    return False
        except ValueError:
            return None
        source = "REPLAY" if fields[0].startswith(b"REPLAY") else "LIVE"
        return board["source"] == source and board["count"] == len(fields)-first_row and board["pit_state"] == actual_state
    return None


def port_list():
    return [{"port": p.device, "name": p.description} for p in list_ports.comports()]


def load_replay(path):
    """Validate bundled replay framing once and include one final sample interval."""
    frames = []
    for line in path.read_bytes().splitlines():
        at, packet = line.split(b"\t", 1)
        at = float(at)
        if (not math.isfinite(at) or at < 0 or (frames and at <= frames[-1][0])
                or len(packet) > 3072 or not packet.isascii()
                or not packet.startswith((b"REPLAY4|", b"REPLAY5|", b"REPLAY6|"))):
            raise ValueError("实录格式无效，请检查 " + path.name)
        parts = packet.split(b"|")
        if len(parts) < FIRST_ROW[parts[0]] or not 0 <= float(parts[2]) <= 1e8:
            raise ValueError("实录数据无效，请检查 " + path.name)
        if parts[0] in (b"REPLAY5", b"REPLAY6") and parts[6].count(b",") != (11 if parts[0]==b"REPLAY6" else 10):
            raise ValueError("驾驶数据不完整，请检查 " + path.name)
        frames.append((at, packet))
    if not frames:
        raise ValueError("实录文件为空，请检查 " + path.name)
    step = frames[-1][0] - frames[-2][0] if len(frames) >= 2 else .05
    return frames, frames[-1][0] + step


class Manager:
    def __init__(self, config, source="live"):
        self.lock = RLock()
        self.bindings = Bindings(config)
        self.epoch = secrets.token_hex(10)
        self.nav = 0
        self.last_action = ""
        self.devices = {}
        self.input_error = self.usb_error = self.source_error = ""
        self.usb = None
        self.sent_map = 0
        self.board = None
        self.board_at = self.link_at = 0.0
        self.board_match = None
        # Keep a little over the full response timeout at the 20 Hz live rate.
        self.board_sent = deque(maxlen=80)
        self.packet, self.packet_at = WAIT, 0
        self.frames = 0
        self.mode = None
        self.stop = Event()
        self.source_stop = Event()
        self.input_thread = Thread(target=self.watch_inputs, daemon=True)
        self.input_thread.start()
        self.set_source(source)

    def board_protocol(self, now):
        """Trust only a fresh RACEINFO for this open port, even with no UI polling."""
        if self.usb is None:
            return None
        if self.board is not None and now - self.board_at >= BOARD_REPLY_TIMEOUT:
            self.board = self.board_match = None
            self.sent_map = 0
        if self.board and self.board["firmware"] in V6_FIRMWARE:
            return 6
        return 5 if self.board and self.board["firmware"] in V5_FIRMWARE else 4

    def write(self, packet):
        if self.usb is None:
            return
        # Downgrade only the serial copy. Keep the full packet for /frame.
        protocol = self.board_protocol(time.monotonic())
        if protocol == 4:
            packet = downconvert_v4(packet)
        elif protocol == 5:
            packet = downconvert_v5(packet)
        prefix = b""
        if protocol >= 5 and (packet == WAIT or packet.partition(b"|")[0] in FIRST_ROW):
            track_id, lines = map_for_frame(packet)
            if track_id != self.sent_map:
                prefix = lines or b"MAP1|0|0|0|\n"
                self.sent_map = track_id
        try:
            remaining = memoryview(prefix + packet+b"\n")
            while remaining:
                written = self.usb.write(remaining)
                if not written:
                    raise serial.SerialTimeoutException("串口写入超时")
                remaining = remaining[written:]
            if packet.partition(b"|")[0] in FIRST_ROW:
                self.board_sent.append((time.monotonic(), packet))
            elif packet == WAIT:
                self.board_sent.clear()
                self.board_match = None
        except (serial.SerialException, OSError) as e:
            self.disconnect()
            self.usb_error = f"USB 写入中断，请重新连接。{e}"

    def disconnect(self):
        if self.usb:
            with suppress(OSError, serial.SerialException):
                self.usb.close()
            self.usb = None
        self.board = self.board_match = None
        self.board_at = self.link_at = 0.0
        self.sent_map = 0
        self.board_sent.clear()

    def set_port(self, name):
        if not name:
            self.disconnect()
            self.usb_error = ""
            return
        if name not in {p["port"] for p in port_list()}:
            raise ValueError("该串口已离线，请刷新串口列表")
        if self.usb and self.usb.port == name:
            return
        new = serial.Serial(port=None, baudrate=115200, timeout=0, write_timeout=0.25)
        new.port, new.dtr, new.rts = name, False, False
        new.open()
        self.disconnect()
        self.usb, self.usb_error = new, ""
        self.link_at = time.monotonic()
        self.write(b"")  # End any partial line left by a previous disconnection.
        self.write(self.frame()[0])
        Thread(target=self.watch_board, args=(new,), daemon=True).start()

    def watch_board(self, port):
        pending = bytearray()
        next_query = 0.0
        while not self.stop.is_set():
            with self.lock:
                if self.usb is not port: return
                now = time.monotonic()
                self.board_protocol(now)
                if now >= next_query:
                    self.write(b"RACEINFO?")
                    if self.sent_map:
                        self.write(b"RACEMAP?")
                    if self.usb is not port: return
                    next_query = now + BOARD_QUERY_INTERVAL
                try:
                    size = min(port.in_waiting, 4096)
                    if size: pending.extend(port.read(size))
                except (OSError, serial.SerialException) as e:
                    self.disconnect()
                    self.usb_error = f"USB 读取中断，请重新连接。{e}"
                    return
                while b"\n" in pending:
                    line, _, tail = pending.partition(b"\n")
                    pending = tail
                    if line.startswith(b"RACEMAP|") and self.sent_map:
                        fields = line.split(b"|")
                        if fields[1:3] != [str(self.sent_map).encode(), b"256"]:
                            self.sent_map = 0  # Retry once on the next frame.
                    report = board_report(line)
                    if report is not None:
                        self.board, self.board_at = report, now
                        self.board_match = board_matches_sent(report, self.board_sent, now)
                if len(pending) > 512:
                    del pending[:-512]
            self.stop.wait(.08)

    def step(self, direction):
        if direction not in ("prev", "next"):
            raise ValueError("无效的翻页方向")
        self.nav += 1 if direction == "next" else -1
        self.last_action = time.strftime("%H:%M:%S") + ("　下一页" if direction == "next" else "　上一页")
        self.write(b"NAV1|NEXT" if direction == "next" else b"NAV1|PREV")

    def watch_inputs(self):
        while not self.stop.is_set():
            try:
                devices = InputDevices()
                try:
                    while not self.stop.is_set():
                        with self.lock:
                            keys = LEARN_KEYS if self.bindings.learning else [
                                int(v[4:]) for v in self.bindings.keys.values() if v and v.startswith("key:")]
                            pressed, self.devices = devices.poll(keys)
                            self.input_error = ""
                            try:
                                for direction in self.bindings.update(pressed, self.devices):
                                    self.step(direction)
                            except OSError as e:
                                self.bindings.cancel(f"无法保存绑定。{e}")
                        self.stop.wait(0.012)
                finally:
                    devices.close()
            except Exception as e:
                with self.lock:
                    self.input_error = f"输入设备读取失败。{e}"
                    self.bindings.baseline = True
                self.stop.wait(1)

    def set_source(self, mode):
        if mode not in SOURCES:
            raise ValueError("未知遥测来源")
        with self.lock:
            if mode == self.mode and not self.source_error:
                return
            self.source_stop.set()
            stop = self.source_stop = Event()
            self.mode, self.packet, self.packet_at, self.frames = mode, WAIT, 0, 0
            self.board_match = None
            self.board_sent.clear()
            self.source_error = ""
            self.write(WAIT)
        def publish(packet):
            with self.lock:
                if stop.is_set(): return
                self.packet, self.packet_at = packet, time.monotonic()
                if packet != WAIT: self.frames += 1
                self.write(packet)
        def run():
            try:
                if mode == "live":
                    send_live(publish, stop_event=stop, version=6)
                else:
                    filename = "spa-pit.race" if mode == "pit" else "spa-recording.race"
                    frames, duration = load_replay(ROOT/"desktop"/filename)
                    while not stop.is_set():
                        start = time.monotonic()
                        for at, packet in frames:
                            if stop.wait(max(0, start+at-time.monotonic())): return
                            publish(packet)
                        if stop.wait(max(0, start+duration-time.monotonic())): return
            except Exception as e:
                with self.lock:
                    if not stop.is_set():
                        self.packet, self.source_error = WAIT, str(e) or type(e).__name__
                        self.write(WAIT)
        Thread(target=run, daemon=True).start()

    def frame(self):
        age = time.monotonic()-self.packet_at
        return (self.packet if age <= 2 else WAIT), age

    def status(self):
        frame, age = self.frame()
        def device_name(guid):
            name = self.devices.get(guid)
            if not name: return "离线设备 "+guid[:8]
            if list(self.devices.values()).count(name) > 1:
                return name+" ["+guid[:8]+"]"
            return name
        def describe(token):
            if not token: return "未绑定"
            if token.startswith("key:"): return "键盘 · "+key_name(int(token[4:]))
            _, guid, index = token.split(':')
            return f"{device_name(guid)} · 按钮 {int(index)+1}"
        active = frame != WAIT
        sample_time = float(frame.split(b"|", 3)[2]) if active else None
        now = time.monotonic()
        protocol = self.board_protocol(now)
        reply_age = round((now-self.board_at)*1000) if self.board is not None else None
        if self.usb is None:
            board_state = "disconnected"
        elif now-(self.board_at or self.link_at) >= BOARD_REPLY_TIMEOUT:
            board_state = "timeout"
        else:
            board_state = "online" if self.board is not None else "waiting"
        feed = "REPLAY" if frame.startswith(b"REPLAY") else "LIVE" if active else "WAIT"
        return dict(mode=self.mode, active=active, feed=feed, age_ms=round(age*1000) if active else None,
                    game_time=sample_time, frames=self.frames, devices=[device_name(guid) for guid in self.devices],
                    board_state=board_state, board_reply_age_ms=reply_age, board_protocol=protocol,
                    board=self.board if board_state=="online" else None,
                    board_match=self.board_match if board_state=="online" and active else None,
                    keys={k:describe(v) for k,v in self.bindings.keys.items()},
                    learning=self.bindings.learning, note=self.bindings.message, action=self.last_action,
                    port=self.usb.port if self.usb else "", input_error=self.input_error,
                    usb_error=self.usb_error, source_error=self.source_error)

    def close(self):
        self.stop.set()
        self.source_stop.set()
        self.input_thread.join(timeout=1)
        with self.lock:
            self.disconnect()


def handler_for(manager, token):
    ui = (ROOT/"bridge"/"manager.html").read_text(encoding="utf-8").replace("{{TOKEN}}", token).encode()
    display = (ROOT/"RaceDisplay.html").read_bytes()
    team_logo = (ROOT/"assets"/"pitwall.svg").read_bytes()

    class Handler(BaseHTTPRequestHandler):
        def respond(self, data, mime, status=200, headers=None):
            self.send_response(status)
            self.send_header("Content-Type", mime)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            for k, v in (headers or {}).items(): self.send_header(k, v)
            self.end_headers()
            with suppress(BrokenPipeError, ConnectionResetError):
                self.wfile.write(data)

        def json(self, obj, status=200):
            # External device names and SDK/OS error messages can also reach the UI.
            payload = display_text(json.dumps(obj, ensure_ascii=False), "模拟器")
            self.respond(payload.encode(), "application/json; charset=utf-8", status)

        def allowed(self):
            return self.headers.get("Host") == f"127.0.0.1:{self.server.server_port}"

        def do_GET(self):
            if not self.allowed(): return self.send_error(403)
            if self.path == "/manage": return self.respond(ui, "text/html; charset=utf-8")
            if self.path == "/team-logo.svg": return self.respond(team_logo, "image/svg+xml")
            if self.path == "/": return self.respond(display, "text/html; charset=utf-8")
            if self.path == "/ports": return self.json(port_list())
            with manager.lock:
                if self.path == "/status":
                    data = manager.status()
                elif self.path in ("/frame", "/map-packets"):
                    packet, _ = manager.frame()
                    map_id, chunks = map_for_frame(packet)
                    headers = {"X-Race-Nav-Session":manager.epoch, "X-Race-Nav-Count":str(manager.nav),
                               "X-Race-Map-Id":str(map_id), "X-Race-Map-Revision":str(map_id)}
                    if self.path == "/map-packets":
                        packet = chunks
                else: return self.send_error(404)
            if self.path == "/status": return self.json(data)
            self.respond(packet, "text/plain", headers=headers)

        def do_POST(self):
            if self.path != "/action": return self.send_error(404)
            if not self.allowed() or not secrets.compare_digest(self.headers.get("X-Race-Token",""), token):
                return self.send_error(403)
            try:
                size = int(self.headers.get("Content-Length","0"))
                if not 0 < size <= 512: raise ValueError("指令长度无效")
                obj = json.loads(self.rfile.read(size))
                cmd, value = obj["action"], obj.get("value")
                with manager.lock:
                    if cmd == "learn": manager.bindings.learn(value)
                    elif cmd == "clear": manager.bindings.clear(value)
                    elif cmd == "cancel": manager.bindings.cancel("已取消绑定。")
                    elif cmd == "step": manager.step(value)
                    elif cmd == "port": manager.set_port(value)
                    elif cmd == "source": manager.set_source(value)
                    elif cmd == "quit": Thread(target=self.server.shutdown, daemon=True).start()
                    else: raise ValueError("未知指令")
                    result = manager.status()
            except (ValueError, KeyError, TypeError, OSError, serial.SerialException) as e:
                return self.json({"error":str(e)}, 400)
            self.json(result)

        def log_message(self, *args): pass
    return Handler


def open_manager():
    for env, binary in (("ProgramFiles(x86)", "Microsoft/Edge/Application/msedge.exe"),
                        ("ProgramFiles","Google/Chrome/Application/chrome.exe")):
        browser = Path(os.environ.get(env,""))/binary
        if browser.is_file():
            subprocess.Popen([str(browser), "--app="+URL+"/manage", "--window-size=980,820"])
            return
    webbrowser.open(URL+"/manage")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--source", choices=SOURCES, default="live",
                        help="Initial data source for this run only (default: live)")
    parser.add_argument("--config", type=Path,
                        default=Path(os.environ["LOCALAPPDATA"])/"SpaRaceDisplay"/"buttons.json")
    args = parser.parse_args()
    try:
        server = ThreadingHTTPServer(("127.0.0.1",PORT), BaseHTTPRequestHandler)
    except OSError:
        with urllib.request.urlopen(URL+"/manage",timeout=1) as result:
            if b"Pitwall Manager" not in result.read(): raise
        if not args.no_open: open_manager()
        return
    with server:
        manager = Manager(args.config, args.source)
        try:
            server.RequestHandlerClass = handler_for(manager, secrets.token_hex(24))
            if not args.no_open: open_manager()
            server.serve_forever(poll_interval=0.2)
        finally:
            manager.close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
    except Exception as error:
        ctypes.windll.user32.MessageBoxW(0,display_text(error, "模拟器"),"Pitwall Manager · 驾驶版",0x10)
        raise SystemExit(1) from None
