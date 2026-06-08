"""
helpers.py
----------
Shared test utilities for the diagnostic test suite.

Eliminates duplicated patterns for:
  - Reading DID values with struct unpacking
  - DTC injection / assertion / clearing cycles
  - Negative response verification
  - Client fixture creation
"""

import struct

import pytest
from framework.can_interface import CANInterface
from framework.uds_client import UDSClient, UDSNegativeResponse


# ---------------------------------------------------------------------------
# DID read helpers — replace repeated read_data_by_id + struct.unpack calls
# ---------------------------------------------------------------------------

def read_uint16(client: UDSClient, did: int) -> int:
    """Read a 16-bit unsigned value from *did*."""
    raw = client.read_data_by_id(did)
    return struct.unpack(">H", raw)[0]


def read_int8(client: UDSClient, did: int) -> int:
    """Read an 8-bit signed value from *did*."""
    raw = client.read_data_by_id(did)
    return struct.unpack(">b", raw)[0]


# ---------------------------------------------------------------------------
# DTC assertion helpers
# ---------------------------------------------------------------------------

def assert_dtc_present(client: UDSClient, simulator, ecu_request_id: int,
                       dtc_code: int, status: int = 0x08, status_mask: int = 0xFF):
    """Inject a DTC, read back, and assert it appears in the list."""
    simulator.inject_dtc(ecu_request_id, dtc_code, status=status)
    dtcs = client.read_dtcs(status_mask=status_mask)
    codes = [d.code for d in dtcs]
    assert dtc_code in codes, f"Expected DTC 0x{dtc_code:06X} in {dtcs}"


def assert_dtcs_clearable(client: UDSClient, simulator, ecu_request_id: int,
                          dtc_codes: list[int]):
    """Inject *dtc_codes*, clear all, and verify the list is empty."""
    for code in dtc_codes:
        simulator.inject_dtc(ecu_request_id, code, status=0x08)
    result = client.clear_dtcs()
    assert result is True
    dtcs = client.read_dtcs()
    assert dtcs == [], f"Expected empty DTC list after clear, got: {dtcs}"


# ---------------------------------------------------------------------------
# Negative-response helpers
# ---------------------------------------------------------------------------

def assert_negative_response(client: UDSClient, simulator, ecu_request_id: int,
                             did: int, nrc: int):
    """Force a negative response on the ECU, verify it propagates, then clean up."""
    simulator.force_negative_response(ecu_request_id, nrc=nrc)
    try:
        with pytest.raises(UDSNegativeResponse) as exc_info:
            client.read_data_by_id(did)
        assert exc_info.value.nrc == nrc
    finally:
        simulator.clear_forced_response(ecu_request_id)


def assert_invalid_did_rejected(client: UDSClient, did: int = 0xFFFF):
    """Reading an undefined DID should produce NRC 0x31 (requestOutOfRange)."""
    with pytest.raises(UDSNegativeResponse) as exc_info:
        client.read_data_by_id(did)
    assert exc_info.value.nrc == 0x31


# ---------------------------------------------------------------------------
# Fixture factory — eliminates duplicated client-creation boilerplate
# ---------------------------------------------------------------------------

def make_ecu_client(can_bus: CANInterface, request_id: int,
                    response_id: int) -> UDSClient:
    """Create a :class:`UDSClient` that shares the underlying simulated bus."""
    client_iface = CANInterface()
    client_iface._bus = can_bus._bus
    client_iface._response_id = response_id
    return UDSClient(can=client_iface, request_id=request_id,
                     response_id=response_id)
