"""
mm1_midi.py - Real-time Windows General MIDI synthesizer for MM1 PC Speaker sound table.
Hooks MM.EXE's INT 08h sequencer state (CS:0x1874..0x1879) and 10-track note table
(CS:0x154E..0x1870) in DOSBox memory and plays exact PIT pitches via winmm.dll.
"""

import ctypes
import math
import struct
import threading
import time
import uuid

MM1_ANCHOR_TO_CS = -0x14349
MM1_SOUND_TABLE_OFF = 0x154E
MM1_SOUND_TABLE_LEN = 0x322
MM1_SEQ_STATE_OFF = 0x1874  # <HHBB>: countdown, note_ptr, is_playing, volume_off
MM1_PLAY_SOUND_OFF = 0x187A
MM1_PLAY_SOUND_SIG = b"\xfa\x8b\xdc\x8b\x47\x02"

MM2_TIMER_JUMP_SIG = b"\xe9\x94\x02\xe9\xce\x02"
MM2_TIMER_ISR_OFF = 0x168
MM2_TIMER_ISR_SIG = b"\xfb\x2e\x83\x3e\x10\x00\x00\x74\x01\xcf\x2e\xc7\x06\x10\x00\x01\x00\x2e\x80\x3e\x18\x00\x01\x75"
MM2_TIMER_HZ = 1193182.0 / 1024.0  # PIT ch0 divisor 0x0400 programmed by TIMER.DRV (~1165.217 Hz)
MM2_STACK_OFF, MM2_STACK_LEN = 0xA9CE, 0x800  # C startup (MM2.EXE CS:0040) moves the stack into DS
MM2_PLAY_SONG_RET_IP = 0x5848
MM2_SHORT_SFX_TICKS = 62  # walk beep 13 ms, bump 27 ms, song 9 up to 53 ms; the shortest melody note is 107 ms
MM2_SHORT_SFX_HOLD = 0.12  # a MIDI flute needs about this long to reach full volume

MIDI_INSTRUMENTS = [
    ("MIDI (하프시코드)", 6),
    ("MIDI (피아노)", 0),
    ("MIDI (기타)", 24),
    ("MIDI (하프)", 46),
    ("MIDI (플루트)", 73),
    ("MIDI (오르골)", 10),
    ("원본 비프", None),
    ("음소거", None),
]
MIDI_PROGRAM_MAP = dict(MIDI_INSTRUMENTS)
MIDI_MAPPER = 0xFFFFFFFF

try:
    _winmm = ctypes.windll.winmm
    _winmm.midiOutOpen.argtypes = [
        ctypes.POINTER(ctypes.c_void_p),
        ctypes.c_uint,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_uint,
    ]
    _winmm.midiOutOpen.restype = ctypes.c_uint
    _winmm.midiOutClose.argtypes = [ctypes.c_void_p]
    _winmm.midiOutClose.restype = ctypes.c_uint
    _winmm.midiOutShortMsg.argtypes = [ctypes.c_void_p, ctypes.c_uint]
    _winmm.midiOutShortMsg.restype = ctypes.c_uint
    _winmm.midiOutReset.argtypes = [ctypes.c_void_p]
    _winmm.midiOutReset.restype = ctypes.c_uint
except Exception:
    _winmm = None


def hz_to_midi(hz):
    """Convert frequency in Hz to clamped MIDI note 24..108, or None."""
    if not hz or hz <= 0:
        return None
    midi = int(round(69.0 + 12.0 * math.log2(float(hz) / 440.0)))
    return max(24, min(108, midi))


def pit_divisor_to_midi(div):
    """Convert 8253 PIT divisor (1193182 / div Hz) to clamped MIDI note 24..108, or None."""
    if not div or div <= 0:
        return None
    return hz_to_midi(1193182.0 / float(div))


def parse_mm2_timer_song(drv_bytes):
    """Parse TIMER.DRV (0x000..0x168) -> (title_score[(midi, ticks)], valid_freqs_set, valid_durs_set)."""
    if not drv_bytes or len(drv_bytes) < 0x168:
        return [], set(), set()
    durs = struct.unpack_from("<16H", drv_bytes, 0x20)
    freqs = struct.unpack_from("<48H", drv_bytes, 0x40)
    title_score = []
    p = 0
    while 0xA0 + p + 1 < len(drv_bytes):
        nb = drv_bytes[0xA0 + p]
        if nb == 0xFF:
            break
        di = drv_bytes[0xA0 + p + 1]
        idx = nb - 0x28
        if 0 <= idx < len(freqs) and 0 <= di < len(durs):
            midi = hz_to_midi(freqs[idx])
            if midi is not None:
                title_score.append((midi, durs[di]))
        p += 2
    return title_score, set(freqs), set(durs)


def parse_mm1_sound_table(table_bytes):
    """Parse CS:0x154E..0x1870 -> (song_starts_set, notes_by_off[cs_off] = (dur, div))."""
    song_starts = set()
    notes_by_off = {}
    if not table_bytes or len(table_bytes) < 20:
        return song_starts, notes_by_off
    for sid in range(10):
        ptr = struct.unpack_from("<H", table_bytes, sid * 2)[0]
        if ptr < MM1_SOUND_TABLE_OFF:
            continue
        song_starts.add(ptr)
        p = ptr - MM1_SOUND_TABLE_OFF
        while 0 <= p and p + 4 <= len(table_bytes):
            dur, div = struct.unpack_from("<HH", table_bytes, p)
            if dur == 0:
                break
            notes_by_off[MM1_SOUND_TABLE_OFF + p] = (dur, div)
            p += 4
    return song_starts, notes_by_off


class MM1MidiPlayer:
    """Real-time Windows General MIDI player driven by MM.EXE's INT 08h sequencer state."""

    def __init__(self):
        self._lock = threading.Lock()
        self._hmidi = None
        self._mode = "MIDI (하프시코드)"
        self._program = 6
        self._attached_anchor = None
        self._cs_base = None
        self._song_starts = set()
        self._notes_by_off = {}
        self._last_ptr = None
        self._last_countdown = None
        self._mm2_attached_anchor = None
        self._mm2_timer_base = None
        self._mm2_sfx_addr = None
        self._mm2_ss_lin = None
        self._mm2_title_score = []
        self._mm2_title_starts = []
        self._mm2_valid_freqs = set()
        self._mm2_valid_durs = set()
        self._mm2_seq_active = False
        self._mm2_seq_done = False
        self._mm2_seq_t0 = 0.0
        self._mm2_seq_idx = 0
        self._mm2_seq_note_on = False
        self._mm2_sfx_active = False
        self._mm2_last_sfx_hz = None
        self._mm2_last_sfx_cd = None
        self._mm2_sfx_hold_until = None  # when to release the sounding effect; None: nothing sounds
        self._active_note = None
        self._preview_jobs = []
        self._preview_root = None
        self._target = (None, None, None)  # (game_id, hook, anchor)
        self._stop_evt = threading.Event()
        self._thread = None

    def set_target(self, game_id, hook, anchor):
        """Atomically publish active game/hook/anchor for the dedicated MIDI polling thread."""
        self._target = (game_id, hook, anchor)

    def start_background_poller(self):
        """Start a dedicated 2ms high-precision daemon thread so Tk UI work never jitters MIDI rhythm."""
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_evt.clear()
        t = threading.Thread(target=self._poll_loop, name="MM-MIDI-Poller", daemon=True)
        self._thread = t
        t.start()

    def _poll_loop(self):
        while not self._stop_evt.is_set():
            game_id, hook, anchor = self._target
            if self.is_midi_mode and hook is not None and anchor is not None and game_id in ("mm1", "mm2"):
                try:
                    if hook.is_alive():
                        if game_id == "mm1":
                            self.poll(hook, anchor)
                        else:
                            self.poll_mm2(hook, anchor)
                        time.sleep(0.002)
                        continue
                except Exception:
                    pass
                self.stop_note()
                time.sleep(0.02)
            else:
                if self._active_note is not None:
                    self.stop_note()
                time.sleep(0.025)

    @property
    def is_midi_mode(self):
        return self._program is not None

    def _ensure_open(self):
        if _winmm is None or self._program is None:
            return False
        if self._hmidi is not None:
            return True
        h = ctypes.c_void_p()
        if _winmm.midiOutOpen(ctypes.byref(h), MIDI_MAPPER, None, None, 0) != 0:
            return False
        self._hmidi = h
        _winmm.midiOutShortMsg(self._hmidi, 0xC0 | ((self._program & 0x7F) << 8))
        return True

    def set_mode(self, mode_label):
        with self._lock:
            self._mode = mode_label
            self._program = MIDI_PROGRAM_MAP.get(mode_label, None)
            self._stop_note_locked()
            if self._program is None:
                self._close_device_locked()
                return
            if self._ensure_open() and _winmm is not None:
                _winmm.midiOutShortMsg(self._hmidi, 0xC0 | ((self._program & 0x7F) << 8))

    def _note_on(self, note, velocity=82):
        if note is None:
            return
        with self._lock:
            if not self._ensure_open() or _winmm is None:
                return
            if self._active_note is not None:
                self._stop_note_locked()
            msg = 0x90 | ((note & 0x7F) << 8) | ((velocity & 0x7F) << 16)
            _winmm.midiOutShortMsg(self._hmidi, msg)
            self._active_note = note

    def _stop_note_locked(self):
        if self._active_note is not None and self._hmidi is not None and _winmm is not None:
            msg = 0x80 | ((self._active_note & 0x7F) << 8)
            _winmm.midiOutShortMsg(self._hmidi, msg)
        self._active_note = None

    def stop_note(self):
        with self._lock:
            self._stop_note_locked()

    def _cancel_preview(self):
        if self._preview_root is not None:
            for jid in self._preview_jobs:
                try:
                    self._preview_root.after_cancel(jid)
                except Exception:
                    pass
        self._preview_jobs = []

    def preview(self, tk_root=None):
        """Play a short 3-note arpeggio (G4-C5-G5, MM1 Song 1) in the current MIDI instrument."""
        self._cancel_preview()
        if not self.is_midi_mode or tk_root is None:
            return
        self._preview_root = tk_root
        seq = [(0, 67), (120, None), (160, 72), (240, None), (280, 79), (520, None)]
        for delay_ms, note in seq:
            if note is None:
                jid = tk_root.after(delay_ms, self.stop_note)
            else:
                jid = tk_root.after(delay_ms, lambda n=note: self._note_on(n, 85))
            self._preview_jobs.append(jid)

    def attach(self, hook, anchor):
        if not hook or anchor is None:
            return False
        if self._attached_anchor == anchor and self._notes_by_off:
            return True
        cs_base = anchor + MM1_ANCHOR_TO_CS
        if cs_base < 0:
            return False
        sig = hook.read_bytes(cs_base + MM1_PLAY_SOUND_OFF, len(MM1_PLAY_SOUND_SIG))
        if sig != MM1_PLAY_SOUND_SIG:
            return False
        tbl = hook.read_bytes(cs_base + MM1_SOUND_TABLE_OFF, MM1_SOUND_TABLE_LEN)
        if not tbl or len(tbl) < MM1_SOUND_TABLE_LEN:
            return False
        starts, notes = parse_mm1_sound_table(tbl)
        if not notes:
            return False
        self._attached_anchor = anchor
        self._cs_base = cs_base
        self._song_starts = starts
        self._notes_by_off = notes
        self._last_ptr = None
        self._last_countdown = None
        return True

    def poll(self, hook, anchor):
        if not self.is_midi_mode or not hook or anchor is None:
            return
        if not self.attach(hook, anchor):
            return
        raw = hook.read_bytes(self._cs_base + MM1_SEQ_STATE_OFF, 6)
        if not raw or len(raw) < 6:
            return
        countdown, note_ptr, is_playing, volume_off = struct.unpack("<HHBB", raw)
        if is_playing != 1 or volume_off != 0:
            self.stop_note()
            self._last_ptr = None
            self._last_countdown = None
            return
        if countdown == 1 and note_ptr in self._song_starts and self._last_ptr is None:
            return
        if note_ptr != self._last_ptr or (
            self._last_countdown is not None and countdown > self._last_countdown
        ):
            self.stop_note()
            entry = self._notes_by_off.get(note_ptr - 4)
            if entry is not None:
                _dur, div = entry
                midi = pit_divisor_to_midi(div)
                if midi is not None:
                    self._note_on(midi, 82)
            self._last_ptr = note_ptr
        self._last_countdown = countdown

    def attach_mm2(self, hook, anchor):
        if not hook or anchor is None:
            return False
        if self._mm2_attached_anchor == anchor and self._mm2_timer_base is not None:
            sig = hook.read_bytes(self._mm2_timer_base, len(MM2_TIMER_JUMP_SIG))
            if sig == MM2_TIMER_JUMP_SIG:
                return True
        ram = hook.read_bytes(0, 0xA0000)
        if not ram or len(ram) < 0x30000:
            return False
        isr_idx = ram.find(MM2_TIMER_ISR_SIG)
        if isr_idx < MM2_TIMER_ISR_OFF:
            return False
        tbase = isr_idx - MM2_TIMER_ISR_OFF
        if ram[tbase : tbase + len(MM2_TIMER_JUMP_SIG)] != MM2_TIMER_JUMP_SIG:
            return False
        title_score, valid_freqs, valid_durs = parse_mm2_timer_song(ram[tbase : tbase + 0x168])
        if not title_score:
            return False
        starts = [0.0]
        acc = 0.0
        for _midi, ticks in title_score:
            acc += ticks / MM2_TIMER_HZ
            starts.append(acc)
        ptr6, seg6 = struct.unpack_from("<HH", ram, tbase + 6)
        sfx_addr = (seg6 * 16 + ptr6) if seg6 else None
        ss_lin = seg6 * 16 if seg6 else None
        self._mm2_attached_anchor = anchor
        self._mm2_timer_base = tbase
        self._mm2_sfx_addr = sfx_addr
        self._mm2_ss_lin = ss_lin
        self._mm2_title_score = title_score
        self._mm2_title_starts = starts
        self._mm2_valid_freqs = valid_freqs
        self._mm2_valid_durs = valid_durs
        self._mm2_seq_active = False
        self._mm2_seq_done = False
        self._mm2_seq_t0 = 0.0
        self._mm2_seq_idx = 0
        self._mm2_seq_note_on = False
        self._mm2_sfx_active = False
        self._mm2_last_sfx_hz = None
        self._mm2_last_sfx_cd = None
        return True

    def _end_mm2_sfx(self, now):
        self._mm2_sfx_active = False
        self._mm2_last_sfx_hz = None
        self._mm2_last_sfx_cd = None
        if self._mm2_sfx_hold_until is not None and now >= self._mm2_sfx_hold_until:
            self._mm2_sfx_hold_until = None
            self.stop_note()

    def poll_mm2(self, hook, anchor, now_fn=time.perf_counter):
        if not self.is_midi_mode or not hook or anchor is None:
            if self._mm2_seq_active:
                self.stop_note()
                self._mm2_seq_active = False
                self._mm2_seq_note_on = False
            return
        if not self.attach_mm2(hook, anchor):
            return

        # 1. Title music: drive the exact 99-note TIMER.DRV score on the host quartz clock
        #    so DOSBox emulation bursts never distort the 16-bar 4/4 march rhythm.
        raw = hook.read_bytes(self._mm2_timer_base + 0x1A, 6)
        if raw and len(raw) == 6:
            countdown, note_ptr, state = struct.unpack("<HHH", raw)
            if state == 1:
                now = now_fn()
                if not self._mm2_seq_active:
                    if not self._mm2_seq_done and note_ptr >= 2 and (note_ptr & 1) == 0:
                        idx = min(len(self._mm2_title_score) - 1, (note_ptr - 2) // 2)
                        midi, cur_ticks = self._mm2_title_score[idx]
                        elapsed_in_note = max(0.0, min(cur_ticks, cur_ticks - countdown)) / MM2_TIMER_HZ
                        self._mm2_seq_t0 = now - (self._mm2_title_starts[idx] + elapsed_in_note)
                        self._mm2_seq_idx = idx
                        self._mm2_seq_active = True
                        self._note_on(midi, 82)
                        self._mm2_seq_note_on = True
                    return

                elapsed = now - self._mm2_seq_t0
                idx = self._mm2_seq_idx
                n_notes = len(self._mm2_title_score)
                if idx >= n_notes:
                    self.stop_note()
                    self._mm2_seq_active = False
                    self._mm2_seq_note_on = False
                    self._mm2_seq_done = True
                    return

                n_start = self._mm2_title_starts[idx]
                n_end = self._mm2_title_starts[idx + 1]
                n_dur = n_end - n_start
                gate_end = n_end - min(0.032, n_dur * 0.18)

                if elapsed >= n_end:
                    while idx < n_notes and elapsed >= self._mm2_title_starts[idx + 1]:
                        idx += 1
                    self._mm2_seq_idx = idx
                    if idx >= n_notes:
                        self.stop_note()
                        self._mm2_seq_active = False
                        self._mm2_seq_note_on = False
                        self._mm2_seq_done = True
                        return
                    self._note_on(self._mm2_title_score[idx][0], 82)
                    self._mm2_seq_note_on = True
                elif elapsed >= gate_end and self._mm2_seq_note_on:
                    self.stop_note()
                    self._mm2_seq_note_on = False
                return

            if self._mm2_seq_active:
                self.stop_note()
                self._mm2_seq_active = False
                self._mm2_seq_note_on = False
            self._mm2_seq_done = False

        # 2. In-game 10 songs & SFX via MM2.EXE play_song() -> beep(freq, dur, 1)
        if self._mm2_sfx_addr is None or self._mm2_ss_lin is None:
            return
        cd_raw = hook.read_bytes(self._mm2_sfx_addr, 2)
        if not cd_raw or len(cd_raw) < 2:
            return
        sfx_cd = struct.unpack("<H", cd_raw)[0]
        if sfx_cd == 0:
            self._end_mm2_sfx(now_fn())
            return

        stk = hook.read_bytes(self._mm2_ss_lin + MM2_STACK_OFF, MM2_STACK_LEN)
        if not stk or len(stk) < 8:
            return
        ret_pat = struct.pack("<H", MM2_PLAY_SONG_RET_IP)
        pos = 0
        found_hz = None
        while True:
            idx = stk.find(ret_pat, pos)
            if idx < 0 or idx + 8 > len(stk):
                break
            _, freq_hz, dur_ticks, enabled = struct.unpack_from("<HHHH", stk, idx)
            if (
                enabled == 1
                and freq_hz in self._mm2_valid_freqs
                and dur_ticks in self._mm2_valid_durs
                and sfx_cd <= dur_ticks
            ):
                found_hz = freq_hz
                short = dur_ticks <= MM2_SHORT_SFX_TICKS
                break
            pos = idx + 2

        # delay() uses the same counter: a frame left over from an earlier beep must not sound when that runs low.
        started = not self._mm2_last_sfx_cd or sfx_cd > self._mm2_last_sfx_cd
        if found_hz is not None and (self._mm2_sfx_active or started):
            if (
                not self._mm2_sfx_active
                or found_hz != self._mm2_last_sfx_hz
                or started
            ):
                midi = hz_to_midi(found_hz)
                if midi is not None:
                    # A 13 ms 65 Hz click is audible on the PC speaker but not as a MIDI note.
                    self._note_on(midi + 24 if short and midi < 60 else midi, 82)
                self._mm2_sfx_hold_until = now_fn() + MM2_SHORT_SFX_HOLD if short else 0.0
                self._mm2_sfx_active = True
                self._mm2_last_sfx_hz = found_hz
        else:
            self._end_mm2_sfx(now_fn())
        self._mm2_last_sfx_cd = sfx_cd

    def _close_device_locked(self):
        if self._hmidi is not None and _winmm is not None:
            try:
                _winmm.midiOutReset(self._hmidi)
                _winmm.midiOutClose(self._hmidi)
            except Exception:
                pass
        self._hmidi = None
        self._active_note = None

    def _close_device(self):
        with self._lock:
            self._close_device_locked()

    def close(self):
        self._stop_evt.set()
        self._target = (None, None, None)
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=0.3)
        self._thread = None
        self._cancel_preview()
        self.stop_note()
        self._close_device()


class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", ctypes.c_ulong),
        ("Data2", ctypes.c_ushort),
        ("Data3", ctypes.c_ushort),
        ("Data4", ctypes.c_ubyte * 8),
    ]


def _make_guid(s):
    g = _GUID()
    ctypes.memmove(ctypes.byref(g), uuid.UUID(s).bytes_le, 16)
    return g


def _vcall(ptr, idx, restype, *args_and_vals):
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    argtypes = [ctypes.c_void_p] + [a for a, _ in args_and_vals]
    vals = [ptr] + [v for _, v in args_and_vals]
    return ctypes.WINFUNCTYPE(restype, *argtypes)(vtbl[idx])(*vals)


def set_process_audio_mute(pid, muted):
    """Mute or unmute a running Windows process via WASAPI ISimpleAudioVolume. Returns True if applied."""
    if not pid:
        return False
    ole32 = getattr(ctypes.windll, "ole32", None)
    if ole32 is None:
        return False
    try:
        ole32.CoInitializeEx(None, 2)  # COINIT_APARTMENTTHREADED
    except Exception:
        return False

    clsid_enum = _make_guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
    iid_enum = _make_guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
    iid_mgr2 = _make_guid("{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}")
    iid_ctl2 = _make_guid("{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}")
    iid_vol = _make_guid("{87CE5498-68D6-44E5-9215-6DA47EF883D8}")

    enum = ctypes.c_void_p()
    dev = ctypes.c_void_p()
    mgr = ctypes.c_void_p()
    senum = ctypes.c_void_p()
    applied = False
    try:
        if ole32.CoCreateInstance(ctypes.byref(clsid_enum), None, 23, ctypes.byref(iid_enum), ctypes.byref(enum)) != 0 or not enum.value:
            return False
        if _vcall(enum, 4, ctypes.c_long, (ctypes.c_int, 0), (ctypes.c_int, 1), (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(dev))) != 0 or not dev.value:
            return False
        if _vcall(dev, 3, ctypes.c_long, (ctypes.POINTER(_GUID), ctypes.byref(iid_mgr2)), (ctypes.c_uint, 23), (ctypes.c_void_p, None), (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(mgr))) != 0 or not mgr.value:
            return False
        if _vcall(mgr, 5, ctypes.c_long, (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(senum))) != 0 or not senum.value:
            return False
        cnt = ctypes.c_int()
        if _vcall(senum, 3, ctypes.c_long, (ctypes.POINTER(ctypes.c_int), ctypes.byref(cnt))) != 0:
            return False
        for i in range(cnt.value):
            ctl = ctypes.c_void_p()
            ctl2 = ctypes.c_void_p()
            vol = ctypes.c_void_p()
            try:
                if _vcall(senum, 4, ctypes.c_long, (ctypes.c_int, i), (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(ctl))) != 0 or not ctl.value:
                    continue
                if _vcall(ctl, 0, ctypes.c_long, (ctypes.POINTER(_GUID), ctypes.byref(iid_ctl2)), (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(ctl2))) != 0 or not ctl2.value:
                    continue
                spid = ctypes.c_ulong()
                if _vcall(ctl2, 14, ctypes.c_long, (ctypes.POINTER(ctypes.c_ulong), ctypes.byref(spid))) == 0 and spid.value == pid:
                    if _vcall(ctl, 0, ctypes.c_long, (ctypes.POINTER(_GUID), ctypes.byref(iid_vol)), (ctypes.POINTER(ctypes.c_void_p), ctypes.byref(vol))) == 0 and vol.value:
                        if _vcall(vol, 5, ctypes.c_long, (ctypes.c_int, 1 if muted else 0), (ctypes.c_void_p, None)) == 0:
                            applied = True
            finally:
                for p in (vol, ctl2, ctl):
                    if p.value:
                        _vcall(p, 2, ctypes.c_ulong)
        return applied
    except Exception:
        return applied
    finally:
        for p in (senum, mgr, dev, enum):
            if p.value:
                _vcall(p, 2, ctypes.c_ulong)
