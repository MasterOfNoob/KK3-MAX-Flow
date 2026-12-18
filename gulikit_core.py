

from __future__ import annotations

from dataclasses import dataclass
import ctypes
import logging
import threading
import time
from typing import Iterable, List, Mapping, Optional, Sequence, Tuple

ERROR_SUCCESS = 0
ERROR_DEVICE_NOT_CONNECTED = 1167

class XInputError(RuntimeError):
    def __init__(self, operation: str, code: int, slot: Optional[int] = None):
        self.operation, self.code, self.slot = operation, int(code), slot
        suffix = f" on slot {slot}" if slot is not None else ""
        super().__init__(f"{operation}{suffix} failed with Windows error {self.code}")

class XINPUT_GAMEPAD(ctypes.Structure):
    _fields_ = [
        ("wButtons", ctypes.c_uint16),
        ("bLeftTrigger", ctypes.c_uint8),
        ("bRightTrigger", ctypes.c_uint8),
        ("sThumbLX", ctypes.c_int16),
        ("sThumbLY", ctypes.c_int16),
        ("sThumbRX", ctypes.c_int16),
        ("sThumbRY", ctypes.c_int16),
    ]

class XINPUT_STATE(ctypes.Structure):
    _fields_ = [("dwPacketNumber", ctypes.c_uint32), ("Gamepad", XINPUT_GAMEPAD)]

class XINPUT_VIBRATION(ctypes.Structure):
    _fields_ = [
        ("wLeftMotorSpeed", ctypes.c_uint16),
        ("wRightMotorSpeed", ctypes.c_uint16),
    ]

LOGO_REGISTERS = {
    "normal": (0x18, 0x28, 0x48),
    "special": (0x19, 0x29, 0x49),
}
RING_REGISTERS = {
    "left": ((0x1A, 0x2A, 0x4A), (0x1B, 0x2B, 0x4B), (0x1C, 0x2C, 0x4C)),
    "right": ((0x1D, 0x2D, 0x4D), (0x1E, 0x2E, 0x4E), (0x1F, 0x2F, 0x4F)),
}

RAPID_FIRE_MAP: Mapping[str, Tuple[int, Mapping[str, int]]] = {
    "A": (0x01, {"Off": 0x00, "Semi-auto": 0x11, "Full-auto": 0x18}),
    "B": (0x01, {"Off": 0x04, "Semi-auto": 0x08, "Full-auto": 0x10}),
    "X": (0x01, {"Off": 0x20, "Semi-auto": 0x40, "Full-auto": 0x60}),
    "Y": (0x02, {"Off": 0x00, "Semi-auto": 0x01, "Full-auto": 0x12}),
    "ZL": (0x02, {"Off": 0x04, "Semi-auto": 0x08, "Full-auto": 0x10}),
    "ZR": (0x02, {"Off": 0x20, "Semi-auto": 0x40, "Full-auto": 0x60}),
}

SHOULDER_MODE_MAP: Mapping[str, Mapping[str, int]] = {
    "L/ZL": {"Mode 1": 0x00, "Mode 2": 0x01, "Mode 3": 0x02, "Mode 4": 0x04},
    "R/ZR": {"Mode 1": 0x08, "Mode 2": 0x10, "Mode 3": 0x20, "Mode 4": 0x40},
}

PADDLE_REGISTER = {"G1 · Left upper": 0x0A, "G2 · Left lower": 0x0B,
                   "G3 · Right upper": 0x0D, "G4 · Right lower": 0x0C}
PADDLE_MAP: Mapping[str, int] = {
    "None": 0x00, "A": 0x02, "Y": 0x05, "R": 0x2E, "L": 0x2C,
    "B": 0x03, "ADD / +": 0x26, "ZR": 0x2F, "ZL": 0x2D, "X": 0x04,
    "SUB / −": 0x25, "R3": 0x31, "L3": 0x30, "Left": 0x22,
    "Up": 0x20, "Down": 0x21, "Right": 0x23,
}

RING_EFFECTS: Mapping[str, int] = {
    "Static": 0x00,
    "Joystick flow": 0x01,
    "Vibration reactive": 0x02,
    "Trigger flow": 0x04,
    "Off": 0x08,
}
MOTOR_MODES: Mapping[str, int] = {"HD": 0x00, "Rotor": 0x02, "Haptic": 0x01}
MOTOR_LEVELS: Mapping[str, int] = {"Off": 0x04, "Level 1": 0x00,
                                   "Level 2": 0x01, "Level 3": 0x02}
STICK_SENSITIVITY: Mapping[str, int] = {"50%": 0x00, "100%": 0x01, "150%": 0x02}
DIRECTION_MODES: Mapping[str, int] = {"8-way": 0x00, "4-way": 0x01}
LAYOUT_MODES: Mapping[str, int] = {"Switch": 0x00, "PC": 0x01}
CONTROLLER_MODELS: Mapping[int, str] = {
    0x39: "KK3 Max",
    0x38: "KK3 Pro",
    0x59: "Elves 2 Pro",
    0x58: "Elves 2",
    0x09: "KK2 T",
}

@dataclass(frozen=True)
class ControllerFirmwareInfo:
    model_id: int
    model_name: str
    firmware_version: float
    connection_type: str
    raw_left_trigger: int
    raw_right_trigger: int

    @property
    def version_label(self) -> str:
        return f"V{self.firmware_version:.1f}"

def _scale_motor_byte(value: int, bluetooth: bool = False) -> int:
    byte = int(value)
    if byte not in range(256):
        raise ValueError("A command register and value must each be a byte (0..255).")
    if byte == 0:
        return 0
    if bluetooth:
        return max(0, min(65535, round(((byte / 255.0) * 2.55 + 0.005) * 65535)))
    return byte * 257

def rgb_to_device(rgb: Sequence[int]) -> Tuple[int, int, int]:

    if len(rgb) != 3:
        raise ValueError("RGB must contain exactly three channels")
    return tuple(max(0, min(85, int(max(0, min(255, int(c))) * 85 / 255))) for c in rgb)

def _enum_value(table: Mapping[str, int], value: str, label: str) -> int:
    try:
        return int(table[value])
    except KeyError as exc:
        raise ValueError(f"Unsupported {label}: {value!r}") from exc

class GulikitController:

    def __init__(self, user_index: Optional[int] = None, xinput=None,
                 command_hold: float = 0.05, command_gap: float = 0.05):
        self.xinput = xinput if xinput is not None else self._load_xinput()
        self.dll_name = getattr(self.xinput, "_gulikit_dll_name", "injected XInput")
        self.command_hold = max(0.0, float(command_hold))
        self.command_gap = max(0.0, float(command_gap))
        self._io_lock = threading.RLock()
        self.user_index: Optional[int] = self._validate_slot(user_index) if user_index is not None else None
        self._configure_signatures()

    @staticmethod
    def _load_xinput():
        if getattr(ctypes, "WinDLL", None) is None:
            raise RuntimeError("The KK3 Max XInput transport is available on Windows only.")
        errors = []
        for name in ("xinput1_4.dll", "xinput9_1_0.dll", "xinput1_3.dll"):
            try:
                dll = ctypes.WinDLL(name)
                dll._gulikit_dll_name = name
                return dll
            except OSError as exc:
                errors.append(f"{name}: {exc}")
        raise RuntimeError("Could not load a Windows XInput DLL. " + " | ".join(errors))

    def _configure_signatures(self) -> None:
        try:
            self.xinput.XInputGetState.argtypes = [ctypes.c_uint32, ctypes.POINTER(XINPUT_STATE)]
            self.xinput.XInputGetState.restype = ctypes.c_uint32
        except Exception:
            pass
        try:
            self.xinput.XInputSetState.argtypes = [ctypes.c_uint32, ctypes.POINTER(XINPUT_VIBRATION)]
            self.xinput.XInputSetState.restype = ctypes.c_uint32
        except Exception:
            pass

    @staticmethod
    def _validate_slot(slot: int) -> int:
        value = int(slot)
        if value not in range(4):
            raise ValueError("XInput slot must be in the range 0–3.")
        return value

    def scan_slots(self) -> List[int]:

        with self._io_lock:
            found: List[int] = []
            for slot in range(4):
                state = XINPUT_STATE()
                result = int(self.xinput.XInputGetState(slot, ctypes.byref(state)))
                if result == ERROR_SUCCESS:
                    found.append(slot)
            return found

    def refresh_slot(self) -> List[int]:
        with self._io_lock:
            slots = self.scan_slots()
            if self.user_index not in slots:
                self.user_index = slots[0] if slots else None
            return slots

    def select_slot(self, slot: int) -> None:

        with self._io_lock:
            self.user_index = self._validate_slot(slot)

    def _require_slot(self) -> int:
        if self.user_index is None:
            slots = self.refresh_slot()
            if not slots:
                raise XInputError("No connected XInput controller", ERROR_DEVICE_NOT_CONNECTED)
        return int(self.user_index)

    def _set_vibration_locked(self, slot: int, left: int, right: int) -> None:
        vib = XINPUT_VIBRATION(max(0, min(65535, int(left))), max(0, min(65535, int(right))))
        result = int(self.xinput.XInputSetState(slot, ctypes.byref(vib)))
        logging.getLogger("kk3.transport").info(
            "XInputSetState slot=%d left=%d right=%d result=%d",
            slot, vib.wLeftMotorSpeed, vib.wRightMotorSpeed, result)
        if result != ERROR_SUCCESS:
            raise XInputError("XInputSetState", result, slot)

    def _send_pair_locked(self, register: int, value: int, slot: int, bluetooth: bool = False) -> None:
        left_speed = _scale_motor_byte(register, bluetooth=bluetooth)
        right_speed = _scale_motor_byte(value, bluetooth=bluetooth)
        error = None
        try:
            self._set_vibration_locked(slot, left_speed, right_speed)
            if self.command_hold:
                time.sleep(self.command_hold)
        except Exception as exc:
            error = exc
        finally:
            try:
                self._set_vibration_locked(slot, 0, 0)
            except Exception as reset_exc:
                if error is None:
                    error = reset_exc
            if self.command_gap:
                time.sleep(self.command_gap)
        if error is not None:
            raise error

    def send_command(self, register: int, value: int) -> None:
        with self._io_lock:
            self._send_pair_locked(register, value, self._require_slot())

    def _begin_locked(self, slot: int) -> None:
        self._send_pair_locked(0x01, 0x35, slot)
        self._send_pair_locked(0x3A, 0x04, slot)

    def _exit_locked(self, slot: int) -> None:

        self._send_pair_locked(0x02, 0x35, slot)
        self._send_pair_locked(0x41, 0x01, slot)

    def apply_commands(self, commands: Iterable[Tuple[int, int]], session: bool = True) -> None:
        pairs = [(int(reg), int(val)) for reg, val in commands]
        if not pairs:
            return
        with self._io_lock:
            slot = self._require_slot()
            begun = False
            error = None
            try:
                if session:
                    self._begin_locked(slot)
                    begun = True
                for register, value in pairs:
                    self._send_pair_locked(register, value, slot)
            except Exception as exc:
                error = exc
            finally:
                if session and begun:
                    try:
                        self._exit_locked(slot)
                    except Exception as exit_exc:
                        if error is None:
                            error = exit_exc
            if error is not None:
                raise error

    def apply_logo_colors(self, normal_rgb: Sequence[int], special_rgb: Sequence[int], special_active: bool) -> None:
        normal = rgb_to_device(normal_rgb)
        special = rgb_to_device(special_rgb)

        banks = (("normal", normal), ("special", special)) if special_active else (("special", special), ("normal", normal))
        commands: List[Tuple[int, int]] = []
        for bank, channels in banks:
            commands.extend(zip(LOGO_REGISTERS[bank], channels))
        commands.append((0x0E, 0x01 if special_active else 0x00))
        self.apply_commands(commands)

    def apply_ring_colors(self, side: str, colors_50_100_150: Sequence[Sequence[int]]) -> None:
        side = side.lower()
        if side not in RING_REGISTERS:
            raise ValueError("Ring side must be 'left' or 'right'.")
        if len(colors_50_100_150) != 3:
            raise ValueError("Provide exactly three RGB colours for 50%, 100%, and 150%.")
        commands: List[Tuple[int, int]] = []
        for registers, rgb in zip(RING_REGISTERS[side], colors_50_100_150):
            commands.extend(zip(registers, rgb_to_device(rgb)))
        self.apply_commands(commands)

    def apply_led_frame(
        self,
        logo_rgb: Optional[Sequence[int]] = None,
        special_active: bool = False,
        left_ring: Optional[Sequence[Sequence[int]]] = None,
        right_ring: Optional[Sequence[Sequence[int]]] = None,
    ) -> None:

        commands: List[Tuple[int, int]] = []
        if logo_rgb is not None:
            if len(logo_rgb) != 3:
                raise ValueError("Logo colour must contain exactly three channels")
            bank = "special" if special_active else "normal"
            commands.extend(zip(LOGO_REGISTERS[bank], rgb_to_device(logo_rgb)))
            commands.append((0x0E, 0x01 if special_active else 0x00))

        for side, colors in (("left", left_ring), ("right", right_ring)):
            if colors is None:
                continue
            if len(colors) != 3:
                raise ValueError(f"{side.title()} ring requires 50%, 100%, and 150% colours")
            for registers, color in zip(RING_REGISTERS[side], colors):
                commands.extend(zip(registers, rgb_to_device(color)))

        if commands:
            self.apply_commands(commands)

    def set_ring_effect(self, effect: str) -> None:
        self.apply_commands([(0x05, _enum_value(RING_EFFECTS, effect, "ring effect"))])

    def set_rapid_fire(self, button: str, mode: str) -> None:
        if button not in RAPID_FIRE_MAP:
            raise ValueError(f"Unsupported rapid-fire button: {button}")
        register, modes = RAPID_FIRE_MAP[button]
        self.apply_commands([(register, _enum_value(modes, mode, "rapid-fire mode"))])

    def set_shoulder_mode(self, shoulder: str, mode: str) -> None:
        if shoulder not in SHOULDER_MODE_MAP:
            raise ValueError(f"Unsupported shoulder-key group: {shoulder}")
        self.apply_commands([(0x03, _enum_value(SHOULDER_MODE_MAP[shoulder], mode, "shoulder-key mode"))])

    def set_paddle(self, paddle: str, assignment: str) -> None:
        if paddle not in PADDLE_REGISTER:
            raise ValueError(f"Unsupported paddle: {paddle}")
        self.apply_commands([(PADDLE_REGISTER[paddle], _enum_value(PADDLE_MAP, assignment, "paddle assignment"))])

    def set_all_paddles(self, assignments: Mapping[str, str]) -> None:
        commands = []
        for paddle, assignment in assignments.items():
            if paddle not in PADDLE_REGISTER:
                raise ValueError(f"Unsupported paddle: {paddle}")
            commands.append((PADDLE_REGISTER[paddle], _enum_value(PADDLE_MAP, assignment, "paddle assignment")))
        self.apply_commands(commands)

    def set_stick(self, side: str, sensitivity: str, deadzone: str) -> None:
        if side.lower() not in ("left", "right"):
            raise ValueError("Stick side must be 'left' or 'right'.")
        deadzone_map = {"Enabled": 0x20, "Disabled": 0x40}
        sens_table = STICK_SENSITIVITY if side.lower() == "left" else {"50%": 0x04, "100%": 0x08, "150%": 0x10}
        sens = _enum_value(sens_table, sensitivity, "stick sensitivity")
        dead = _enum_value(deadzone_map, deadzone, "inner-ring dead zone")
        self.apply_commands([(0x04, dead), (0x04, sens)])

    def set_motor(self, mode: str, level: str) -> None:
        self.apply_commands([
            (0x06, _enum_value(MOTOR_MODES, mode, "motor mode")),
            (0x07, _enum_value(MOTOR_LEVELS, level, "motor level")),
        ])

    def set_dpad(self, mode: str) -> None:
        self.apply_commands([(0x08, _enum_value(DIRECTION_MODES, mode, "D-pad mode"))])

    def set_layout(self, mode: str) -> None:
        self.apply_commands([(0x09, _enum_value(LAYOUT_MODES, mode, "controller layout"))])

    def factory_reset(self) -> None:
        self.apply_commands([(0x0F, 0x00)])

    def rumble_pulse(self, left_speed: int, right_speed: int, duration: float = 0.4) -> None:
        with self._io_lock:
            slot = self._require_slot()
            error = None
            try:
                self._set_vibration_locked(slot, left_speed, right_speed)
                time.sleep(max(0.05, min(2.0, float(duration))))
            except Exception as exc:
                error = exc
            finally:
                try:
                    self._set_vibration_locked(slot, 0, 0)
                except Exception as reset_exc:
                    if error is None:
                        error = reset_exc
            if error is not None:
                raise error

    def stop_rumble(self) -> None:
        with self._io_lock:
            self._set_vibration_locked(self._require_slot(), 0, 0)

    def read_state(self, slot: Optional[int] = None) -> Optional[Tuple[int, int, int, int, int, int, int]]:
        with self._io_lock:
            target_slot = self._validate_slot(slot) if slot is not None else self._require_slot()
            state = XINPUT_STATE()
            result = int(self.xinput.XInputGetState(target_slot, ctypes.byref(state)))
            if result != ERROR_SUCCESS:
                return None
            gp = state.Gamepad
            return (
                int(gp.wButtons),
                int(gp.bLeftTrigger),
                int(gp.bRightTrigger),
                int(gp.sThumbLX),
                int(gp.sThumbLY),
                int(gp.sThumbRX),
                int(gp.sThumbRY),
            )

    def detect_firmware(
        self,
        slot: Optional[int] = None,
        timeout: float = 0.8,
        poll_interval: float = 0.02,
    ) -> Optional[ControllerFirmwareInfo]:
        with self._io_lock:
            target_slot = self._validate_slot(slot) if slot is not None else self._require_slot()
            for bluetooth in (False, True):
                self._send_pair_locked(0x01, 0x45, target_slot, bluetooth=bluetooth)
                self._send_pair_locked(0x17, 0x03, target_slot, bluetooth=bluetooth)
            deadline = time.monotonic() + max(0.0, float(timeout))
            while True:
                state = XINPUT_STATE()
                result = int(self.xinput.XInputGetState(target_slot, ctypes.byref(state)))
                if result != ERROR_SUCCESS:
                    raise XInputError("XInputGetState", result, target_slot)
                lt = int(state.Gamepad.bLeftTrigger)
                rt = int(state.Gamepad.bRightTrigger)
                if lt in CONTROLLER_MODELS and rt > 0:
                    is_bluetooth = bool((rt >> 7) & 0x01)
                    version = (rt & 0x7F) / 10.0
                    self._send_pair_locked(0x01, 0x25, target_slot, bluetooth=is_bluetooth)
                    self._send_pair_locked(0x2F, 0x02, target_slot, bluetooth=is_bluetooth)
                    return ControllerFirmwareInfo(
                        model_id=lt,
                        model_name=CONTROLLER_MODELS[lt],
                        firmware_version=version,
                        connection_type="Bluetooth" if is_bluetooth else "USB",
                        raw_left_trigger=lt,
                        raw_right_trigger=rt,
                    )
                if time.monotonic() >= deadline:
                    return None
                if poll_interval > 0:
                    time.sleep(float(poll_interval))
