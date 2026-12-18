import ctypes
import threading
import time
import unittest
from gulikit_core import (
    CONTROLLER_MODELS, ControllerFirmwareInfo, GulikitController,
    XINPUT_VIBRATION, XINPUT_STATE, ERROR_DEVICE_NOT_CONNECTED,
    LOGO_REGISTERS, RING_REGISTERS, RAPID_FIRE_MAP, SHOULDER_MODE_MAP, PADDLE_MAP,
    _scale_motor_byte, rgb_to_device,
)

class FakeXInput:
    def __init__(self, connected=(1,), triggers=(0, 0)):
        self.connected = set(connected)
        self.triggers = tuple(triggers)
        self.calls = []
    def XInputGetState(self, slot, ptr):
        if slot in self.connected:
            state = ctypes.cast(ptr, ctypes.POINTER(XINPUT_STATE)).contents
            state.dwPacketNumber = 100 + slot
            state.Gamepad.bLeftTrigger = self.triggers[0]
            state.Gamepad.bRightTrigger = self.triggers[1]
            return 0
        return ERROR_DEVICE_NOT_CONNECTED
    def XInputSetState(self, slot, ptr):
        v = ctypes.cast(ptr, ctypes.POINTER(XINPUT_VIBRATION)).contents
        self.calls.append((slot, v.wLeftMotorSpeed, v.wRightMotorSpeed))
        return 0 if slot in self.connected else ERROR_DEVICE_NOT_CONNECTED

class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeXInput({1})
        self.ctrl = GulikitController(xinput=self.api, command_hold=0, command_gap=0)
    def writes(self):
        return [c for c in self.api.calls if c[1] or c[2]]
    def test_scans_all_slots_and_auto_selects_slot_one(self):
        self.assertEqual(self.ctrl.scan_slots(), [1])
        self.assertEqual(self.ctrl.refresh_slot(), [1])
        self.assertEqual(self.ctrl.user_index, 1)
    def test_command_pair_scaling_and_motor_reset(self):
        self.ctrl.send_command(0x18, 0xAB)
        self.assertEqual(self.api.calls, [(1, 0x18 * 257, 0xAB * 257), (1, 0, 0)])
    def test_official_session_envelope(self):
        self.ctrl.apply_commands([(0x08, 0x01)])
        self.assertEqual([(c[1] // 257, c[2] // 257) for c in self.writes()],
                         [(0x01, 0x35), (0x3A, 0x04), (0x08, 0x01), (0x02, 0x35), (0x41, 0x01)])
    def test_logo_uses_two_banks_and_85_scale(self):
        self.ctrl.apply_logo_colors((255, 128, 0), (0, 64, 255), True)
        expected = [(0x01,0x35),(0x3A,0x04),(0x18,85),(0x28,42),(0x48,0),
                    (0x19,0),(0x29,21),(0x49,85),(0x0E,1),(0x02,0x35),(0x41,1)]
        self.assertEqual([(c[1]//257,c[2]//257) for c in self.writes()], expected)
    def test_normal_logo_state_writes_special_bank_before_normal_bank(self):
        self.ctrl.apply_logo_colors((255, 0, 0), (0, 0, 255), False)
        writes = [(c[1] // 257, c[2] // 257) for c in self.writes()]
        self.assertEqual(writes[2:9], [(0x19, 0), (0x29, 0), (0x49, 85),
                                      (0x18, 85), (0x28, 0), (0x48, 0), (0x0E, 0)])

    def test_combined_led_frame_uses_one_setting_session(self):
        self.ctrl.apply_led_frame(
            logo_rgb=(255, 0, 0), special_active=True,
            left_ring=((255, 0, 0), (0, 255, 0), (0, 0, 255)),
        )
        writes = [(c[1] // 257, c[2] // 257) for c in self.writes()]
        self.assertEqual(writes[:2], [(0x01, 0x35), (0x3A, 0x04)])
        self.assertEqual(writes[2:6], [(0x19, 85), (0x29, 0), (0x49, 0), (0x0E, 1)])
        self.assertEqual([x[0] for x in writes[6:15]], [0x1A, 0x2A, 0x4A, 0x1B, 0x2B, 0x4B, 0x1C, 0x2C, 0x4C])
        self.assertEqual(writes[-2:], [(0x02, 0x35), (0x41, 0x01)])

    def test_outer_ring_all_three_bands(self):
        self.ctrl.apply_ring_colors("left", [(255,0,0),(0,128,255),(32,64,96)])
        expected_regs = [r for band in RING_REGISTERS['left'] for r in band]
        writes = [(c[1]//257,c[2]//257) for c in self.writes()][2:-2]
        self.assertEqual([x[0] for x in writes], expected_regs)
        self.assertEqual([x[1] for x in writes], [85,0,0,0,42,85,10,21,32])
    def test_rapid_fire_mapping(self):
        self.ctrl.set_rapid_fire("A", "Semi-auto")
        self.assertEqual([(x[1]//257,x[2]//257) for x in self.writes()][2], (0x01,0x11))
        self.ctrl.set_rapid_fire("ZR", "Full-auto")
        self.assertEqual([(x[1]//257,x[2]//257) for x in self.writes()][-3], (0x02,0x60))
    def test_shoulder_mode_register_values(self):
        self.ctrl.set_shoulder_mode("L/ZL", "Mode 4")
        self.ctrl.set_shoulder_mode("R/ZR", "Mode 3")
        values = [(x[1] // 257, x[2] // 257) for x in self.writes()]
        self.assertIn((0x03, 0x04), values)
        self.assertIn((0x03, 0x20), values)
        self.assertEqual(list(SHOULDER_MODE_MAP["L/ZL"].values()), [0x00, 0x01, 0x02, 0x04])
        self.assertEqual(list(SHOULDER_MODE_MAP["R/ZR"].values()), [0x08, 0x10, 0x20, 0x40])

    def test_all_paddles_command_registers(self):
        self.ctrl.set_all_paddles({"G1 · Left upper":"A", "G2 · Left lower":"B",
                                   "G3 · Right upper":"X", "G4 · Right lower":"None"})
        self.assertEqual([(x[1]//257,x[2]//257) for x in self.writes()][2:6],
                         [(0x0A,0x02),(0x0B,0x03),(0x0D,0x04),(0x0C,0x00)])
    def test_stick_and_motor_sequences(self):
        self.ctrl.set_stick("right", "150%", "Enabled")
        self.assertEqual([(x[1]//257,x[2]//257) for x in self.writes()][2:4], [(0x04,0x20),(0x04,0x10)])
        self.ctrl.set_motor("Rotor", "Off")
        self.assertEqual([(x[1]//257,x[2]//257) for x in self.writes()][-4:-2], [(0x06,0x02),(0x07,0x04)])
    def test_misc_commands_and_reset(self):
        self.ctrl.set_dpad("4-way")
        self.ctrl.set_layout("PC")
        self.ctrl.factory_reset()
        self.assertEqual([(x[1]//257,x[2]//257) for x in self.writes()][2], (0x08,0x01))
        self.assertEqual([(x[1]//257,x[2]//257) for x in self.writes()][-3], (0x0F,0x00))

    def test_slot_selection_waits_for_complete_command_session(self):
        entered = threading.Event()
        release = threading.Event()
        selected = threading.Event()

        class BlockingXInput(FakeXInput):
            def XInputSetState(self, slot, ptr):
                v = ctypes.cast(ptr, ctypes.POINTER(XINPUT_VIBRATION)).contents
                if (v.wLeftMotorSpeed or v.wRightMotorSpeed) and not entered.is_set():
                    entered.set()
                    release.wait(2.0)
                self.calls.append((slot, v.wLeftMotorSpeed, v.wRightMotorSpeed))
                return 0 if slot in self.connected else ERROR_DEVICE_NOT_CONNECTED

        api = BlockingXInput({1, 2})
        controller = GulikitController(xinput=api, command_hold=0, command_gap=0)
        controller.select_slot(1)

        command_thread = threading.Thread(target=lambda: controller.apply_commands([(0x08, 1)], session=False))
        command_thread.start()
        self.assertTrue(entered.wait(1.0), "command did not enter fake XInput")

        def change_slot():
            controller.select_slot(2)
            selected.set()

        slot_thread = threading.Thread(target=change_slot)
        slot_thread.start()
        time.sleep(0.05)
        self.assertFalse(selected.is_set(), "slot changed during a controller command")
        release.set()
        command_thread.join(2.0)
        slot_thread.join(2.0)
        self.assertTrue(selected.is_set())
        self.assertEqual(controller.user_index, 2)
        self.assertTrue(all(call[0] == 1 for call in api.calls))

    def test_channel_scale(self):
        self.assertEqual(rgb_to_device((255,128,0)), (85,42,0))
    def test_paddle_map_is_complete(self):
        self.assertEqual(len(PADDLE_MAP), 17)
        self.assertEqual(LOGO_REGISTERS["special"], (0x19,0x29,0x49))

    def test_detect_firmware_usb_kk3_max(self):
        api = FakeXInput({1}, triggers=(0x39, 59))
        ctrl = GulikitController(xinput=api, command_hold=0, command_gap=0)
        info = ctrl.detect_firmware(timeout=0, poll_interval=0)
        self.assertEqual(
            info,
            ControllerFirmwareInfo(
                model_id=0x39,
                model_name="KK3 Max",
                firmware_version=5.9,
                connection_type="USB",
                raw_left_trigger=0x39,
                raw_right_trigger=59,
            ),
        )
        self.assertEqual(info.version_label, "V5.9")
        writes = [c for c in api.calls if c[1] or c[2]]
        self.assertEqual(
            writes,
            [
                (1, _scale_motor_byte(0x01, False), _scale_motor_byte(0x45, False)),
                (1, _scale_motor_byte(0x17, False), _scale_motor_byte(0x03, False)),
                (1, _scale_motor_byte(0x01, True), _scale_motor_byte(0x45, True)),
                (1, _scale_motor_byte(0x17, True), _scale_motor_byte(0x03, True)),
                (1, _scale_motor_byte(0x01, False), _scale_motor_byte(0x25, False)),
                (1, _scale_motor_byte(0x2F, False), _scale_motor_byte(0x02, False)),
            ],
        )

    def test_detect_firmware_bluetooth_kk3_max(self):
        api = FakeXInput({0}, triggers=(0x39, 0x80 | 59))
        ctrl = GulikitController(xinput=api, command_hold=0, command_gap=0)
        info = ctrl.detect_firmware(timeout=0, poll_interval=0)
        self.assertIsNotNone(info)
        self.assertEqual(info.connection_type, "Bluetooth")
        self.assertEqual(info.firmware_version, 5.9)
        writes = [c for c in api.calls if c[1] or c[2]]
        self.assertEqual(
            writes[-2:],
            [
                (0, _scale_motor_byte(0x01, True), _scale_motor_byte(0x25, True)),
                (0, _scale_motor_byte(0x2F, True), _scale_motor_byte(0x02, True)),
            ],
        )

    def test_detect_firmware_returns_none_when_unrecognized(self):
        api = FakeXInput({0}, triggers=(0, 0))
        ctrl = GulikitController(xinput=api, command_hold=0, command_gap=0)
        self.assertIsNone(ctrl.detect_firmware(timeout=0, poll_interval=0))
        self.assertIn(0x39, CONTROLLER_MODELS)

    def test_read_state_returns_gamepad_tuple(self):
        api = FakeXInput({1}, triggers=(120, 240))
        ctrl = GulikitController(xinput=api, command_hold=0, command_gap=0)
        self.assertEqual(ctrl.read_state(), (0, 120, 240, 0, 0, 0, 0))

if __name__ == "__main__":
    unittest.main()
