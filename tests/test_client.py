import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import MagicMock, patch

from pyViaweb.cli import main as cli_main
from viaweb_protocol._protocol import (
    AlarmStatus,
    DataField,
    PartitionStatus,
    ProtocolError,
    ResourceInfo,
    ZoneStatus,
    ViawebClient,
    ViawebConfig,
    _direct_packet,
    _decode_direct_packet,
    decode_event,
    decode_partition_status,
    decode_resources,
    decode_zone_status,
    encode_field,
    parse_fields,
)


class ViawebClientTests(unittest.TestCase):
    def test_short_and_long_tlv_roundtrip(self):
        encoded = encode_field(0x06, b"\x10\x03\x04\x12\x34")
        self.assertEqual(encoded, bytes.fromhex("05061003041234"))
        long_field = encode_field(0x32, b"\x01\x00\x01\x00\x08")
        self.assertEqual(long_field, bytes.fromhex("0532000100010008"))
        self.assertEqual(
            parse_fields(encoded + long_field),
            [
                DataField(0x06, b"\x10\x03\x04\x12\x34"),
                DataField(0x32, b"\x01\x00\x01\x00\x08"),
            ],
        )

    def test_tlv_padding_is_ignored(self):
        self.assertEqual(
            parse_fields(bytes.fromhex("0106000000")),
            [DataField(6, b"\x00")],
        )

    def test_partition_status(self):
        field = DataField(0x32, bytes.fromhex("010005010203"))
        self.assertEqual(
            decode_partition_status(field),
            [
                PartitionStatus(5, True, False),
                PartitionStatus(6, False, True),
                PartitionStatus(7, True, True),
            ],
        )

    def test_resources_and_zone_status(self):
        resources = decode_resources(
            DataField(0x20, bytes.fromhex("0000200010000800040001"))
        )
        self.assertEqual(resources, ResourceInfo(0, 32, 16, 8, 4, 1))

        zones = decode_zone_status(
            DataField(0x30, bytes.fromhex("000001010B3410"))
        )
        self.assertEqual(
            zones,
            [
                ZoneStatus(1, True, False, False, False, False, False),
                ZoneStatus(2, True, True, False, True, False, False),
                # O APK propaga os bits 2/4 para inibição, temporização e
                # tamper/fiação; o bit 5 é bateria baixa.
                ZoneStatus(3, False, False, True, True, True, True),
                ZoneStatus(4, False, False, True, False, True, False),
            ],
        )

    def test_command_result_uses_last_command(self):
        response = [
            DataField(0x06, b"\x01"),
            DataField(0x06, b"\x00"),
        ]
        result = ViawebClient._command_result(response)
        self.assertEqual(result.result, 0)
        self.assertTrue(result.success)

    def test_password_result_distinguishes_execution_from_validity(self):
        invalid = ViawebClient._password_result(
            [DataField(0x06, bytes.fromhex("0009ffff0001"))]
        )
        self.assertTrue(invalid.success)
        self.assertFalse(invalid.password_valid)
        self.assertEqual(invalid.user_number, 0)

        valid = ViawebClient._password_result(
            [DataField(0x06, bytes.fromhex("000900010301"))]
        )
        self.assertTrue(valid.success)
        self.assertTrue(valid.password_valid)
        self.assertEqual(valid.user_number, 1)
        self.assertEqual(valid.partition, 3)
        self.assertEqual(valid.program, 1)

    def test_event_record_decode(self):
        # conta 1, evento 1400, partição 2, usuário 12, mês 3, dia 4, 05:06
        raw = bytes.fromhex("00011400020123040506")
        event = decode_event(7, raw)
        self.assertEqual(event.id, 7)
        self.assertEqual(event.account, 1)
        self.assertEqual(event.code, "1400")
        self.assertEqual(event.partition, 2)
        self.assertEqual(event.user_zone, 12)
        self.assertIsNotNone(event.timestamp)
        self.assertEqual(event.timestamp.month, 3)
        self.assertEqual(event.timestamp.day, 4)
        self.assertEqual(event.timestamp.hour, 5)
        self.assertEqual(event.timestamp.minute, 6)

    def test_direct_crypto_and_headers(self):
        key = bytes.fromhex("00112233445566778899aabbccddeeff")
        serial = bytes.fromhex("12345678ffffffff")
        packet = _direct_packet(1, serial, b"\x01\x02\x03", b"", key)
        self.assertEqual(len(packet), 16)
        auth, fields = _decode_direct_packet(packet, 1, key)
        self.assertEqual(auth, b"\x01\x02\x03")
        self.assertEqual(fields, b"\x00\x00")

    def test_config_serial_padding(self):
        config = ViawebConfig(
            "12345678",
            "00112233445566778899aabbccddeeff",
            transport="cloud",
        )
        self.assertEqual(config.serial_bytes, bytes.fromhex("12345678ffffffff"))

    def test_bad_field_is_rejected(self):
        with self.assertRaises(ProtocolError):
            parse_fields(bytes.fromhex("0532"))


class ViawebCliTests(unittest.TestCase):
    def _run_cli(self, command, client):
        output = StringIO()
        argv = [
            "pyViaweb",
            "--serial",
            "12345678",
            "--key",
            "00112233445566778899AABBCCDDEEFF",
            "--host",
            "127.0.0.1",
            command,
        ]
        with patch("pyViaweb.cli.ViawebClient", return_value=client):
            with patch("sys.argv", argv), redirect_stdout(output):
                result = cli_main()
        return result, output.getvalue()

    def test_status_returns_general_equipment_status(self):
        client = MagicMock()
        client.__enter__.return_value = client
        client.status.return_value = AlarmStatus(
            ResourceInfo(1, 10, 32, 2, 4, 1),
            [PartitionStatus(1, True, False)],
            [ZoneStatus(1, False, False, False, False, False, False)],
        )

        result, output = self._run_cli("status", client)

        self.assertEqual(result, 0)
        client.status.assert_called_once_with()
        self.assertIn('"resources"', output)
        self.assertIn('"partitions"', output)
        self.assertIn('"zones"', output)

    def test_zone_status_returns_only_zone_status(self):
        client = MagicMock()
        client.__enter__.return_value = client
        client.zone_status.return_value = [
            ZoneStatus(1, True, False, False, False, False, False)
        ]

        result, output = self._run_cli("zone-status", client)

        self.assertEqual(result, 0)
        client.zone_status.assert_called_once_with(1, None)
        self.assertIn('"zone": 1', output)
        self.assertNotIn('"partitions"', output)


if __name__ == "__main__":
    unittest.main()
