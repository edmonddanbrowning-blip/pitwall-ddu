"""Read Windows wheel/button-box buttons and explicitly requested keyboard keys."""
import ctypes as ct
from ctypes import wintypes as wt
import sys
import time
import uuid


# Avoid keyboard aliases (such as VK_SHIFT plus VK_LSHIFT) during learning.
# Mouse buttons and undefined VK values are deliberately outside this set.
LEARN_KEYS = (
    8, 9, 13, 19, 20, 27, 32, *range(33, 41), 44, 45, 46,
    *range(48, 58), *range(65, 91), 91, 92, 93, *range(96, 112),
    *range(112, 136), 144, 145, *range(160, 166), *range(186, 193),
    *range(219, 224), 226,
)
_KEYS = frozenset(LEARN_KEYS)
_CALL = getattr(ct, "WINFUNCTYPE", ct.CFUNCTYPE)
_DWORD = ct.c_uint32
_HR = ct.c_int32
_PTR = ct.c_void_p


class _Guid(ct.Structure):
    _fields_ = [("data1", _DWORD), ("data2", ct.c_uint16), ("data3", ct.c_uint16),
                ("data4", ct.c_uint8 * 8)]

    @classmethod
    def parse(cls, text):
        return cls.from_buffer_copy(uuid.UUID(text).bytes_le)

    def __str__(self):
        return str(uuid.UUID(bytes_le=bytes(self)))


class _Instance(ct.Structure):
    _fields_ = [("size", _DWORD), ("instance", _Guid), ("product", _Guid),
                ("type", _DWORD), ("instance_name", ct.c_wchar * 260),
                ("product_name", ct.c_wchar * 260), ("ff_driver", _Guid),
                ("usage_page", ct.c_uint16), ("usage", ct.c_uint16)]


class _ObjectFormat(ct.Structure):
    _fields_ = [("guid", ct.POINTER(_Guid)), ("offset", _DWORD),
                ("type", _DWORD), ("flags", _DWORD)]


class _DataFormat(ct.Structure):
    _fields_ = [("size", _DWORD), ("object_size", _DWORD), ("flags", _DWORD),
                ("data_size", _DWORD), ("object_count", _DWORD),
                ("objects", ct.POINTER(_ObjectFormat))]


# Microsoft dinput.h: IID_IDirectInput8W, GUID_Button and DIDATAFORMAT.
_IID_INPUT8W = _Guid.parse("bf798031-483a-4da2-aa99-5d64ed369700")
_BUTTON = _Guid.parse("a36d02f0-c9f3-11cf-bfc7-444553540000")
_BUTTON_COUNT = 128
_BUTTON_OBJECTS = (_ObjectFormat * _BUTTON_COUNT)(
    *(_ObjectFormat(ct.pointer(_BUTTON), i, 0x8000000C | (i << 8), 0)
      for i in range(_BUTTON_COUNT))
)
_FORMAT = _DataFormat(ct.sizeof(_DataFormat), ct.sizeof(_ObjectFormat), 1,
                      _BUTTON_COUNT, _BUTTON_COUNT, _BUTTON_OBJECTS)
_ENUM_CALLBACK = _CALL(ct.c_int32, ct.POINTER(_Instance), _PTR)
_UNPLUGGED = ct.c_int32(0x80040209).value
_LOST = ct.c_int32(0x8007001E).value
_NOT_ACQUIRED = ct.c_int32(0x8007000C).value


def _api(dll, name, result, args):
    func = getattr(dll, name)
    func.restype, func.argtypes = result, args
    return func


def _method(ptr, slot, result, *args):
    vtable = ct.cast(ptr, ct.POINTER(ct.POINTER(_PTR))).contents
    return _CALL(result, _PTR, *args)(vtable[slot])


def _release(ptr):
    _method(ptr, 2, _DWORD)(ptr)


def _check(hr, operation):
    if hr < 0:
        raise OSError(f"{operation} failed (HRESULT 0x{hr & 0xffffffff:08x})")


def key_name(vk):
    """Get the layout-dependent Windows key name, without reading key state."""
    special = {19: "Pause", 44: "Print Screen", 108: "Numpad Separator"}
    if vk in special:
        return special[vk]
    if vk not in _KEYS:
        return f"VK {vk}"
    if sys.platform == "win32":
        user = ct.windll.user32
        scan = user.MapVirtualKeyW(vk, 4)  # MAPVK_VK_TO_VSC_EX
        parameter = (scan & 0xff) << 16
        # Some layouts return a numpad scan code for navigation keys even
        # with MAPVK_VK_TO_VSC_EX. GetKeyNameText needs the extended bit.
        if scan >> 8 == 0xe0 or 33 <= vk <= 40 or vk in (45, 46, 144):
            parameter |= 1 << 24
        buffer = ct.create_unicode_buffer(80)
        if scan and user.GetKeyNameTextW(parameter, buffer, len(buffer)):
            return buffer.value
    if 48 <= vk <= 57 or 65 <= vk <= 90:
        return chr(vk)
    if 112 <= vk <= 135:
        return f"F{vk - 111}"
    return f"VK {vk}"


class _Controller:
    def __init__(self, interface, guid, window):
        self.ptr = _PTR()
        create = _method(interface, 3, _HR, ct.POINTER(_Guid), ct.POINTER(_PTR), _PTR)
        _check(create(interface, ct.byref(guid), ct.byref(self.ptr), None), "CreateDevice")
        try:
            # IDirectInputDevice8W slots from dinput.h.
            set_format = _method(self.ptr, 11, _HR, ct.POINTER(_DataFormat))
            _check(set_format(self.ptr, ct.byref(_FORMAT)), "SetDataFormat")
            cooperative = _method(self.ptr, 13, _HR, wt.HWND, _DWORD)
            _check(cooperative(self.ptr, window, 0x0A), "SetCooperativeLevel")
            self.acquire = _method(self.ptr, 7, _HR)
            self.update = _method(self.ptr, 25, _HR)
            self.get_state = _method(self.ptr, 9, _HR, _DWORD, _PTR)
            self.data = (ct.c_ubyte * _BUTTON_COUNT)()
            self.acquire(self.ptr)
        except BaseException:
            _release(self.ptr)
            raise

    def buttons(self):
        result = self.update(self.ptr)
        if result >= 0:
            result = self.get_state(self.ptr, _BUTTON_COUNT, self.data)
        if result in (_LOST, _NOT_ACQUIRED):
            # Access can be temporarily lost during display or application changes.
            result = self.acquire(self.ptr)
            if result >= 0:
                result = self.update(self.ptr)
            if result >= 0:
                result = self.get_state(self.ptr, _BUTTON_COUNT, self.data)
        if result == _UNPLUGGED:
            return None
        if result < 0:
            return NotImplemented  # Temporarily unavailable; baseline when acquired again.
        return [i for i, value in enumerate(self.data) if value & 0x80]

    def close(self):
        _method(self.ptr, 8, _HR)(self.ptr)  # Unacquire
        _release(self.ptr)


class InputDevices:
    """Create, poll and close on the same thread. Key codes are integer VKs."""
    def __init__(self):
        if sys.platform != "win32":
            raise OSError("Windows is required for DirectInput")
        self._user = ct.WinDLL("user32")
        self._ole = ct.WinDLL("ole32")
        self._di = ct.WinDLL("dinput8")
        self._input = _PTR()
        self._window = None
        self._com_initialized = False
        self._controllers = {}
        self._names = {}
        self._next_refresh = 0.0
        self._key_state = _api(self._user, "GetAsyncKeyState", ct.c_short, [ct.c_int])
        self._peek = _api(self._user, "PeekMessageW", wt.BOOL,
                          [ct.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT])
        self._dispatch = _api(self._user, "DispatchMessageW", ct.c_ssize_t, [ct.POINTER(wt.MSG)])
        self._destroy = _api(self._user, "DestroyWindow", wt.BOOL, [wt.HWND])
        try:
            initialize = _api(self._ole, "CoInitializeEx", _HR, [_PTR, _DWORD])
            hr = initialize(None, 0)  # COINIT_MULTITHREADED
            if hr < 0 and hr != ct.c_int32(0x80010106).value:  # already STA
                _check(hr, "CoInitializeEx")
            self._com_initialized = hr >= 0
            module = _api(ct.windll.kernel32, "GetModuleHandleW", _PTR, [ct.c_wchar_p])(None)
            make_window = _api(self._user, "CreateWindowExW", wt.HWND, [
                _DWORD, ct.c_wchar_p, ct.c_wchar_p, _DWORD, ct.c_int, ct.c_int,
                ct.c_int, ct.c_int, wt.HWND, _PTR, _PTR, _PTR,
            ])
            # A non-visible top-level window owned by this polling thread supplies
            # the HWND for background, nonexclusive cooperation with the game.
            self._window = make_window(0, "STATIC", "Race Display Input", 0x80000000,
                                       0, 0, 1, 1, None, None, module, None)
            if not self._window:
                raise ct.WinError()
            make_input = _api(self._di, "DirectInput8Create", _HR,
                              [_PTR, _DWORD, ct.POINTER(_Guid), ct.POINTER(_PTR), _PTR])
            _check(make_input(module, 0x800, ct.byref(_IID_INPUT8W), ct.byref(self._input), None),
                   "DirectInput8Create")
        except BaseException:
            self.close()
            raise

    def _refresh(self):
        found = {}

        @_ENUM_CALLBACK
        def visit(info, _context):
            instance = info.contents
            found[str(instance.instance)] = instance.instance_name or instance.product_name
            return 1  # DIENUM_CONTINUE

        enum = _method(self._input, 4, _HR, _DWORD, _ENUM_CALLBACK, _PTR, _DWORD)
        if enum(self._input, 4, visit, None, 1) < 0:  # GAMECTRL, ATTACHEDONLY
            return
        for guid in self._controllers.keys() - found.keys():
            self._controllers.pop(guid).close()
        for guid in found.keys() - self._controllers.keys():
            try:
                self._controllers[guid] = _Controller(self._input, _Guid.parse(guid), self._window)
            except OSError:
                # Hotplug and another app's exclusive device access can race enumeration.
                continue
        self._names = found

    def poll(self, key_codes):
        if not self._input:
            raise RuntimeError("InputDevices has been closed")
        message = wt.MSG()
        while self._peek(ct.byref(message), self._window, 0, 0, 1):
            self._dispatch(ct.byref(message))
        now = time.monotonic()
        if now >= self._next_refresh:
            self._refresh()
            self._next_refresh = now + 1.0
        pressed = {f"key:{vk}" for vk in key_codes
                   if vk in _KEYS and self._key_state(vk) & 0x8000}
        disconnected = []
        available = {}
        for guid, controller in self._controllers.items():
            buttons = controller.buttons()
            if buttons is None:
                disconnected.append(guid)
            elif buttons is not NotImplemented:
                available[guid] = self._names[guid]
                pressed.update(f"joy:{guid}:{button}" for button in buttons)
        for guid in disconnected:
            self._controllers.pop(guid).close()
            self._names.pop(guid, None)
            self._next_refresh = 0
        return pressed, available

    def close(self):
        for controller in self._controllers.values():
            controller.close()
        self._controllers.clear()
        self._names.clear()
        if self._input:
            _release(self._input)
            self._input = _PTR()
        if self._window:
            self._destroy(self._window)
            self._window = None
        if self._com_initialized:
            self._ole.CoUninitialize()
            self._com_initialized = False
