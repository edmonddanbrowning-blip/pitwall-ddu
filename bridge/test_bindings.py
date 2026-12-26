"""Binding and button polling regressions. No keyboard or controller input is injected."""
import ctypes
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock

from bindings import Bindings, DEFAULTS, valid_token
from win_input import InputDevices, _Controller, _BUTTON_COUNT


A = "00000001-0000-0000-0000-000000000001"
B = "00000002-0000-0000-0000-000000000002"
DEVICES = {A: "Wheel", B: "Wheel"}


class BindingTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "buttons.json"
        self.bind = Bindings(self.path)

    def test_learn_after_release_persists(self):
        key = "key:113"
        self.bind.learn("prev")
        self.bind.update({key}, DEVICES)  # This key was already held when learning started.
        self.bind.update({key}, DEVICES)
        self.assertEqual(self.bind.learning, "prev")
        self.bind.update(set(), DEVICES)
        self.assertEqual(self.bind.update({key}, DEVICES), [])
        self.assertIsNone(self.bind.learning)
        self.assertEqual(Bindings(self.path).keys, {"prev": key, "next": DEFAULTS["next"]})

    def test_duplicate_and_cancel_leave_old_binding(self):
        self.bind.learn("prev")
        self.bind.update(set(), DEVICES)
        self.bind.update({DEFAULTS["next"]}, DEVICES)
        self.assertEqual(self.bind.learning, "prev")
        self.assertEqual(self.bind.keys, DEFAULTS)
        self.assertFalse(self.path.exists())
        self.bind.update({"key:27"}, DEVICES)
        self.assertIsNone(self.bind.learning)
        self.assertEqual(self.bind.keys, DEFAULTS)

    def test_only_one_step_until_release(self):
        key = DEFAULTS["next"]
        self.bind.update(set(), {})
        self.assertEqual(self.bind.update({key}, {}), ["next"])
        for _ in range(15):
            self.assertEqual(self.bind.update({key}, {}), [])
        self.bind.update(set(), {})
        self.assertEqual(self.bind.update({key}, {}), ["next"])

    def test_hotplug_with_button_held_and_identical_device_names(self):
        token = f"joy:{A}:100"
        self.bind.save("next", token)
        self.bind.update(set(), {B: "Wheel"})
        self.assertEqual(self.bind.update({token}, DEVICES), [])
        self.assertEqual(self.bind.update({token}, DEVICES), [])
        self.bind.update(set(), DEVICES)
        self.assertEqual(self.bind.update({f"joy:{B}:100"}, DEVICES), [])
        self.assertEqual(self.bind.update({token}, DEVICES), ["next"])
        self.bind.update(set(), {B: "Wheel"})
        self.assertEqual(self.bind.update({token}, DEVICES), [])  # Reattached while still held.

    def test_high_button_indices_and_instance_guids(self):
        self.assertTrue(valid_token(f"joy:{B}:127"))
        self.assertFalse(valid_token(f"joy:{B}:128"))
        self.bind.learn("prev")
        self.bind.update(set(), DEVICES)
        self.bind.update({f"joy:{A}:127"}, DEVICES)
        self.bind.learn("next")
        self.bind.update(set(), DEVICES)
        self.bind.update({f"joy:{B}:127"}, DEVICES)
        reopened = Bindings(self.path)
        reopened.update(set(), DEVICES)
        self.assertEqual(reopened.update({f"joy:{A}:127"}, DEVICES), ["prev"])
        self.assertEqual(reopened.update({f"joy:{B}:127"}, DEVICES), ["next"])


class InputTests(unittest.TestCase):
    def test_directinput_bytes_to_binding_tokens_and_scoped_key_reads(self):
        def controller(indices):
            # Exercise the same 128-byte read path used by physical DirectInput devices.
            obj = _Controller.__new__(_Controller)
            obj.ptr = None
            obj.data = (ctypes.c_ubyte * _BUTTON_COUNT)()
            obj.update = lambda _ptr: 1  # DI_NOEFFECT is normal for interrupt-driven HID devices.
            def state(_ptr, length, data):
                self.assertEqual(length, 128)
                for i in range(length):
                    data[i] = 0x80 if i in indices else 0
                return 0
            obj.get_state = state
            return obj

        inputs = InputDevices.__new__(InputDevices)
        inputs._input = 1
        inputs._window = None
        inputs._peek = lambda *_: 0
        inputs._key_state = Mock(side_effect=lambda vk: 0x8000 if vk == 37 else 0)
        inputs._controllers = {A: controller({0, 100, 127}), B: controller({100})}
        inputs._names = DEVICES.copy()
        inputs._next_refresh = float("inf")
        pressed, devices = inputs.poll([37, 39, 1])
        self.assertEqual(pressed, {"key:37", f"joy:{A}:0", f"joy:{A}:100", f"joy:{A}:127", f"joy:{B}:100"})
        self.assertEqual(devices, DEVICES)
        self.assertEqual([c.args[0] for c in inputs._key_state.call_args_list], [37, 39])
        inputs._key_state.reset_mock()
        inputs.poll([])
        inputs._key_state.assert_not_called()

    @unittest.skipUnless(sys.platform == "win32", "requires the Windows DirectInput runtime")
    def test_real_directinput_poll_without_reading_keyboard(self):
        inputs = InputDevices()
        self.addCleanup(inputs.close)
        for _ in range(2):
            pressed, devices = inputs.poll(())
            self.assertTrue(all(valid_token(t) and t.startswith("joy:") for t in pressed))
            for guid, name in devices.items():
                self.assertTrue(valid_token(f"joy:{guid}:0"))
                self.assertTrue(name)
            # Force a second enumeration without disconnecting anyone's hardware.
            inputs._next_refresh = time.monotonic()
        inputs.close()


if __name__ == "__main__":
    unittest.main()
