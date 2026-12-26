"""Two persistent bindings and rising-edge input handling."""
import json
import os
from pathlib import Path
import re
import time
import uuid

DEFAULTS = {"prev": "key:37", "next": "key:39"}
JOY = re.compile(r"joy:[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}:([0-9]{1,3})\Z")


def valid_token(token):
    if token is None:
        return True
    if not isinstance(token, str):
        return False
    key = re.fullmatch(r"key:(\d{1,3})", token)
    joy = JOY.fullmatch(token)
    return bool(key and 8 <= int(key[1]) <= 254 or joy and int(joy[1]) < 128)


class Bindings:
    def __init__(self, path):
        self.path = Path(path)
        self.keys = DEFAULTS.copy()
        if self.path.is_file():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
                pair = {k: data[k] for k in DEFAULTS}
                if all(valid_token(v) for v in pair.values()) and (
                        pair["prev"] is None or pair["prev"] != pair["next"]):
                    self.keys = pair
            except (OSError, ValueError, KeyError, TypeError):
                pass
        self.learning = None
        self.expires = 0
        self.baseline = True
        self.down = set()
        self.devices = set()
        self.message = ""

    def save(self, direction, token):
        pair = {**self.keys, direction: token}
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + "." + uuid.uuid4().hex + ".tmp")
        try:
            tmp.write_text(json.dumps(pair, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)
        finally:
            tmp.unlink(missing_ok=True)
        self.keys = pair

    def learn(self, direction):
        if direction not in DEFAULTS:
            raise ValueError("请选择上一页或下一页")
        self.learning = direction
        self.expires = time.monotonic() + 15
        self.baseline = True
        self.message = "松开已按住的键，再按一次要绑定的按键或方向盘按钮。"

    def cancel(self, message=""):
        self.learning = None
        self.baseline = True
        self.message = message

    def clear(self, direction):
        if direction not in DEFAULTS:
            raise ValueError("无效方向")
        self.save(direction, None)
        self.cancel("已清除绑定。")

    def update(self, pressed, devices):
        added_devices = set(devices) - self.devices
        self.devices = set(devices)
        rising = pressed - self.down
        self.down = set(pressed)
        if self.learning and time.monotonic() >= self.expires:
            self.cancel("学习已超时，可重新绑定。")
        if self.baseline:
            self.baseline = False
            return []
        rising = {k for k in rising if not k.startswith('joy:') or k.split(':')[1] not in added_devices}
        if self.learning:
            if "key:27" in rising:
                self.cancel("已取消绑定。")
            elif len(rising) == 1:
                token = next(iter(rising))
                other = "next" if self.learning == "prev" else "prev"
                if token == self.keys[other]:
                    self.message = "这个按钮已用于另一个方向，请换一个。"
                elif valid_token(token):
                    self.save(self.learning, token)
                    self.cancel("绑定已保存。")
            elif rising:
                self.message = "检测到多个按钮，请松开后只按一个。"
            return []
        return [k for k, v in self.keys.items() if v in rising]
