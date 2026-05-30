"""
test_ecu_comms.py
-----------------
Tests for ECU-level communication reliability and protocol correctness.

Covers:
  - Multi-ECU simultaneous communication
  - Session timeout handling
  - Response timing validation
  - Protocol boundary conditions
"""

import time
import struct
import pytest
from framework.uds_client import DiagnosticSession, UDSNegativeResponse

BMS_ID = 0x7E0
MCU_ID = 0x7E2


class TestMultiECUComms:

    def test_bms_and_mcu_independent_sessions(self, bms_client, mcu_client):
        """BMS and MCU session changes should not interfere with each other."""
        bms_client.change_session(DiagnosticSession.EXTENDED)
        assert bms_client.current_session == DiagnosticSession.EXTENDED
        assert mcu_client.current_session == DiagnosticSession.DEFAULT

        mcu_client.change_session(DiagnosticSession.EXTENDED)
        assert mcu_client.current_session == DiagnosticSession.EXTENDED

    def test_parallel_data_reads_from_two_ecus(self, bms_client, mcu_client):
        """Reading data from two ECUs in sequence should return independent values."""
        soc_raw = bms_client.read_data_by_id(0x0201)
        rpm_raw = mcu_client.read_data_by_id(0x0301)

        assert len(soc_raw) == 2
        assert len(rpm_raw) == 2

        soc = struct.unpack(">H", soc_raw)[0]
        rpm = struct.unpack(">H", rpm_raw)[0]

        assert 0 <= soc <= 10000
        assert 0 <= rpm <= 25000

    def test_ecus_have_distinct_response_ids(self, bms_client, mcu_client):
        """Verify BMS and MCU are using distinct CAN IDs (no cross-talk)."""
        assert bms_client.response_id != mcu_client.response_id
        assert bms_client.request_id != mcu_client.request_id


class TestResponseTiming:

    def test_response_within_timeout(self, bms_client):
        """Normal read should complete well within the 2s timeout."""
        start = time.time()
        bms_client.read_data_by_id(0x0201)
        elapsed = time.time() - start
        assert elapsed < 1.0, f"Response took too long: {elapsed:.3f}s"

    def test_delayed_response_triggers_timeout(self, bms_client, simulator):
        """ECU with simulated response delay beyond timeout should raise TimeoutError."""
        simulator.set_response_delay(BMS_ID, delay=3.0)
        bms_client.timeout = 0.5  # set tight timeout

        with pytest.raises(TimeoutError):
            bms_client.read_data_by_id(0x0201)

        # Cleanup
        simulator.set_response_delay(BMS_ID, delay=0.0)
        bms_client.timeout = 2.0


class TestProtocolEdgeCases:

    def test_read_nonexistent_did(self, bms_client):
        """Requesting a non-existent DID should raise NRC 0x31 (requestOutOfRange)."""
        with pytest.raises(UDSNegativeResponse) as exc_info:
            bms_client.read_data_by_id(0xDEAD)
        assert exc_info.value.nrc == 0x31

    def test_ecu_reset_hard(self, bms_client):
        """Hard ECU reset (type 0x01) should be acknowledged."""
        result = bms_client.ecu_reset(reset_type=0x01)
        assert result is True

    def test_ecu_reset_soft(self, bms_client):
        """Soft ECU reset (type 0x03) should be acknowledged."""
        result = bms_client.ecu_reset(reset_type=0x03)
        assert result is True

    def test_clear_dtcs_on_clean_ecu(self, bms_client):
        """Clearing DTCs on a clean ECU should succeed without error."""
        result = bms_client.clear_dtcs()
        assert result is True

    def test_service_not_supported_nrc(self, bms_client, simulator):
        """Force a serviceNotSupported (0x11) NRC and verify it propagates correctly."""
        simulator.force_negative_response(BMS_ID, nrc=0x11)
        with pytest.raises(UDSNegativeResponse) as exc_info:
            bms_client.read_data_by_id(0x0201)
        assert exc_info.value.nrc == 0x11
        simulator.clear_forced_response(BMS_ID)
