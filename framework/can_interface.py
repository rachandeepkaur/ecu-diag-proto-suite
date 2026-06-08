"""
can_interface.py
----------------
Abstraction over python-can that supports both real SocketCAN hardware
and a pure-Python simulated backend for CI/HIL testing.

The simulated bus uses per-arbitration-ID queues so the VehicleSimulator
and UDS clients don't race over a shared recv queue.
"""

import os
import time
import queue
import logging
from dataclasses import dataclass, field
from typing import Optional, Callable

logger = logging.getLogger(__name__)


@dataclass
class CANMessage:
    arbitration_id: int
    data: bytes
    timestamp: float = field(default_factory=time.time)
    is_extended_id: bool = False

    def __repr__(self):
        hex_data = " ".join(f"{b:02X}" for b in self.data)
        return f"CANMessage(id=0x{self.arbitration_id:03X}, data=[{hex_data}])"


class SimulatedCANBus:
    """
    Pure-Python CAN bus simulator.

    Maintains two sets of queues:
      - _ecu_queues:    keyed by ECU *request* ID — messages sent by the test client
                        destined for a specific ECU (simulator reads from here)
      - _client_queues: keyed by ECU *response* ID — messages injected by the simulator
                        (UDS clients read from here)
    """

    def __init__(self):
        self._sent: list[CANMessage] = []
        # request_id → queue  (simulator reads these)
        self._ecu_queues: dict[int, queue.Queue] = {}
        # response_id → queue  (clients read these)
        self._client_queues: dict[int, queue.Queue] = {}

    def register_ecu(self, request_id: int, response_id: int):
        """Called by VehicleSimulator to set up routing for an ECU."""
        self._ecu_queues[request_id] = queue.Queue()
        self._client_queues[response_id] = queue.Queue()

    # --- called by UDS clients ---

    def send(self, msg: CANMessage):
        """Client → ECU: route to the matching ecu queue."""
        self._sent.append(msg)
        logger.debug(f"[SIM] TX: {msg}")
        q = self._ecu_queues.get(msg.arbitration_id)
        if q is not None:
            q.put(msg)
        else:
            logger.warning(f"[SIM] No ECU registered for 0x{msg.arbitration_id:03X}")

    def recv_for_client(self, response_id: int, timeout: float = 1.0) -> Optional[CANMessage]:
        """Client reads a response addressed to it."""
        q = self._client_queues.get(response_id)
        if q is None:
            return None
        try:
            return q.get(timeout=timeout)
        except queue.Empty:
            return None

    # --- called by VehicleSimulator ---

    def recv_for_ecu(self, request_id: int, timeout: float = 0.01) -> Optional[CANMessage]:
        """Simulator reads a request destined for a specific ECU."""
        q = self._ecu_queues.get(request_id)
        if q is None:
            return None
        try:
            return q.get(timeout=timeout)
        except queue.Empty:
            return None

    def inject_response(self, msg: CANMessage):
        """Simulator → client: put on the client response queue."""
        logger.debug(f"[SIM] RX inject: {msg}")
        q = self._client_queues.get(msg.arbitration_id)
        if q is not None:
            q.put(msg)
        else:
            logger.warning(f"[SIM] No client queue for response_id 0x{msg.arbitration_id:03X}")

    @property
    def sent_messages(self) -> list[CANMessage]:
        return list(self._sent)

    def clear_sent(self):
        self._sent.clear()

    def shutdown(self):
        pass


class CANInterface:
    """
    Unified CAN interface. Wraps either real python-can hardware bus
    or SimulatedCANBus depending on environment configuration.
    """

    def __init__(
        self,
        channel: Optional[str] = None,
        interface: Optional[str] = None,
        bitrate: int = 500_000,
        response_id: Optional[int] = None,
    ):
        self._simulated = channel is None and os.getenv("CAN_INTERFACE") is None
        self._response_id = response_id

        if self._simulated:
            logger.info("CAN interface: using simulated bus (no hardware)")
            self._bus = SimulatedCANBus()
        else:
            try:
                import can
                real_channel = channel or os.getenv("CAN_INTERFACE", "can0")
                real_iface = interface or os.getenv("CAN_INTERFACE_TYPE", "socketcan")
                self._bus = can.Bus(
                    channel=real_channel,
                    interface=real_iface,
                    bitrate=bitrate,
                )
                logger.info(f"CAN interface: connected to {real_channel} ({real_iface})")
            except ImportError:
                raise RuntimeError("python-can not installed. Run: pip install python-can")
            except Exception as e:
                raise RuntimeError(f"Failed to open CAN interface: {e}")

    def send(self, arbitration_id: int, data: bytes):
        if not 0x000 <= arbitration_id <= 0x7FF:
            raise ValueError(
                f"CAN arbitration_id 0x{arbitration_id:X} out of 11-bit range (0x000–0x7FF)"
            )
        if len(data) > 8:
            raise ValueError(
                f"CAN data length {len(data)} exceeds maximum of 8 bytes"
            )
        msg = CANMessage(arbitration_id=arbitration_id, data=data)
        if self._simulated:
            self._bus.send(msg)
        else:
            import can
            self._bus.send(can.Message(arbitration_id=arbitration_id, data=data, is_extended_id=False))

    def recv(self, timeout: float = 1.0) -> Optional[CANMessage]:
        """Receive a response addressed to this client's response_id."""
        if self._simulated:
            if self._response_id is None:
                raise RuntimeError(
                    "Cannot recv on a simulated CANInterface without a response_id. "
                    "Pass response_id to the constructor or set _response_id before calling recv."
                )
            return self._bus.recv_for_client(self._response_id, timeout=timeout)
        else:
            raw = self._bus.recv(timeout=timeout)
            if raw is None:
                return None
            return CANMessage(
                arbitration_id=raw.arbitration_id,
                data=bytes(raw.data),
                timestamp=raw.timestamp,
            )

    def recv_for_ecu(self, request_id: int, timeout: float = 0.01) -> Optional[CANMessage]:
        """Used by VehicleSimulator to poll for incoming requests."""
        if self._simulated:
            return self._bus.recv_for_ecu(request_id, timeout=timeout)
        return None

    def inject_response(self, msg: CANMessage):
        """Only valid in simulated mode. Feeds a response into the client recv queue."""
        if not self._simulated:
            raise RuntimeError("inject_response only available in simulated mode")
        self._bus.inject_response(msg)

    def register_ecu(self, request_id: int, response_id: int):
        """Register an ECU's ID pair on the simulated bus (called by VehicleSimulator)."""
        if self._simulated:
            self._bus.register_ecu(request_id, response_id)

    @property
    def is_simulated(self) -> bool:
        return self._simulated

    @property
    def sent_messages(self) -> list[CANMessage]:
        if self._simulated:
            return self._bus.sent_messages
        return []

    def shutdown(self):
        if hasattr(self._bus, 'shutdown'):
            try:
                self._bus.shutdown()
            except Exception:
                logger.exception("Error during CAN bus shutdown")
