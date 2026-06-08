"""
test_uds_client.py
------------------
Unit tests for UDS client edge cases not covered by integration tests.

Covers:
  - DTC.code_str prefix mapping (all four prefixes)
  - DTC __repr__
  - UDSNegativeResponse message formatting
  - Multi-frame ISO-TP NotImplementedError
  - UDSService and DiagnosticSession enum values
"""

import pytest

from framework.uds_client import (
    DTC,
    DTCStatusMask,
    DiagnosticSession,
    UDSClient,
    UDSNegativeResponse,
    UDSService,
)
from framework.can_interface import CANInterface


# =============================================================================
# DTC dataclass
# =============================================================================

class TestDTC:

    def test_code_str_p_prefix(self):
        """Codes with top 2 bits == 0b00 should get 'P' prefix."""
        # 0b00 in bits 15-14 → P prefix, rest is 0x0A1B
        dtc = DTC(code=0x0A1B, status=0x08)
        assert dtc.code_str.startswith("P")
        assert len(dtc.code_str) == 5

    def test_code_str_c_prefix(self):
        """Codes with top 2 bits == 0b01 should get 'C' prefix."""
        # 0b01 in bits 15-14 → 0x4000 | 0x0001 = 0x4001
        dtc = DTC(code=0x4001, status=0x04)
        assert dtc.code_str.startswith("C")

    def test_code_str_b_prefix(self):
        """Codes with top 2 bits == 0b10 should get 'B' prefix."""
        # 0b10 in bits 15-14 → 0x8000 | 0x0002 = 0x8002
        dtc = DTC(code=0x8002, status=0x08)
        assert dtc.code_str.startswith("B")

    def test_code_str_u_prefix(self):
        """Codes with top 2 bits == 0b11 should get 'U' prefix."""
        # 0b11 in bits 15-14 → 0xC000 | 0x0003 = 0xC003
        dtc = DTC(code=0xC003, status=0x08)
        assert dtc.code_str.startswith("U")

    def test_repr_contains_code_str(self):
        """DTC repr should contain the formatted code string."""
        dtc = DTC(code=0x0A1B, status=0x08)
        r = repr(dtc)
        assert dtc.code_str in r
        assert "0x08" in r


# =============================================================================
# UDSNegativeResponse
# =============================================================================

class TestUDSNegativeResponse:

    def test_known_nrc_description(self):
        """Known NRC codes should have human-readable descriptions."""
        exc = UDSNegativeResponse(service=0x22, nrc=0x31)
        assert "requestOutOfRange" in str(exc)
        assert "0x22" in str(exc)

    def test_unknown_nrc_description(self):
        """Unknown NRC codes should fall back to 'unknown'."""
        exc = UDSNegativeResponse(service=0x10, nrc=0xFE)
        assert "unknown" in str(exc)

    def test_attributes(self):
        """Exception should store service and nrc attributes."""
        exc = UDSNegativeResponse(service=0x27, nrc=0x35)
        assert exc.service == 0x27
        assert exc.nrc == 0x35


# =============================================================================
# UDSClient — multi-frame limitation
# =============================================================================

class TestUDSClientMultiFrame:

    def test_oversized_payload_raises_not_implemented(self):
        """Payloads > 7 bytes should raise NotImplementedError (no multi-frame)."""
        iface = CANInterface(response_id=0x7E8)
        iface._bus.register_ecu(request_id=0x7E0, response_id=0x7E8)
        client = UDSClient(can=iface, request_id=0x7E0, response_id=0x7E8)

        with pytest.raises(NotImplementedError, match="Multi-frame"):
            # Force a payload > 7 bytes via _send_request
            client._send_request(b"\x22\x01\x02\x03\x04\x05\x06\x07")


# =============================================================================
# Enum values sanity check
# =============================================================================

class TestEnumValues:

    def test_uds_service_values(self):
        """UDS service IDs should match ISO 14229 definitions."""
        assert UDSService.DIAGNOSTIC_SESSION_CONTROL == 0x10
        assert UDSService.ECU_RESET == 0x11
        assert UDSService.CLEAR_DTC == 0x14
        assert UDSService.READ_DTC == 0x19
        assert UDSService.READ_DATA_BY_ID == 0x22
        assert UDSService.SECURITY_ACCESS == 0x27

    def test_diagnostic_session_values(self):
        """Session sub-function values should match UDS spec."""
        assert DiagnosticSession.DEFAULT == 0x01
        assert DiagnosticSession.EXTENDED == 0x03
        assert DiagnosticSession.PROGRAMMING == 0x02

    def test_dtc_status_mask_values(self):
        """DTC status mask values should match UDS definitions."""
        assert DTCStatusMask.ALL == 0xFF
        assert DTCStatusMask.CONFIRMED == 0x08
        assert DTCStatusMask.PENDING == 0x04
