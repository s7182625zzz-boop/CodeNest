"""Window-bound system confirmation and single-ownership clipboard timeout."""
import ctypes as ct
import time
import uuid
from contextlib import contextmanager

ptr, long, ref = ct.c_void_p, ct.c_long, ct.byref
com = ct.WinDLL("combase")
user = ct.WinDLL("user32")
user.GetClipboardSequenceNumber.restype = ct.c_uint32
com.WindowsCreateString.argtypes = (ct.c_wchar_p, ct.c_uint32, ct.POINTER(ptr))
com.WindowsDeleteString.argtypes = (ptr,)
com.RoGetActivationFactory.argtypes = (ptr, ptr, ct.POINTER(ptr))


def check(result):
    if result < 0:
        raise OSError("Windows Runtime 0x%08x" % (result & 0xffffffff))


def guid(value):
    return ct.create_string_buffer(uuid.UUID(value).bytes_le, 16)


def method(obj, index, *args):
    # Index is the ABI slot after the IUnknown and IInspectable methods.
    if not obj.value:
        raise OSError("系统接口不可用")
    table = ct.cast(obj, ct.POINTER(ct.POINTER(ptr))).contents
    return ct.WINFUNCTYPE(long, ptr, *args)(table[index])


def release(obj):
    if obj.value:
        method(obj, 2)(obj)
        obj.value = None


@contextmanager
def hstring(text):
    handle = ptr()
    check(com.WindowsCreateString(text, len(text.encode("utf-16-le")) // 2, ref(handle)))
    try:
        yield handle
    finally:
        com.WindowsDeleteString(handle)


class WindowsHello:
    """Poll on the same STA as the owner window. Never accept an indeterminate result."""
    def __init__(self):
        self.operation, self.info = ptr(), ptr()

    @staticmethod
    def factory():
        iid = guid("39e050c3-4e74-441a-8dc0-b81104df949c")
        factory = ptr()
        with hstring("Windows.Security.Credentials.UI.UserConsentVerifier") as name:
            check(com.RoGetActivationFactory(name, iid, ref(factory)))
        return factory

    def begin(self, hwnd, reason):
        if self.operation.value:
            raise RuntimeError("正在等待验证")
        factory = self.factory()
        try:
            with hstring("号屿 · " + reason) as text:
                async_result = guid("fd596ffd-2318-558f-9dbe-d21df43764a5")
                request = method(factory, 6, ptr, ptr, ptr, ptr)
                check(request(factory, hwnd, text, async_result, ref(self.operation)))
            async_info = guid("00000036-0000-0000-c000-000000000046")
            check(method(self.operation, 0, ptr, ptr)(self.operation, async_info, ref(self.info)))
            self.deadline = time.monotonic() + 100
        except Exception:
            self.close()
            raise
        finally:
            release(factory)

    def result(self):
        status = long(-1)
        check(method(self.info, 7, ptr)(self.info, ref(status)))
        if status.value == 0:
            if time.monotonic() < self.deadline:
                return None
            method(self.info, 9)(self.info)
            return False
        if status.value != 1:
            return False
        # Only UserConsentVerificationResult.Verified is success.
        value = long(-1)
        check(method(self.operation, 8, ptr)(self.operation, ref(value)))
        return value.value == 0

    def close(self):
        release(self.info)
        release(self.operation)


class PrivateClipboard:
    def __init__(self):
        self.sequence = 0
        self.expiry = 0

    def copy(self, value):
        from System.IO import MemoryStream
        from System.Windows.Forms import DataObject, Clipboard, TextDataFormat
        if not value or len(value) > 300:
            raise ValueError("无可复制的内容")
        item = DataObject()
        item.SetText(value, TextDataFormat.UnicodeText)
        for setting in ("CanIncludeInClipboardHistory", "CanUploadToCloudClipboard",
                        "ExcludeClipboardContentFromMonitorProcessing"):
            item.SetData(setting, False, MemoryStream(bytes(4)))
        Clipboard.SetDataObject(item, True, 5, 50)
        self.sequence = user.GetClipboardSequenceNumber()
        self.expiry = time.monotonic() + 30

    def clear_if_due(self, force=False):
        if not self.sequence or (not force and time.monotonic() < self.expiry):
            return
        if user.GetClipboardSequenceNumber() != self.sequence:
            self.sequence = 0
            return
        if not user.OpenClipboard(None):
            return
        try:
            # Check twice, including under the clipboard lock, to preserve newer copies.
            if user.GetClipboardSequenceNumber() != self.sequence or user.EmptyClipboard():
                self.sequence = 0
        finally:
            user.CloseClipboard()

