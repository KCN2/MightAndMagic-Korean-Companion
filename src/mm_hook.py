"""
mm_hook.py - DOSBox Memory Hook Engine for Might & Magic 1-3
Connects to DOSBox process, reads real-mode DOS conventional RAM and EGA/VGA VRAM.
"""

import ctypes
from ctypes import wintypes

PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_VM_OPERATION = 0x0008
PROCESS_QUERY_INFORMATION = 0x0400

kernel32 = ctypes.windll.kernel32
user32 = ctypes.windll.user32


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class MEMORY_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", wintypes.LPVOID),
        ("AllocationBase", wintypes.LPVOID),
        ("AllocationProtect", wintypes.DWORD),
        ("RegionSize", ctypes.c_size_t),
        ("State", wintypes.DWORD),
        ("Protect", wintypes.DWORD),
        ("Type", wintypes.DWORD),
    ]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD),
        ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD),
        ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD),
        ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD),
        ("pcPriClassBase", ctypes.c_long),
        ("dwFlags", wintypes.DWORD),
        ("szExeFile", ctypes.c_wchar * 260),
    ]


# Explicit 64-bit-safe Win32 signatures
kernel32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
kernel32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE

kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE

kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
kernel32.CloseHandle.restype = wintypes.BOOL

kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
kernel32.GetExitCodeProcess.restype = wintypes.BOOL

kernel32.VirtualQueryEx.argtypes = [
    wintypes.HANDLE,
    wintypes.LPCVOID,
    ctypes.POINTER(MEMORY_BASIC_INFORMATION),
    ctypes.c_size_t,
]
kernel32.VirtualQueryEx.restype = ctypes.c_size_t

kernel32.ReadProcessMemory.argtypes = [
    wintypes.HANDLE,
    wintypes.LPCVOID,
    wintypes.LPVOID,
    ctypes.c_size_t,
    ctypes.POINTER(ctypes.c_size_t),
]
kernel32.ReadProcessMemory.restype = wintypes.BOOL

kernel32.WriteProcessMemory.argtypes = [
    wintypes.HANDLE,
    wintypes.LPVOID,
    wintypes.LPCVOID,
    ctypes.c_size_t,
    ctypes.POINTER(ctypes.c_size_t),
]
kernel32.WriteProcessMemory.restype = wintypes.BOOL


GAME_ANCHORS = {
    "mm1": b"NO SPELL POINTS\x00SPELL FAILED\x00",
    "mm2": b"P-Prot Q-Quick\x00",
    "mm3": b"007%s is not",
}


class DOSBoxHook:
    def __init__(self):
        self.pid = None
        self.handle = None
        self.dos_base = None
        self.hwnd = None

    def find_dosbox_pids(self):
        """List all running PIDs whose process name starts with 'dosbox'."""
        snap = kernel32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
        if not snap or snap == ctypes.c_void_p(-1).value:
            return []
        pids = []
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(entry)
            ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                if entry.szExeFile.lower().startswith("dosbox"):
                    pids.append(int(entry.th32ProcessID))
                ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            kernel32.CloseHandle(snap)
        return pids

    def find_dosbox_pid(self):
        """PID of first running DOSBox process, or None."""
        pids = self.find_dosbox_pids()
        return pids[0] if pids else None

    def find_dosbox_hwnd(self):
        """Visible top-level window of the current DOSBox PID."""
        if not self.pid:
            return None
        titled = []

        def enum_cb(hwnd, lparam):
            if not user32.IsWindowVisible(hwnd):
                return True
            window_pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(window_pid))
            if int(window_pid.value) != int(self.pid):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            crect = RECT()
            area = 0
            if user32.GetClientRect(hwnd, ctypes.byref(crect)):
                w = max(0, crect.right - crect.left)
                h = max(0, crect.bottom - crect.top)
                area = w * h
            titled.append((hwnd, buf.value, area))
            return True

        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wintypes.HWND, wintypes.LPARAM)
        user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
        if not titled:
            return None
        large = [item for item in titled if item[2] >= 10000]
        pool = large or titled
        pool.sort(key=lambda item: ("DOSBox" in item[1], item[2]), reverse=True)
        return pool[0][0]

    def get_client_rect_on_screen(self):
        """Return (x, y, width, height) of DOSBox game rendering client area."""
        if not self.hwnd or not user32.IsWindow(self.hwnd):
            return None
        crect = RECT()
        if not user32.GetClientRect(self.hwnd, ctypes.byref(crect)):
            return None
        pt = POINT(crect.left, crect.top)
        user32.ClientToScreen(self.hwnd, ctypes.byref(pt))
        w = crect.right - crect.left
        h = crect.bottom - crect.top
        return (pt.x, pt.y, w, h)

    def connect(self, require_signature=False, preferred_pid=None):
        """Connect to DOSBox and resolve conventional memory base address."""
        pids = self.find_dosbox_pids()
        if not pids:
            return False

        if preferred_pid in pids:
            pids = [preferred_pid] + [p for p in pids if p != preferred_pid]

        desired_access = (
            PROCESS_VM_READ
            | PROCESS_VM_WRITE
            | PROCESS_VM_OPERATION
            | PROCESS_QUERY_INFORMATION
        )

        for pid in pids:
            self.pid = pid
            self.handle = kernel32.OpenProcess(desired_access, False, pid)
            if not self.handle:
                continue
            self.hwnd = self.find_dosbox_hwnd()
            self.dos_base = self._find_dos_base(require_signature)
            if self.dos_base is not None and self.hwnd:
                return True
            self.close()
            self.pid = None
            self.hwnd = None
            self.dos_base = None

        return False

    def _align_dos_block(self, base_val):
        """Return aligned DOS conventional base (base_val or base_val+0x20) if BIOS sig found."""
        b0 = self.read_abs(base_val + 0xFE054, 64)
        if b0 and b"DOSBox" in b0:
            return base_val
        b1 = self.read_abs(base_val + 0xFE074, 64)
        if b1 and b"DOSBox" in b1:
            return base_val + 0x20
        return None

    def _find_dos_base(self, require_signature=False):
        """Scan process memory for the 16MB/32MB DOSBox RAM block."""
        candidates = []
        for base_val, _sz in self.iter_rw_regions(
            min_size=0x1000000, max_size=0x10000000, exclude_dos_base=False
        ):
            aligned = self._align_dos_block(base_val)
            if aligned is not None:
                return aligned
            mem = self.read_abs(base_val, 0xA0000)
            if mem:
                for pat in GAME_ANCHORS.values():
                    if pat in mem:
                        return base_val
            candidates.append(base_val)

        if candidates and not require_signature:
            return candidates[0]
        return None

    def iter_rw_regions(self, min_size=0x40000, max_size=0x1000000, exclude_dos_base=True):
        """Yield (base_addr, region_size) of committed PAGE_READWRITE regions in DOSBox."""
        if not self.handle:
            return
        mbi = MEMORY_BASIC_INFORMATION()
        addr = 0
        MEM_COMMIT = 0x1000
        PAGE_READWRITE = 0x04

        while kernel32.VirtualQueryEx(
            self.handle, ctypes.c_void_p(addr), ctypes.byref(mbi), ctypes.sizeof(mbi)
        ):
            base_val = mbi.BaseAddress or 0
            if (
                mbi.State == MEM_COMMIT
                and (mbi.Protect & 0xFF) == PAGE_READWRITE
                and min_size <= mbi.RegionSize <= max_size
            ):
                if not (exclude_dos_base and base_val == self.dos_base):
                    yield (base_val, int(mbi.RegionSize))
            addr = base_val + mbi.RegionSize
            if addr >= 0x7FFFFFFF0000:
                break

    def is_alive(self):
        if not self.handle:
            return False
        exit_code = wintypes.DWORD()
        if kernel32.GetExitCodeProcess(self.handle, ctypes.byref(exit_code)):
            return exit_code.value == 259  # STILL_ACTIVE
        return False

    def read_abs(self, abs_addr, size):
        """Read bytes from an absolute virtual address in the DOSBox process."""
        if not self.handle or abs_addr is None:
            return None
        buf = (ctypes.c_char * size)()
        bytes_read = ctypes.c_size_t()
        if kernel32.ReadProcessMemory(
            self.handle,
            ctypes.c_void_p(abs_addr),
            buf,
            size,
            ctypes.byref(bytes_read),
        ):
            return bytes(buf[: bytes_read.value])
        return None

    def read_bytes(self, dos_addr, size):
        """Read bytes from DOSBox conventional/emulated memory (dos_base + dos_addr)."""
        if not self.handle or self.dos_base is None:
            return None
        return self.read_abs(self.dos_base + dos_addr, size)

    def write_bytes(self, dos_addr, data):
        """Write bytes to DOSBox conventional memory."""
        if not self.handle or self.dos_base is None:
            return False
        buf = (ctypes.c_char * len(data)).from_buffer_copy(data)
        bytes_written = ctypes.c_size_t()
        target = ctypes.c_void_p(self.dos_base + dos_addr)
        return bool(
            kernel32.WriteProcessMemory(
                self.handle, target, buf, len(data), ctypes.byref(bytes_written)
            )
        )

    def scan_conventional(self, pattern, start=0, end=0xA0000):
        """Bulk-read conventional DOS RAM and return first matching DOS offset, or None."""
        mem = self.read_bytes(start, end - start)
        if not mem:
            return None
        idx = mem.find(pattern)
        if idx == -1:
            return None
        return start + idx

    def detect_game(self):
        """Detect running Might & Magic game ('mm1', 'mm2', 'mm3') and its anchor address."""
        mem = self.read_bytes(0, 0xA0000)
        if mem:
            for game_id in ("mm1", "mm2", "mm3"):
                idx = mem.find(GAME_ANCHORS[game_id])
                if idx != -1:
                    return (game_id, idx)

        # Fallback: scan all >=16MB RW blocks in case dos_base latched onto wrong block
        for base_val, _sz in self.iter_rw_regions(
            min_size=0x1000000, max_size=0x10000000, exclude_dos_base=True
        ):
            aligned = self._align_dos_block(base_val) or base_val
            block_mem = self.read_abs(aligned, 0xA0000)
            if block_mem:
                for game_id in ("mm1", "mm2", "mm3"):
                    idx = block_mem.find(GAME_ANCHORS[game_id])
                    if idx != -1:
                        self.dos_base = aligned
                        return (game_id, idx)

        return (None, None)

    def close(self):
        if self.handle:
            kernel32.CloseHandle(self.handle)
            self.handle = None
