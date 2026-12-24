"""Small white Win32 client used only by the opt-in Windows integration tests."""

import ctypes as ct
from ctypes import wintypes as wt

from sniptiles.win32 import _create, bind, init_dpi, user


def main():
    init_dpi()
    # WS_EX_NOACTIVATE, WS_POPUP | WS_VISIBLE | SS_WHITERECT.
    hwnd = _create(
        0x08000000,
        "STATIC",
        "SnipTiles fixture",
        0x90000006,
        20,
        20,
        360,
        180,
        None,
        None,
        None,
        None,
    )
    if not hwnd:
        raise ct.WinError(ct.get_last_error())
    get = bind(user, "GetMessageW", wt.BOOL, wt.LPMSG, wt.HWND, wt.UINT, wt.UINT)
    dispatch = bind(user, "DispatchMessageW", ct.c_ssize_t, wt.LPMSG)
    timer = bind(user, "SetTimer", wt.WPARAM, wt.HWND, wt.WPARAM, wt.UINT, wt.LPVOID)
    timer(hwnd, 1, 90000, None)
    update = bind(user, "UpdateWindow", wt.BOOL, wt.HWND)
    update(hwnd)
    print(hwnd, flush=True)
    msg = wt.MSG()
    while get(ct.byref(msg), None, 0, 0) > 0:
        if (
            msg.message == 0x0113 and msg.hWnd == hwnd and msg.wParam == 1
        ):  # Exit after 90 seconds even if the parent went away.
            return
        dispatch(ct.byref(msg))


if __name__ == "__main__":
    main()
