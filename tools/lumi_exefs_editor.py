#!/usr/bin/env python3
"""
Luminescent Diamond ExeFS Editor

Edits starter Pokemon and shiny odds directly in already-built
.ips patch files -- no cmake rebuild required.

Usage:
    python3 lumi_exefs_editor.py
    python3 lumi_exefs_editor.py /path/to/release/atmosphere
"""

import struct
import os
import sys
import tkinter as tk
from tkinter import filedialog, ttk, messagebox
from typing import Optional, Dict, Tuple, List

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

IPS_BUILD_ID = "94CEAE325C205C4B9D6F7235552F28FD"
IPS_FILENAME = f"{IPS_BUILD_ID}.ips"
NSO_HEADER_LEN = 0x100
NSO_MAIN_LOAD_ADDR = 0x00000000
IPS_HEADER_MAGIC = b"IPS32"
IPS_EOF_MAGIC = b"EEOF"

# Shiny roll addresses — mov instructions in dead code after the shiny branch.
# See patches/shiny.slpatch. The editor patches the immediates directly.
SHINY_BASE_ROLLS_ADDR  = 0x020521d4  # mov w8, #base_rolls
SHINY_CHARM_BONUS_ADDR = 0x020521d8  # mov w8, #charm_bonus

# Starter address sets — all patched via IPS (main NSO, applied after decompression)
# Demo scene display (briefcase models): mov w8, #NNN
_DEMO_ADDRESSES: Dict[int, int] = {
    0: 0x01AD0BF8,
    1: 0x01AD0C28,
    2: 0x01AD0C5C,
}

# PlayerWork::get_defaultPokeNo — internal mov instructions (player's starter)
# Slot → slot's own MonsNo (direct mapping)
_PLAYER_ADDRESSES: Dict[int, int] = {
    0: 0x02CF1498,  # mov w0, #STARTER_0_ID
    1: 0x02CF1524,  # mov w8, #STARTER_1_ID
    2: 0x02CF1528,  # mov w9, #STARTER_2_ID
}

# PlayerWork::get_rivalPokeNo — internal mov instructions (rival's starter)
# Player picks slot S → rival gets (S+1) % 3
# So slot 0 maps to starter[1], slot 1→starter[2], slot 2→starter[0]
_RIVAL_ADDRESSES: Dict[int, int] = {
    0: 0x02CF1818,  # player picks 0 → rival gets slot 1 → mov w0, #STARTER_1_ID
    1: 0x02CF18A4,  # player picks 1 → rival gets slot 2 → mov w8, #STARTER_2_ID
    2: 0x02CF18A8,  # player picks 2 → rival gets slot 0 → mov w8, #STARTER_0_ID
}

# Address sets to read from (source of truth for current values)
# Player addresses are the primary source; demo is only for display
STARTER_ADDRESSES = _PLAYER_ADDRESSES

# MOVZ encoding: bits [31:23] = 110100101, bits [22:21] = hw, bit [20:5] = imm16, bits [4:0] = Rd
MOVZ_BASE = 0x52800000       # MOVZ with hw=0, imm16=0, Rd=0
MOVZ_MASK = 0xFFE00000       # Mask for opcode + hw fields (bits 31:21)


# ---------------------------------------------------------------------------
# ARM64 helpers
# ---------------------------------------------------------------------------

def encode_movz(imm16: int, rd: int = 8) -> int:
    """Encode MOVZ Wd, #imm16. Rd defaults to 8 (w8) for backward compat."""
    if imm16 < 0 or imm16 > 0xFFFF:
        raise ValueError(f"Immediate {imm16} out of range (0-65535)")
    return MOVZ_BASE | (imm16 << 5) | (rd & 0x1F)


def decode_movz_imm(instr: int) -> int:
    return (instr >> 5) & 0xFFFF


def is_movz(instr: int) -> bool:
    """Check if instruction is any MOVZ with hw=0 (any destination register)."""
    return (instr & MOVZ_MASK) == MOVZ_BASE


# ---------------------------------------------------------------------------
# IPS format helpers
# ---------------------------------------------------------------------------

def _ips_offset(vaddr: int, load_addr: int) -> int:
    return vaddr - load_addr + NSO_HEADER_LEN


def _find_ips_record(data: bytes, target_offset: int) -> Optional[Tuple[int, int, bytes]]:
    pos = 0
    while pos < len(data):
        if pos + 5 <= len(data) and data[pos:pos + 5] == IPS_HEADER_MAGIC:
            pos += 5
            continue
        if pos + 4 <= len(data) and data[pos:pos + 4] == IPS_EOF_MAGIC:
            break
        if pos + 6 > len(data):
            break
        rec_off = struct.unpack(">I", data[pos:pos + 4])[0]
        rec_len = struct.unpack(">H", data[pos + 4:pos + 6])[0]
        pos += 6
        if rec_len == 0:
            continue
        if pos + rec_len > len(data):
            break
        if rec_off <= target_offset < rec_off + rec_len:
            return (pos - 6, pos + (target_offset - rec_off), data[pos:pos + rec_len])
        pos += rec_len
    return None


def read_current_starters(ips_data: bytes) -> Optional[Tuple[int, int, int]]:
    """Read starter MonsNo values from the IPS file (player starter function)."""
    values = []
    for slot in range(3):
        target = _ips_offset(STARTER_ADDRESSES[slot], NSO_MAIN_LOAD_ADDR)
        result = _find_ips_record(ips_data, target)
        if result is None:
            return None
        pos = result[1]
        if pos + 4 > len(ips_data):
            return None
        raw = struct.unpack("<I", ips_data[pos:pos + 4])[0]
        if not is_movz(raw):
            return None
        values.append(decode_movz_imm(raw))
    return tuple(values)  # type: ignore


def _write_address(ips_data: bytearray, addr: int, new_value: int, rd: int = 8) -> bool:
    """Write a single mov w#, #NNN instruction at the given virtual address
    in the IPS file. If no record covers the address, a new 4-byte record
    is inserted with the given value and default destination register."""
    target = _ips_offset(addr, NSO_MAIN_LOAD_ADDR)
    result = _find_ips_record(bytes(ips_data), target)

    if result is None:
        # Record doesn't exist — insert a new one before EOF
        return _insert_ips_record(ips_data, target, encode_movz(new_value, rd))

    pos = result[1]
    if pos + 4 > len(ips_data):
        return False
    raw = struct.unpack("<I", ips_data[pos:pos + 4])[0]
    if not is_movz(raw):
        return False
    rd = raw & 0x1F  # preserve original destination register (w0, w8, w9, etc.)
    ips_data[pos:pos + 4] = struct.pack("<I", encode_movz(new_value, rd))
    return True


def _insert_ips_record(ips_data: bytearray, target_offset: int, value: int) -> bool:
    """Insert a new 4-byte IPS record at target_offset with the given value.
    Returns True on success."""
    # Find EOF position
    eof_pos = ips_data.find(IPS_EOF_MAGIC)
    if eof_pos < 0:
        return False

    # Build the new record: [offset:4][length:2][data:4]
    record = struct.pack(">IH", target_offset, 4) + struct.pack("<I", value)

    # Insert before EOF
    ips_data[eof_pos:eof_pos] = record
    return True


def write_all_starters(ips_data: bytearray, starters: Tuple[int, int, int]) -> bool:
    """Write starter IDs to ALL address sets: demo scene, player function, rival function."""
    # Demo scene display (briefcase models)
    for s in range(3):
        if not _write_address(ips_data, _DEMO_ADDRESSES[s], starters[s]):
            return False
    # Player starter function
    for s in range(3):
        if not _write_address(ips_data, _PLAYER_ADDRESSES[s], starters[s]):
            return False
    # Rival starter function (shifted: player picks s → rival gets (s+1)%3)
    for s in range(3):
        rival_slot = (s + 1) % 3
        if not _write_address(ips_data, _RIVAL_ADDRESSES[s], starters[rival_slot]):
            return False
    return True


def read_current_shiny_rolls(ips_data: bytes) -> Tuple[int, int]:
    """Read shiny roll values from the IPS file (mov instructions in main NSO).
    Returns defaults (8, 2) if records don't exist yet."""
    defaults = (8, 2)
    addrs = [SHINY_BASE_ROLLS_ADDR, SHINY_CHARM_BONUS_ADDR]
    values = []
    for i, addr in enumerate(addrs):
        target = _ips_offset(addr, NSO_MAIN_LOAD_ADDR)
        result = _find_ips_record(ips_data, target)
        if result is None:
            values.append(defaults[i])
            continue
        pos = result[1]
        if pos + 4 > len(ips_data):
            values.append(defaults[i])
            continue
        raw = struct.unpack("<I", ips_data[pos:pos + 4])[0]
        if not is_movz(raw):
            values.append(defaults[i])
            continue
        values.append(decode_movz_imm(raw))
    return (values[0], values[1])


def write_shiny_rolls_to_ips(ips_data: bytearray, base_rolls: int, charm_bonus: int) -> bool:
    """Write shiny roll values to IPS file (mov instructions in main NSO)."""
    if not _write_address(ips_data, SHINY_BASE_ROLLS_ADDR, base_rolls):
        return False
    if not _write_address(ips_data, SHINY_CHARM_BONUS_ADDR, charm_bonus):
        return False
    return True


# ---------------------------------------------------------------------------
# GUI Application
# ---------------------------------------------------------------------------

STARTER_TOOLTIPS = [
    "Slot 0 (left position)\nReplaces Turtwig / Grass starter",
    "Slot 1 (middle position)\nReplaces Chimchar / Fire starter",
    "Slot 2 (right position)\nReplaces Piplup / Water starter",
]

SHINY_ROLLS_TOOLTIP = "Number of shiny tries per encounter.\nTotal (base + charm bonus) must be <= 255."
SHINY_BONUS_TOOLTIP = "Extra rolls added when Shiny Charm is in bag.\nTotal (base + charm bonus) must be <= 255."


class ToolTip:
    """Hover tooltip for tkinter widgets."""

    def __init__(self, widget: tk.Widget, text: str):
        self.widget = widget
        self.text = text
        self.tip_window: Optional[tk.Toplevel] = None
        widget.bind("<Enter>", self._show)
        widget.bind("<Leave>", self._hide)

    def _show(self, event=None):
        if self.tip_window:
            return
        x = self.widget.winfo_rootx() + 20
        y = self.widget.winfo_rooty() + self.widget.winfo_height() + 4
        self.tip_window = tw = tk.Toplevel(self.widget)
        tw.wm_overrideredirect(True)
        tw.wm_geometry(f"+{x}+{y}")
        label = tk.Label(tw, text=self.text, justify="left",
                         background="#45475a", foreground="#cdd6f4",
                         relief="solid", borderwidth=1,
                         font=("Segoe UI", 9), padx=6, pady=4)
        label.pack()

    def _hide(self, event=None):
        if self.tip_window:
            self.tip_window.destroy()
            self.tip_window = None


class ExefsEditorApp:
    def __init__(self, initial_dir: Optional[str] = None):
        self.root = tk.Tk()
        self.root.title("Luminescent BD - ExeFS Editor")
        self.root.geometry("560x520")
        self.root.resizable(True, True)
        self.root.minsize(520, 460)
        self.root.configure(bg="#1e1e2e")

        # State — only IPS file needed now (both starters and shiny are in it)
        self.ips_path: Optional[str] = None
        self.ips_data: Optional[bytearray] = None
        self.original_starters: Optional[Tuple[int, int, int]] = None
        self.current_starters: Tuple[int, int, int] = (186, 186, 186)
        self.original_shiny_rolls: Optional[Tuple[int, int]] = None
        self.current_shiny_rolls: Tuple[int, int] = (8, 2)

        self.style = ttk.Style()
        self.style.theme_use("clam")
        self._configure_styles()
        self._build_ui()

        # Startup: check for exefs/ folder next to the script
        if initial_dir is None:
            initial_dir = self._find_default_exefs()
        if initial_dir:
            self._auto_detect_from(initial_dir)

    def _configure_styles(self):
        bg = "#1e1e2e"
        fg = "#cdd6f4"
        accent = "#89b4fa"
        btn_bg = "#313244"
        entry_bg = "#313244"
        font_main = ("Segoe UI", 10)
        font_title = ("Segoe UI", 16, "bold")
        font_section = ("Segoe UI", 10, "bold")

        self.style.configure("TFrame", background=bg)
        self.style.configure("TLabel", background=bg, foreground=fg, font=font_main)
        self.style.configure("Title.TLabel", background=bg, foreground=accent, font=font_title)
        self.style.configure("Subtitle.TLabel", background=bg, foreground="#a6adc8", font=("Segoe UI", 9))
        self.style.configure("Section.TLabel", background=bg, foreground=accent, font=font_section)
        self.style.configure("Value.TLabel", background=bg, foreground="#f5c2e7", font=font_main)
        self.style.configure("Dim.TLabel", background=bg, foreground="#a6adc8", font=("Segoe UI", 9))
        self.style.configure("Status.TLabel", background=bg, foreground="#a6e3a1", font=("Segoe UI", 9))
        self.style.configure("Error.TLabel", background=bg, foreground="#f38ba8", font=("Segoe UI", 9))

        self.style.configure("TButton",
                             background=btn_bg, foreground=fg,
                             font=font_main, borderwidth=0, padding=(16, 6))
        self.style.map("TButton", background=[("active", "#585b70")])

        self.style.configure("Accent.TButton",
                             background=accent, foreground="#1e1e2e",
                             font=("Segoe UI", 11, "bold"), borderwidth=0, padding=(24, 10))
        self.style.map("Accent.TButton", background=[("active", "#b4d0fb")])

        self.style.configure("TEntry",
                             fieldbackground=entry_bg, foreground=fg, font=font_main)

        self.style.configure("TLabelframe", background=bg, foreground=fg, font=font_section)
        self.style.configure("TLabelframe.Label", background=bg, foreground=accent, font=font_section)

    def _build_ui(self):
        main = ttk.Frame(self.root, padding=(24, 18))
        main.pack(fill="both", expand=True)

        # Title
        ttk.Label(main, text="Luminescent BD ExeFS Editor", style="Title.TLabel").pack(anchor="w")
        ttk.Label(main,
                  text="Edit starter Pokemon and shiny odds directly in exefs patch files.",
                  style="Subtitle.TLabel").pack(anchor="w", pady=(2, 8))

        # File selection
        file_frame = ttk.Frame(main)
        file_frame.pack(fill="x", pady=(0, 8))
        self.file_label = ttk.Label(file_frame, text="No files loaded.", style="Status.TLabel")
        self.file_label.pack(side="left", padx=(0, 8))
        ttk.Button(file_frame, text="Browse...", command=self._browse_dir).pack(side="left")

        # Status
        self.status_label = ttk.Label(main, text="", style="Status.TLabel", wraplength=520)
        self.status_label.pack(fill="x", pady=(0, 8))

        ttk.Separator(main, orient="horizontal").pack(fill="x", pady=(0, 10))

        # === Starter Pokemon section ===
        starter_frame = ttk.LabelFrame(main, text="Starter Pokemon", padding=(12, 8))
        starter_frame.pack(fill="x", pady=(0, 10))

        self.starter_vars: List[tk.StringVar] = []
        self.starter_current_labels: List[ttk.Label] = []

        slot_names = ["Slot 0 (left)", "Slot 1 (middle)", "Slot 2 (right)"]

        for i, name in enumerate(slot_names):
            row = ttk.Frame(starter_frame)
            row.pack(fill="x", pady=(0, 6))

            lbl = ttk.Label(row, text=name, width=16, anchor="w")
            lbl.pack(side="left")
            ToolTip(lbl, STARTER_TOOLTIPS[i])

            ttk.Label(row, text="  Current:").pack(side="left")
            cur_lbl = ttk.Label(row, text="---", style="Value.TLabel", width=8)
            cur_lbl.pack(side="left", padx=(4, 16))
            self.starter_current_labels.append(cur_lbl)

            ttk.Label(row, text="New ID:").pack(side="left")
            var = tk.StringVar()
            self.starter_vars.append(var)
            entry = ttk.Entry(row, textvariable=var, width=8, font=("Segoe UI", 11))
            entry.pack(side="left", padx=(4, 0))
            ToolTip(entry, "Enter Pokemon ID (0-65535)")

        # === Shiny rolls section ===
        shiny_frame = ttk.LabelFrame(main, text="Shiny Odds", padding=(12, 8))
        shiny_frame.pack(fill="x", pady=(0, 10))

        # Base rolls
        row1 = ttk.Frame(shiny_frame)
        row1.pack(fill="x", pady=(0, 6))
        lbl1 = ttk.Label(row1, text="Base shiny rolls", width=16, anchor="w")
        lbl1.pack(side="left")
        ToolTip(lbl1, SHINY_ROLLS_TOOLTIP)
        ttk.Label(row1, text="  Current:").pack(side="left")
        self.shiny_rolls_label = ttk.Label(row1, text="---", style="Value.TLabel", width=8)
        self.shiny_rolls_label.pack(side="left", padx=(4, 16))
        ttk.Label(row1, text="New:").pack(side="left")
        self.shiny_rolls_var = tk.StringVar()
        entry1 = ttk.Entry(row1, textvariable=self.shiny_rolls_var, width=8, font=("Segoe UI", 11))
        entry1.pack(side="left", padx=(4, 0))
        ToolTip(entry1, SHINY_ROLLS_TOOLTIP)

        # Charm bonus
        row2 = ttk.Frame(shiny_frame)
        row2.pack(fill="x", pady=(0, 4))
        lbl2 = ttk.Label(row2, text="Shiny charm bonus", width=16, anchor="w")
        lbl2.pack(side="left")
        ToolTip(lbl2, SHINY_BONUS_TOOLTIP)
        ttk.Label(row2, text="  Current:").pack(side="left")
        self.shiny_bonus_label = ttk.Label(row2, text="---", style="Value.TLabel", width=8)
        self.shiny_bonus_label.pack(side="left", padx=(4, 16))
        ttk.Label(row2, text="New:").pack(side="left")
        self.shiny_bonus_var = tk.StringVar()
        entry2 = ttk.Entry(row2, textvariable=self.shiny_bonus_var, width=8, font=("Segoe UI", 11))
        entry2.pack(side="left", padx=(4, 0))
        ToolTip(entry2, SHINY_BONUS_TOOLTIP)

        # Buttons
        btn_frame = ttk.Frame(main)
        btn_frame.pack(fill="x", pady=(6, 8))

        self.save_btn = ttk.Button(btn_frame, text="Apply Changes", style="Accent.TButton",
                                   command=self._apply_changes)
        self.save_btn.pack(side="left")
        self.save_btn.configure(state="disabled")

        ttk.Button(btn_frame, text="Reset", command=self._reset).pack(side="left", padx=(8, 0))

        # Footer
        ttk.Separator(main, orient="horizontal").pack(fill="x", pady=(0, 8))
        ttk.Label(main,
                  text="Enter numeric values. Shiny total must be <= 255.",
                  style="Subtitle.TLabel").pack(anchor="w")

    # -----------------------------------------------------------------------
    # Data loading
    # -----------------------------------------------------------------------

    def _load_all(self, ips_path: str, _nso_path: Optional[str] = None):
        """Load the IPS file and read both starters and shiny rolls from it."""
        errors = []

        # Load IPS
        try:
            with open(ips_path, "rb") as f:
                ips_raw = f.read()
        except Exception as e:
            errors.append(f"IPS: {e}")
            ips_raw = None

        if ips_raw is not None and ips_raw.startswith(IPS_HEADER_MAGIC):
            self.ips_data = bytearray(ips_raw)
            self.ips_path = ips_path

            # Read current starters from IPS (player function values)
            ips_starters = read_current_starters(ips_raw)
            if ips_starters is not None:
                self.original_starters = ips_starters
                self.current_starters = ips_starters

            # Read shiny rolls from IPS (mov instructions in main NSO)
            ips_shiny = read_current_shiny_rolls(ips_raw)
            self.original_shiny_rolls = ips_shiny
            self.current_shiny_rolls = ips_shiny
        elif ips_raw is not None:
            errors.append("Not a valid IPS32 file.")

        # Update UI
        if self.ips_path:
            fname = os.path.basename(ips_path)
            self.file_label.configure(text=fname, style="Status.TLabel")
            self._update_display()
            msgs = []
            if self.original_starters:
                msgs.append("starters")
            msgs.append("shiny rolls")
            status = ", ".join(msgs)
            if errors:
                self._set_status(f"Loaded {status}. Warnings: {'; '.join(errors)}")
            else:
                self._set_status(f"Loaded: {status}.")
            self.save_btn.configure(state="normal")
        else:
            self._set_error("; ".join(errors) if errors else "Failed to load files.")

    def _update_display(self):
        for i in range(3):
            self.starter_current_labels[i].configure(text=f"#{self.current_starters[i]}")
        self.shiny_rolls_label.configure(text=str(self.current_shiny_rolls[0]))
        self.shiny_bonus_label.configure(text=str(self.current_shiny_rolls[1]))

    def _set_status(self, msg: str):
        self.status_label.configure(text=msg, style="Status.TLabel")

    def _set_error(self, msg: str):
        self.status_label.configure(text=msg, style="Error.TLabel")

    # -----------------------------------------------------------------------
    # Actions
    # -----------------------------------------------------------------------

    def _browse_dir(self):
        path = filedialog.askopenfilename(
            title="Select .ips patch file",
            filetypes=[("IPS Patch", "*.ips"), ("All files", "*")],
            initialfile=IPS_FILENAME,
        )
        if path:
            self._try_load_from_ips(path)

    def _find_default_exefs(self) -> Optional[str]:
            """Look for exefs/ folder next to the executable/script, containing the .ips file."""
            # Check if the script is running bundled inside a PyInstaller EXE
            if getattr(sys, 'frozen', False):
                # Path of the actual .exe file
                script_dir = os.path.dirname(os.path.abspath(sys.executable))
            else:
                # Normal python script path
                script_dir = os.path.dirname(os.path.abspath(__file__))

            exefs_dir = os.path.join(script_dir, "exefs")
            if not os.path.isdir(exefs_dir):
                return None

            # Find any .ips file
            try:
                ips_files = [f for f in os.listdir(exefs_dir) if f.endswith(".ips")]
                if not ips_files:
                    return None
                return os.path.join(exefs_dir, ips_files[0])
            except Exception:
                return None

    def _auto_detect_from(self, directory: str):
        if os.path.isfile(directory):
            self._try_load_from_ips(directory)
        else:
            for root, dirs, files in os.walk(directory):
                if IPS_FILENAME in files:
                    self._try_load_from_ips(os.path.join(root, IPS_FILENAME))
                    return
            self._set_error(f"No {IPS_FILENAME} found in {directory}")

    def _try_load_from_ips(self, ips_path: str):
        self._load_all(ips_path)

    def _apply_changes(self):
        changes = []
        errors = []

        # --- Starter changes ---
        new_starters = list(self.current_starters)
        starter_changed = False
        for i in range(3):
            val = self.starter_vars[i].get().strip()
            if not val:
                continue
            try:
                monsno = int(val)
                if monsno < 0 or monsno > 65535:
                    raise ValueError
            except ValueError:
                errors.append(f"Slot {i}: invalid Pokemon ID '{val}' (0-65535)")
                continue
            if monsno != new_starters[i]:
                new_starters[i] = monsno
                starter_changed = True

        if starter_changed:
            # Write to IPS file (all 9 addresses: demo + player + rival)
            if self.ips_data:
                modified_ips = bytearray(self.ips_data)
                if write_all_starters(modified_ips, tuple(new_starters)):
                    try:
                        with open(self.ips_path, "wb") as f:
                            f.write(modified_ips)
                        self.ips_data = modified_ips
                        self.current_starters = tuple(new_starters)
                        changes.append("starters")
                    except Exception as e:
                        errors.append(f"IPS write: {e}")
                else:
                    errors.append("Failed to write starter instructions in IPS.")
            else:
                errors.append("No IPS file loaded for starter update.")

        # --- Shiny changes ---
        shiny_changed = False
        try:
            new_base = int(self.shiny_rolls_var.get().strip())
            new_bonus = int(self.shiny_bonus_var.get().strip())
        except ValueError:
            new_base = self.current_shiny_rolls[0]
            new_bonus = self.current_shiny_rolls[1]

        if new_base != self.current_shiny_rolls[0] or new_bonus != self.current_shiny_rolls[1]:
            shiny_changed = True

        if shiny_changed and self.ips_data:
            if new_base < 0 or new_base > 255:
                errors.append(f"Base rolls {new_base} out of range (0-255)")
            elif new_bonus < 0 or new_bonus > 255:
                errors.append(f"Charm bonus {new_bonus} out of range (0-255)")
            elif new_base + new_bonus > 255:
                errors.append(
                    f"Sum of base + bonus ({new_base + new_bonus}) exceeds 255")
            elif write_shiny_rolls_to_ips(self.ips_data, new_base, new_bonus):
                try:
                    with open(self.ips_path, "wb") as f:
                        f.write(self.ips_data)
                    self.current_shiny_rolls = (new_base, new_bonus)
                    changes.append("shiny rolls")
                except Exception as e:
                    errors.append(f"IPS write: {e}")
            else:
                errors.append("Failed to write shiny roll instructions in IPS.")
        elif shiny_changed:
            errors.append("IPS file not loaded - cannot write shiny changes.")

        # --- Report ---
        self._update_display()
        for var in self.starter_vars:
            var.set("")
        self.shiny_rolls_var.set("")
        self.shiny_bonus_var.set("")

        if changes:
            self._set_status(f"Updated: {', '.join(changes)}." +
                             (f" Warnings: {'; '.join(errors)}" if errors else ""))
        elif errors:
            self._set_error(f"No changes applied. {'; '.join(errors)}")
        else:
            self._set_status("No changes to apply.")

    def _reset(self):
        if self.original_starters:
            self.current_starters = self.original_starters
        if self.original_shiny_rolls:
            self.current_shiny_rolls = self.original_shiny_rolls
        self._update_display()
        for var in self.starter_vars:
            var.set("")
        self.shiny_rolls_var.set("")
        self.shiny_bonus_var.set("")
        self._set_status("Reset to original values from files.")

    def run(self):
        self.root.mainloop()


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    initial_dir = None
    if len(sys.argv) > 1:
        initial_dir = sys.argv[1]
    app = ExefsEditorApp(initial_dir)
    app.run()


if __name__ == "__main__":
    main()
