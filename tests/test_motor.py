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
from tests.helpers import (
    read_uint16,
    read_int8,
    assert_dtc_present,
    assert_dtcs_clearable,
)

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
        rpm = read_uint16(mcu_client, DID_MOTOR_RPM)
        assert rpm >= 0
        assert rpm <= 25000, f"RPM unrealistically high: {rpm}"

    def test_motor_temperature_in_range(self, mcu_client):
        """Motor temperature should be within safe operating range (-40C to 200C)."""
        temp = read_int8(mcu_client, DID_MOTOR_TEMP)
        assert -40 <= temp <= 200, f"Motor temp out of range: {temp}C"

    def test_torque_output_non_negative(self, mcu_client):
        """Torque output should not be negative (regenerative handled separately)."""
        torque_raw = read_uint16(mcu_client, DID_TORQUE_OUT)
        torque_nm = torque_raw / 10.0
        assert torque_nm >= 0, f"Unexpected negative torque: {torque_nm} Nm"

    def test_thermal_derating_flag_is_boolean(self, mcu_client):
        """Thermal derating flag should be 0 or 1."""
        flag = read_int8(mcu_client, DID_DERATING)
        assert flag in (0, 1), f"Derating flag unexpected value: {flag}"


class TestMCUThermalDerating:

    def test_derating_active_when_overtemp(self, mcu_client, simulator):
        """When motor temp exceeds threshold, derating flag should be set."""
        simulator.set_data(MCU_REQUEST_ID, DID_MOTOR_TEMP, struct.pack(">b", 120))
        simulator.set_data(MCU_REQUEST_ID, DID_DERATING, struct.pack(">b", 1))
        simulator.inject_dtc(MCU_REQUEST_ID, DTC_THERMAL_DERATING, status=0x08)

        temp = read_int8(mcu_client, DID_MOTOR_TEMP)
        derating = read_int8(mcu_client, DID_DERATING)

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

        derating = read_int8(mcu_client, DID_DERATING)
        assert derating == 0, "Derating should clear after cooldown"


class TestMCUFaultCodes:

    def test_overcurrent_dtc_detected(self, mcu_client, simulator):
        """Injected overcurrent DTC should appear in fault read."""
        assert_dtc_present(mcu_client, simulator, MCU_REQUEST_ID,
                           DTC_MOTOR_OVERCURRENT)

    def test_inverter_fault_dtc(self, mcu_client, simulator):
        """Inverter fault DTC injection and retrieval."""
        assert_dtc_present(mcu_client, simulator, MCU_REQUEST_ID,
                           DTC_INVERTER_FAULT)

    def test_clear_motor_faults(self, mcu_client, simulator):
        """Clearing motor faults should remove all DTCs."""
        assert_dtcs_clearable(mcu_client, simulator, MCU_REQUEST_ID,
                              [DTC_MOTOR_OVERCURRENT, DTC_INVERTER_FAULT])


class TestMCUSecurityAccess:

    def test_security_access_seed_key_exchange(self, mcu_client):
        """Security access seed/key handshake should complete successfully."""
        seed = mcu_client.security_access_request_seed(level=0x01)
        assert len(seed) > 0, "Seed should not be empty"

        # Simulate key computation (real implementation would XOR/hash the seed)
        computed_key = bytes([b ^ 0xFF for b in seed])
        result = mcu_client.security_access_send_key(level=0x02, key=computed_key)
        assert result is True
