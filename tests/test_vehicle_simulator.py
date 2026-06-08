"""
test_vehicle_simulator.py
-------------------------
Unit tests for VehicleSimulator edge cases not covered by integration tests.

Covers:
  - Simulator refuses non-simulated CANInterface
  - Unsupported service returns serviceNotSupported NRC
  - Short messages (< 2 bytes) are ignored
  - ECU state manipulation (clear_dtcs, set_data)
"""

import struct
import time
import pytest

from framework.can_interface import CANInterface, CANMessage
from framework.vehicle_simulator import VehicleSimulator, ECUState
from framework.uds_client import UDSClient, UDSNegativeResponse


# =============================================================================
# Constructor validation
# =============================================================================

class TestVehicleSimulatorInit:

    def test_raises_on_non_simulated_interface(self):
        """VehicleSimulator should refuse a non-simulated CANInterface."""
        iface = CANInterface()
        iface._simulated = False
        with pytest.raises(RuntimeError, match="simulated"):
            VehicleSimulator(iface)


# =============================================================================
# Unsupported services
# =============================================================================

class TestVehicleSimulatorUnsupportedService:

    def test_unsupported_service_returns_nrc_0x11(self, can_bus, simulator):
        """Sending an unsupported UDS service should trigger NRC 0x11."""
        client_iface = CANInterface()
        client_iface._bus = can_bus._bus
        client_iface._response_id = 0x7E8
        client = UDSClient(can=client_iface, request_id=0x7E0, response_id=0x7E8)

        # Send a service ID that is not in the simulator's dispatch table (e.g. 0x2E WriteDataByIdentifier)
        with pytest.raises(UDSNegativeResponse) as exc_info:
            client._send_request(bytes([0x2E, 0x01, 0x02]))
            client._recv_response()
        assert exc_info.value.nrc == 0x11


# =============================================================================
# Short message handling
# =============================================================================

class TestVehicleSimulatorShortMessage:

    def test_short_message_ignored(self, can_bus, simulator):
        """Messages shorter than 2 bytes should be silently ignored (no crash)."""
        # Send a 1-byte message directly to the bus
        msg = CANMessage(arbitration_id=0x7E0, data=b"\x01")
        can_bus._bus.send(msg)
        # Give the simulator time to process
        time.sleep(0.05)
        # Simulator should still be running (no crash)
        client_iface = CANInterface()
        client_iface._bus = can_bus._bus
        client_iface._response_id = 0x7E8
        client = UDSClient(can=client_iface, request_id=0x7E0, response_id=0x7E8)
        # Normal operation should still work
        result = client.change_session(0x03)
        assert result is True


# =============================================================================
# ECU state — clear_dtcs via simulator API
# =============================================================================

class TestVehicleSimulatorStateManipulation:

    def test_clear_dtcs_removes_all(self, can_bus, simulator):
        """clear_dtcs on the simulator should empty the DTC list."""
        simulator.inject_dtc(0x7E0, 0xC10A01, status=0x08)
        simulator.inject_dtc(0x7E0, 0xC10B02, status=0x08)
        simulator.clear_dtcs(0x7E0)

        client_iface = CANInterface()
        client_iface._bus = can_bus._bus
        client_iface._response_id = 0x7E8
        client = UDSClient(can=client_iface, request_id=0x7E0, response_id=0x7E8)

        dtcs = client.read_dtcs()
        assert dtcs == []

    def test_set_data_updates_value(self, can_bus, simulator):
        """set_data should update the value returned by ReadDataByIdentifier."""
        new_value = struct.pack(">H", 9999)
        simulator.set_data(0x7E0, 0x0201, new_value)

        client_iface = CANInterface()
        client_iface._bus = can_bus._bus
        client_iface._response_id = 0x7E8
        client = UDSClient(can=client_iface, request_id=0x7E0, response_id=0x7E8)

        raw = client.read_data_by_id(0x0201)
        assert struct.unpack(">H", raw)[0] == 9999


# =============================================================================
# ECUState dataclass
# =============================================================================

class TestECUState:

    def test_defaults(self):
        """ECUState should have sensible defaults."""
        state = ECUState(name="TEST", request_id=0x700, response_id=0x708)
        assert state.session == 0x01
        assert state.data_by_id == {}
        assert state.active_dtcs == []
        assert state.force_negative_response is False
        assert state.nrc_code == 0x22
        assert state.response_delay == 0.0
