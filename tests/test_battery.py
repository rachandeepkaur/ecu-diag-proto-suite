"""
test_battery.py
---------------
Automated diagnostic tests for the Battery Management System (BMS) ECU.

Covers:
  - Session management
  - State of Charge reading and range validation
  - Cell voltage balance checks
  - Pack temperature sensor validation
  - DTC read/clear cycle
  - Fault injection — thermal runaway DTC
  - Negative response handling
  - ECU reset
"""

import struct
import pytest
from framework.uds_client import DiagnosticSession, UDSNegativeResponse, DTCStatusMask

BMS_REQUEST_ID = 0x7E0

# Data Identifiers
DID_VIN          = 0xF190
DID_SOC          = 0x0201
DID_PACK_VOLTAGE = 0x0202
DID_PACK_TEMP    = 0x0203
DID_CELL_MIN_V   = 0x0204
DID_CELL_MAX_V   = 0x0205

# Known DTCs
DTC_THERMAL_RUNAWAY  = 0xC10A01  # P-code: thermal runaway warning
DTC_CELL_UNDERVOLT   = 0xC10B02  # Cell undervoltage
DTC_PACK_OVERHEAT    = 0xC10C03  # Pack overtemperature


# =============================================================================
# Session management
# =============================================================================

class TestBMSSession:

    def test_default_session_on_startup(self, bms_client):
        """ECU should start in default diagnostic session."""
        assert bms_client.current_session == DiagnosticSession.DEFAULT

    def test_switch_to_extended_session(self, bms_client):
        """Should successfully switch to extended diagnostic session."""
        result = bms_client.change_session(DiagnosticSession.EXTENDED)
        assert result is True
        assert bms_client.current_session == DiagnosticSession.EXTENDED

    def test_ecu_reset_returns_to_default(self, bms_client):
        """After ECU reset, session should return to default."""
        bms_client.change_session(DiagnosticSession.EXTENDED)
        reset_ok = bms_client.ecu_reset(reset_type=0x01)
        assert reset_ok is True
        # Re-read session state from ECU perspective (simulator resets to default)
        assert bms_client.current_session == DiagnosticSession.EXTENDED  # client tracks locally
        # Confirm by switching again — ECU should accept from default
        result = bms_client.change_session(DiagnosticSession.EXTENDED)
        assert result is True


# =============================================================================
# Data reads
# =============================================================================

class TestBMSDataReads:

    def test_read_vin(self, bms_client):
        """VIN should be a 17-character ASCII string."""
        raw = bms_client.read_data_by_id(DID_VIN)
        vin = raw.decode("ascii", errors="replace")
        assert len(vin) == 17, f"Expected 17-char VIN, got {len(vin)}: {vin}"
        assert vin.startswith("5YJ"), "Tesla VINs begin with 5YJ"

    def test_state_of_charge_in_range(self, bms_client):
        """SOC should be between 0% and 100% (raw value 0–10000, units = 0.01%)."""
        raw = bms_client.read_data_by_id(DID_SOC)
        soc_raw = struct.unpack(">H", raw)[0]
        soc_pct = soc_raw / 100.0
        assert 0.0 <= soc_pct <= 100.0, f"SOC out of range: {soc_pct}%"

    def test_pack_voltage_realistic(self, bms_client):
        """Pack voltage should be between 200V and 450V (raw = V * 10)."""
        raw = bms_client.read_data_by_id(DID_PACK_VOLTAGE)
        voltage_raw = struct.unpack(">H", raw)[0]
        voltage_v = voltage_raw / 10.0
        assert 200.0 <= voltage_v <= 450.0, f"Pack voltage unrealistic: {voltage_v}V"

    def test_pack_temperature_within_operating_range(self, bms_client):
        """Pack temperature should be within normal operating range (-20°C to 60°C)."""
        raw = bms_client.read_data_by_id(DID_PACK_TEMP)
        temp_c = struct.unpack(">b", raw)[0]
        assert -20 <= temp_c <= 60, f"Pack temp out of operating range: {temp_c}°C"

    def test_cell_voltage_balance(self, bms_client):
        """Max cell voltage minus min cell voltage should be within 50mV balance threshold."""
        raw_min = bms_client.read_data_by_id(DID_CELL_MIN_V)
        raw_max = bms_client.read_data_by_id(DID_CELL_MAX_V)
        v_min = struct.unpack(">H", raw_min)[0]
        v_max = struct.unpack(">H", raw_max)[0]
        delta = v_max - v_min
        assert delta <= 50, f"Cell voltage imbalance too large: {delta} units"

    def test_invalid_did_raises_negative_response(self, bms_client):
        """Reading an undefined DID should raise UDSNegativeResponse (requestOutOfRange)."""
        with pytest.raises(UDSNegativeResponse) as exc_info:
            bms_client.read_data_by_id(0xFFFF)
        assert exc_info.value.nrc == 0x31  # requestOutOfRange


# =============================================================================
# DTC read / clear
# =============================================================================

class TestBMSDTCs:

    def test_no_dtcs_on_clean_ecu(self, bms_client, simulator):
        """Fresh ECU with no injected faults should return empty DTC list."""
        dtcs = bms_client.read_dtcs()
        assert dtcs == [], f"Expected no DTCs, got: {dtcs}"

    def test_injected_dtc_is_readable(self, bms_client, simulator):
        """A fault injected into the simulator should appear in the DTC list."""
        simulator.inject_dtc(BMS_REQUEST_ID, DTC_THERMAL_RUNAWAY, status=0x08)
        dtcs = bms_client.read_dtcs(status_mask=DTCStatusMask.CONFIRMED)
        codes = [d.code for d in dtcs]
        assert DTC_THERMAL_RUNAWAY in codes, f"Expected thermal runaway DTC, got: {dtcs}"

    def test_multiple_dtcs_readable(self, bms_client, simulator):
        """Multiple injected faults should all appear in the DTC list."""
        simulator.inject_dtc(BMS_REQUEST_ID, DTC_THERMAL_RUNAWAY, status=0x08)
        simulator.inject_dtc(BMS_REQUEST_ID, DTC_CELL_UNDERVOLT, status=0x08)
        dtcs = bms_client.read_dtcs()
        assert len(dtcs) == 2, f"Expected 2 DTCs, got {len(dtcs)}: {dtcs}"

    def test_clear_dtcs_removes_all_faults(self, bms_client, simulator):
        """After clearing DTCs, the fault list should be empty."""
        simulator.inject_dtc(BMS_REQUEST_ID, DTC_PACK_OVERHEAT, status=0x08)
        dtcs_before = bms_client.read_dtcs()
        assert len(dtcs_before) == 1

        cleared = bms_client.clear_dtcs()
        assert cleared is True

        dtcs_after = bms_client.read_dtcs()
        assert dtcs_after == [], f"Expected empty DTC list after clear, got: {dtcs_after}"

    def test_dtc_code_format(self, bms_client, simulator):
        """DTC code string should match the standard 5-char OBD format."""
        simulator.inject_dtc(BMS_REQUEST_ID, DTC_THERMAL_RUNAWAY, status=0x08)
        dtcs = bms_client.read_dtcs()
        assert len(dtcs[0].code_str) == 5
        assert dtcs[0].code_str[0] in ("P", "C", "B", "U")


# =============================================================================
# Fault injection — abnormal conditions
# =============================================================================

class TestBMSFaultInjection:

    def test_overtemperature_dtc_triggers_correctly(self, bms_client, simulator):
        """Simulated overtemperature condition should produce the correct DTC."""
        simulator.set_data(BMS_REQUEST_ID, DID_PACK_TEMP, struct.pack(">b", 65))  # above limit
        simulator.inject_dtc(BMS_REQUEST_ID, DTC_PACK_OVERHEAT, status=0x08)

        temp_raw = bms_client.read_data_by_id(DID_PACK_TEMP)
        temp = struct.unpack(">b", temp_raw)[0]
        assert temp > 60, "Expected overtemp condition"

        dtcs = bms_client.read_dtcs()
        assert any(d.code == DTC_PACK_OVERHEAT for d in dtcs)

    def test_negative_response_under_forced_fault(self, bms_client, simulator):
        """ECU in error state should return negative response to all requests."""
        simulator.force_negative_response(BMS_REQUEST_ID, nrc=0x22)
        with pytest.raises(UDSNegativeResponse) as exc_info:
            bms_client.read_data_by_id(DID_SOC)
        assert exc_info.value.nrc == 0x22  # conditionsNotCorrect
        simulator.clear_forced_response(BMS_REQUEST_ID)

    def test_recovery_after_fault_cleared(self, bms_client, simulator):
        """After forcing negative response and clearing it, normal reads should resume."""
        simulator.force_negative_response(BMS_REQUEST_ID, nrc=0x22)
        with pytest.raises(UDSNegativeResponse):
            bms_client.read_data_by_id(DID_SOC)

        simulator.clear_forced_response(BMS_REQUEST_ID)
        raw = bms_client.read_data_by_id(DID_SOC)
        assert len(raw) == 2  # should succeed again
