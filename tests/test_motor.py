"""
test_motor.py
-------------
Automated diagnostic tests for the Motor Controller Unit (MCU) ECU.

Covers:
  - Motor RPM reads and range validation
  - Thermal derating detection
  - Torque limit validation
  - Fault code injection for motor faults
  - Security access (seed/key exchange)
"""

import struct
import pytest
from framework.uds_client import DiagnosticSession, UDSNegativeResponse

MCU_REQUEST_ID = 0x7E2

DID_MOTOR_RPM    = 0x0301
DID_MOTOR_TEMP   = 0x0302
DID_TORQUE_OUT   = 0x0303
DID_DERATING     = 0x0304

DTC_MOTOR_OVERCURRENT = 0xC20A01
DTC_INVERTER_FAULT    = 0xC20B02
DTC_THERMAL_DERATING  = 0xC20C03


class TestMCUDataReads:

    def test_motor_rpm_non_negative(self, mcu_client):
        """Motor RPM reading should be a non-negative value."""
        raw = mcu_client.read_data_by_id(DID_MOTOR_RPM)
        rpm = struct.unpack(">H", raw)[0]
        assert rpm >= 0
        assert rpm <= 25000, f"RPM unrealistically high: {rpm}"

    def test_motor_temperature_in_range(self, mcu_client):
        """Motor temperature should be within safe operating range (-40°C to 200°C)."""
        raw = mcu_client.read_data_by_id(DID_MOTOR_TEMP)
        temp = struct.unpack(">b", raw)[0]
        assert -40 <= temp <= 200, f"Motor temp out of range: {temp}°C"

    def test_torque_output_non_negative(self, mcu_client):
        """Torque output should not be negative (regenerative handled separately)."""
        raw = mcu_client.read_data_by_id(DID_TORQUE_OUT)
        torque_raw = struct.unpack(">H", raw)[0]
        torque_nm = torque_raw / 10.0
        assert torque_nm >= 0, f"Unexpected negative torque: {torque_nm} Nm"

    def test_thermal_derating_flag_is_boolean(self, mcu_client):
        """Thermal derating flag should be 0 or 1."""
        raw = mcu_client.read_data_by_id(DID_DERATING)
        flag = struct.unpack(">b", raw)[0]
        assert flag in (0, 1), f"Derating flag unexpected value: {flag}"


class TestMCUThermalDerating:

    def test_derating_active_when_overtemp(self, mcu_client, simulator):
        """When motor temp exceeds threshold, derating flag should be set."""
        simulator.set_data(MCU_REQUEST_ID, DID_MOTOR_TEMP, struct.pack(">b", 120))
        simulator.set_data(MCU_REQUEST_ID, DID_DERATING, struct.pack(">b", 1))
        simulator.inject_dtc(MCU_REQUEST_ID, DTC_THERMAL_DERATING, status=0x08)

        raw_temp = mcu_client.read_data_by_id(DID_MOTOR_TEMP)
        temp = struct.unpack(">b", raw_temp)[0]

        raw_derating = mcu_client.read_data_by_id(DID_DERATING)
        derating = struct.unpack(">b", raw_derating)[0]

        assert temp > 100
        assert derating == 1, "Derating flag should be active at high temp"

        dtcs = mcu_client.read_dtcs()
        assert any(d.code == DTC_THERMAL_DERATING for d in dtcs)

    def test_derating_clears_after_cooldown(self, mcu_client, simulator):
        """After simulated cooldown, derating flag should clear."""
        simulator.set_data(MCU_REQUEST_ID, DID_MOTOR_TEMP, struct.pack(">b", 120))
        simulator.set_data(MCU_REQUEST_ID, DID_DERATING, struct.pack(">b", 1))

        # Simulate cooldown
        simulator.set_data(MCU_REQUEST_ID, DID_MOTOR_TEMP, struct.pack(">b", 60))
        simulator.set_data(MCU_REQUEST_ID, DID_DERATING, struct.pack(">b", 0))

        raw = mcu_client.read_data_by_id(DID_DERATING)
        assert struct.unpack(">b", raw)[0] == 0, "Derating should clear after cooldown"


class TestMCUFaultCodes:

    def test_overcurrent_dtc_detected(self, mcu_client, simulator):
        """Injected overcurrent DTC should appear in fault read."""
        simulator.inject_dtc(MCU_REQUEST_ID, DTC_MOTOR_OVERCURRENT, status=0x08)
        dtcs = mcu_client.read_dtcs()
        assert any(d.code == DTC_MOTOR_OVERCURRENT for d in dtcs)

    def test_inverter_fault_dtc(self, mcu_client, simulator):
        """Inverter fault DTC injection and retrieval."""
        simulator.inject_dtc(MCU_REQUEST_ID, DTC_INVERTER_FAULT, status=0x08)
        dtcs = mcu_client.read_dtcs()
        assert any(d.code == DTC_INVERTER_FAULT for d in dtcs)

    def test_clear_motor_faults(self, mcu_client, simulator):
        """Clearing motor faults should remove all DTCs."""
        simulator.inject_dtc(MCU_REQUEST_ID, DTC_MOTOR_OVERCURRENT, status=0x08)
        simulator.inject_dtc(MCU_REQUEST_ID, DTC_INVERTER_FAULT, status=0x08)

        result = mcu_client.clear_dtcs()
        assert result is True

        dtcs = mcu_client.read_dtcs()
        assert dtcs == []


class TestMCUSecurityAccess:

    def test_security_access_seed_key_exchange(self, mcu_client):
        """Security access seed/key handshake should complete successfully."""
        seed = mcu_client.security_access_request_seed(level=0x01)
        assert len(seed) > 0, "Seed should not be empty"

        computed_key = bytes([b ^ 0xFF for b in seed])
        result = mcu_client.security_access_send_key(level=0x02, key=computed_key)
        assert result is True

    def test_security_access_bad_key_rejected(self, mcu_client):
        """Sending an incorrect key should raise a negative response (invalidKey 0x35)."""
        seed = mcu_client.security_access_request_seed(level=0x01)
        assert len(seed) > 0

        bad_key = b"\x00\x00\x00\x00"
        with pytest.raises(UDSNegativeResponse) as exc_info:
            mcu_client.security_access_send_key(level=0x02, key=bad_key)
        assert exc_info.value.nrc == 0x35  # invalidKey
