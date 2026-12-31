"""Keeps Windows from saving power on this program, which made speech 3 to 4 times slower."""

import ctypes
import sys


def set_full_speed(on: bool) -> None:
    """Forbid Windows to save power on this program, or let Windows decide again.

    Raises ``OSError`` if Windows refuses. Does nothing on other systems.
    """
    if sys.platform != "win32":
        return

    class PowerThrottling(ctypes.Structure):  # PROCESS_POWER_THROTTLING_STATE
        _fields_ = [(name, ctypes.c_ulong) for name in ("version", "control", "state")]

    # Control 1 with state 0: execution speed throttling is off. Control 0: Windows decides.
    state = PowerThrottling(1, 1 if on else 0, 0)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    process = ctypes.c_void_p(kernel.GetCurrentProcess())
    size = ctypes.sizeof(state)
    if not kernel.SetProcessInformation(process, 4, ctypes.byref(state), size):
        raise OSError(f"Windows refused full speed: error {ctypes.get_last_error()}")
