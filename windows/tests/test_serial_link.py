import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fake_serial import FakeClock, FakeSerial, not_pi_reply, pi_reply  # noqa: E402
from pinowplaying.serial_link import PiLink, PortInfo, is_bluetooth, rank_ports  # noqa: E402

BT = PortInfo("COM3", None, None, "Standard Serial over Bluetooth link (COM3)", "BTHENUM\\{...}")
ARDUINO = PortInfo("COM4", 0x2341, 0x0043, "Arduino Uno (COM4)", "USB VID:PID=2341:0043")
MOTHERBOARD = PortInfo("COM1", None, None, "Communications Port (COM1)", "ACPI\\PNP0501")
PI = PortInfo("COM7", 0x0525, 0xA4A7, "USB Serial Device (COM7)", "USB VID:PID=0525:A4A7")
PI_LINUX = PortInfo("COM8", 0x1D6B, 0x0104, "USB Serial Device (COM8)", "USB VID:PID=1D6B:0104")


class PortRankingTests(unittest.TestCase):
    def test_gadget_first_bluetooth_skipped(self):
        order = [p.device for p in rank_ports([BT, MOTHERBOARD, ARDUINO, PI])]
        self.assertEqual(order, ["COM7", "COM4", "COM1"])

    def test_bluetooth_detection(self):
        self.assertTrue(is_bluetooth(BT))
        self.assertTrue(is_bluetooth(PortInfo("COM9", description="Bluetooth COM port")))
        self.assertFalse(is_bluetooth(PI))
        self.assertFalse(is_bluetooth(PI_LINUX))


class LinkTests(unittest.TestCase):
    def setUp(self):
        self.clock = FakeClock()
        self.ports = [BT, ARDUINO, PI]
        self.opened = []
        self.devices = {}
        self.replies = {"COM3": pi_reply, "COM4": not_pi_reply, "COM7": pi_reply}
        self.present = {"COM3", "COM4", "COM7"}

    def opener(self, device):
        self.opened.append(device)
        if device not in self.present:
            raise OSError("port not found")
        ser = FakeSerial(device, self.replies.get(device), self.clock)
        ser.dtr = True
        self.devices[device] = ser
        return ser

    def link(self):
        return PiLink(
            port_lister=lambda: [p for p in self.ports if p.device in self.present],
            opener=self.opener,
            handshake_timeout=1.0,
            retry_interval=3.0,
            clock=self.clock,
        )

    def test_handshake_finds_pi_and_skips_bluetooth(self):
        link = self.link()
        self.assertTrue(link.ensure_connected())
        self.assertEqual(link.port, "COM7")
        self.assertNotIn("COM3", self.opened)
        self.assertEqual(self.opened[0], "COM7")
        pi = self.devices["COM7"]
        self.assertEqual(bytes(pi.written), b'{"type":"hello"}\n')
        self.assertTrue(pi.dtr)
        self.assertTrue(link.connected)

    def test_non_pi_port_closed_after_failed_handshake(self):
        self.present = {"COM4"}
        link = self.link()
        self.assertFalse(link.ensure_connected())
        self.assertFalse(link.connected)
        self.assertTrue(self.devices["COM4"].closed)

    def test_retry_is_rate_limited(self):
        self.present = set()
        link = self.link()
        link.ensure_connected()
        self.present = {"COM7"}
        self.assertFalse(link.ensure_connected())  # too soon
        self.clock.t += 3.1
        self.assertTrue(link.ensure_connected())

    def test_unplug_and_replug(self):
        link = self.link()
        self.assertTrue(link.ensure_connected())
        pi = self.devices["COM7"]
        self.assertTrue(link.send(b'{"type":"now_playing"}\n'))
        # Unplug
        pi.unplugged = True
        self.present.discard("COM7")
        self.assertFalse(link.send(b"x\n"))
        self.assertFalse(link.connected)
        # Still unplugged: stays disconnected
        self.clock.t += 5
        self.assertFalse(link.ensure_connected())
        # Replug, possibly under a new COM number
        new_pi = PortInfo("COM11", 0x1D6B, 0x0104, "USB Serial Device (COM11)", "USB VID:PID=1D6B:0104")
        self.ports.append(new_pi)
        self.present.add("COM11")
        self.replies["COM11"] = pi_reply
        self.clock.t += 5
        self.assertTrue(link.ensure_connected())
        self.assertTrue(link.just_connected)
        self.assertEqual(link.port, "COM11")

    def test_read_error_detects_unplug(self):
        link = self.link()
        link.ensure_connected()
        self.devices["COM7"].unplugged = True
        link.poll()
        self.assertFalse(link.connected)


if __name__ == "__main__":
    unittest.main()
