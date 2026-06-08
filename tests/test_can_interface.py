"""
test_can_interface.py
---------------------
Unit tests for the CAN interface layer (SimulatedCANBus and CANInterface).

Covers:
  - SimulatedCANBus routing and queue management
  - Sending to unregistered ECU (warning path)
  - Injecting to unregistered response queue
  - sent_messages property and clear_sent
  - CANInterface simulated mode send/recv
  - CANInterface inject_response validation
  - CANMessage repr
"""

import pytest

from framework.can_interface import CANInterface, CANMessage, SimulatedCANBus


# =============================================================================
# CANMessage
# =============================================================================

class TestCANMessage:

    def test_repr_format(self):
        """CANMessage repr should show hex-formatted ID and data."""
        msg = CANMessage(arbitration_id=0x7E0, data=b"\x02\x10\x03")
        r = repr(msg)
        assert "0x7E0" in r
        assert "02 10 03" in r

    def test_defaults(self):
        """CANMessage should have sensible defaults for timestamp and extended_id."""
        msg = CANMessage(arbitration_id=0x100, data=b"\x01")
        assert msg.is_extended_id is False
        assert msg.timestamp > 0


# =============================================================================
# SimulatedCANBus
# =============================================================================

class TestSimulatedCANBus:

    def test_register_and_send_recv(self):
        """Messages sent to a registered ECU should be receivable."""
        bus = SimulatedCANBus()
        bus.register_ecu(request_id=0x7E0, response_id=0x7E8)

        msg = CANMessage(arbitration_id=0x7E0, data=b"\x02\x10\x01")
        bus.send(msg)

        received = bus.recv_for_ecu(0x7E0, timeout=1.0)
        assert received is not None
        assert received.data == b"\x02\x10\x01"

    def test_send_to_unregistered_ecu(self):
        """Sending to an unregistered ECU should not raise but message is lost."""
        bus = SimulatedCANBus()
        msg = CANMessage(arbitration_id=0x999, data=b"\x01")
        # Should not raise
        bus.send(msg)
        # Message is still logged in sent list
        assert len(bus.sent_messages) == 1

    def test_inject_response_receivable_by_client(self):
        """Injected responses should appear in the client queue."""
        bus = SimulatedCANBus()
        bus.register_ecu(request_id=0x7E0, response_id=0x7E8)

        resp = CANMessage(arbitration_id=0x7E8, data=b"\x03\x50\x03\x00")
        bus.inject_response(resp)

        received = bus.recv_for_client(0x7E8, timeout=1.0)
        assert received is not None
        assert received.data == b"\x03\x50\x03\x00"

    def test_inject_response_to_unregistered_queue(self):
        """Injecting to a response_id with no registered client should not raise."""
        bus = SimulatedCANBus()
        resp = CANMessage(arbitration_id=0xABC, data=b"\x01")
        # Should not raise
        bus.inject_response(resp)

    def test_recv_for_client_unregistered_returns_none(self):
        """recv_for_client on an unregistered response_id should return None."""
        bus = SimulatedCANBus()
        result = bus.recv_for_client(0x7E8, timeout=0.01)
        assert result is None

    def test_recv_for_ecu_unregistered_returns_none(self):
        """recv_for_ecu on an unregistered request_id should return None."""
        bus = SimulatedCANBus()
        result = bus.recv_for_ecu(0x7E0, timeout=0.01)
        assert result is None

    def test_recv_for_ecu_timeout_returns_none(self):
        """recv_for_ecu with empty queue should return None after timeout."""
        bus = SimulatedCANBus()
        bus.register_ecu(request_id=0x7E0, response_id=0x7E8)
        result = bus.recv_for_ecu(0x7E0, timeout=0.01)
        assert result is None

    def test_recv_for_client_timeout_returns_none(self):
        """recv_for_client with empty queue should return None after timeout."""
        bus = SimulatedCANBus()
        bus.register_ecu(request_id=0x7E0, response_id=0x7E8)
        result = bus.recv_for_client(0x7E8, timeout=0.01)
        assert result is None

    def test_sent_messages_property(self):
        """sent_messages should return copies of all sent messages."""
        bus = SimulatedCANBus()
        bus.register_ecu(request_id=0x7E0, response_id=0x7E8)

        msg1 = CANMessage(arbitration_id=0x7E0, data=b"\x01")
        msg2 = CANMessage(arbitration_id=0x7E0, data=b"\x02")
        bus.send(msg1)
        bus.send(msg2)

        sent = bus.sent_messages
        assert len(sent) == 2
        assert sent[0].data == b"\x01"
        assert sent[1].data == b"\x02"

    def test_clear_sent(self):
        """clear_sent should empty the sent message log."""
        bus = SimulatedCANBus()
        bus.register_ecu(request_id=0x7E0, response_id=0x7E8)

        bus.send(CANMessage(arbitration_id=0x7E0, data=b"\x01"))
        assert len(bus.sent_messages) == 1

        bus.clear_sent()
        assert len(bus.sent_messages) == 0

    def test_shutdown_is_safe(self):
        """shutdown should not raise."""
        bus = SimulatedCANBus()
        bus.shutdown()


# =============================================================================
# CANInterface — simulated mode
# =============================================================================

class TestCANInterfaceSimulated:

    def test_default_is_simulated(self):
        """Without CAN_INTERFACE env or channel, interface should be simulated."""
        iface = CANInterface()
        assert iface.is_simulated is True

    def test_send_and_recv_via_interface(self):
        """CANInterface send/recv should work through the simulated bus."""
        iface = CANInterface(response_id=0x7E8)
        iface._bus.register_ecu(request_id=0x7E0, response_id=0x7E8)

        # Send a request
        iface.send(0x7E0, b"\x02\x10\x01")

        # Check it was queued for the ECU
        msg = iface._bus.recv_for_ecu(0x7E0, timeout=1.0)
        assert msg is not None
        assert msg.data == b"\x02\x10\x01"

    def test_recv_returns_injected_response(self):
        """recv should return messages injected via the simulated bus."""
        iface = CANInterface(response_id=0x7E8)
        iface._bus.register_ecu(request_id=0x7E0, response_id=0x7E8)

        # Inject a response
        resp = CANMessage(arbitration_id=0x7E8, data=b"\x03\x62\x02\x01")
        iface._bus.inject_response(resp)

        received = iface.recv(timeout=1.0)
        assert received is not None
        assert received.data == b"\x03\x62\x02\x01"

    def test_recv_timeout_returns_none(self):
        """recv with no data should return None after timeout."""
        iface = CANInterface(response_id=0x7E8)
        iface._bus.register_ecu(request_id=0x7E0, response_id=0x7E8)
        result = iface.recv(timeout=0.01)
        assert result is None

    def test_inject_response_in_simulated_mode(self):
        """inject_response should work in simulated mode."""
        iface = CANInterface(response_id=0x7E8)
        iface._bus.register_ecu(request_id=0x7E0, response_id=0x7E8)
        msg = CANMessage(arbitration_id=0x7E8, data=b"\x01\x50")
        iface.inject_response(msg)

        received = iface.recv(timeout=1.0)
        assert received is not None

    def test_register_ecu_in_simulated_mode(self):
        """register_ecu should create queues on the underlying bus."""
        iface = CANInterface()
        iface.register_ecu(0x7E4, 0x7EC)

        # After registration, we should be able to send/recv
        iface.send(0x7E4, b"\x01")
        msg = iface._bus.recv_for_ecu(0x7E4, timeout=1.0)
        assert msg is not None

    def test_sent_messages_in_simulated_mode(self):
        """sent_messages should return messages that were sent."""
        iface = CANInterface()
        iface._bus.register_ecu(request_id=0x7E0, response_id=0x7E8)
        iface.send(0x7E0, b"\x02\x10\x01")
        assert len(iface.sent_messages) == 1

    def test_recv_for_ecu_in_simulated_mode(self):
        """recv_for_ecu on CANInterface should delegate to the bus."""
        iface = CANInterface()
        iface._bus.register_ecu(request_id=0x7E0, response_id=0x7E8)
        iface.send(0x7E0, b"\x01")

        msg = iface.recv_for_ecu(0x7E0, timeout=1.0)
        assert msg is not None
        assert msg.data == b"\x01"

    def test_shutdown(self):
        """shutdown should not raise in simulated mode."""
        iface = CANInterface()
        iface.shutdown()


# =============================================================================
# CANInterface — non-simulated mode edge cases (mocked)
# =============================================================================

class TestCANInterfaceNonSimulatedEdges:

    def test_inject_response_raises_in_real_mode(self, monkeypatch):
        """inject_response should raise RuntimeError when not in simulated mode."""
        iface = CANInterface()
        # Force non-simulated
        iface._simulated = False
        msg = CANMessage(arbitration_id=0x7E8, data=b"\x01")
        with pytest.raises(RuntimeError, match="simulated mode"):
            iface.inject_response(msg)

    def test_sent_messages_empty_in_real_mode(self):
        """sent_messages should return empty list when not simulated."""
        iface = CANInterface()
        iface._simulated = False
        assert iface.sent_messages == []

    def test_recv_for_ecu_returns_none_in_real_mode(self):
        """recv_for_ecu should return None in non-simulated mode."""
        iface = CANInterface()
        iface._simulated = False
        result = iface.recv_for_ecu(0x7E0, timeout=0.01)
        assert result is None
