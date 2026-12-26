# -*- coding: utf-8 -*-
"""Windows 打印队列 RAW 直发（ctypes 调用 winspool）
用于把已构造好的打印字节原样送到 USB 打印机端口（不经过驱动渲染）。
"""
import ctypes
import ctypes.wintypes as wt


class DOC_INFO_1(ctypes.Structure):
    _fields_ = [
        ("pDocName", wt.LPWSTR),
        ("pOutputFile", wt.LPWSTR),
        ("pDatatype", wt.LPWSTR),
    ]


_winspool = ctypes.WinDLL("winspool.drv", use_last_error=True)

_winspool.OpenPrinterW.argtypes = [wt.LPWSTR, ctypes.POINTER(wt.HANDLE), ctypes.c_void_p]
_winspool.OpenPrinterW.restype = wt.BOOL
_winspool.StartDocPrinterW.argtypes = [wt.HANDLE, wt.DWORD, ctypes.POINTER(DOC_INFO_1)]
_winspool.StartDocPrinterW.restype = wt.DWORD
_winspool.StartPagePrinter.argtypes = [wt.HANDLE]
_winspool.StartPagePrinter.restype = wt.BOOL
_winspool.WritePrinter.argtypes = [wt.HANDLE, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD)]
_winspool.WritePrinter.restype = wt.BOOL
_winspool.EndPagePrinter.argtypes = [wt.HANDLE]
_winspool.EndPagePrinter.restype = wt.BOOL
_winspool.EndDocPrinter.argtypes = [wt.HANDLE]
_winspool.EndDocPrinter.restype = wt.BOOL
_winspool.ClosePrinter.argtypes = [wt.HANDLE]
_winspool.ClosePrinter.restype = wt.BOOL


def raw_print(printer_name: str, data: bytes, doc_name: str = "HPRT RAW Job") -> bool:
    """把 data 以 RAW 方式写入指定打印机队列（驱动不参与，字节原样到达端口）"""
    h = wt.HANDLE()
    if not _winspool.OpenPrinterW(printer_name, ctypes.byref(h), None):
        raise OSError(ctypes.get_last_error(), f"OpenPrinter failed for {printer_name!r}")

    di = DOC_INFO_1(doc_name, None, "RAW")
    if not _winspool.StartDocPrinterW(h, 1, ctypes.byref(di)):
        err = ctypes.get_last_error()
        _winspool.ClosePrinter(h)
        raise OSError(err, "StartDocPrinter failed")

    if not _winspool.StartPagePrinter(h):
        err = ctypes.get_last_error()
        _winspool.EndDocPrinter(h)
        _winspool.ClosePrinter(h)
        raise OSError(err, "StartPagePrinter failed")

    try:
        buf = ctypes.create_string_buffer(data, len(data))
        written = wt.DWORD(0)
        if not _winspool.WritePrinter(h, buf, len(data), ctypes.byref(written)):
            raise OSError(ctypes.get_last_error(), "WritePrinter failed")
        if written.value != len(data):
            raise OSError(0, f"partial write: {written.value}/{len(data)}")
        return True
    finally:
        _winspool.EndPagePrinter(h)
        _winspool.EndDocPrinter(h)
        _winspool.ClosePrinter(h)
