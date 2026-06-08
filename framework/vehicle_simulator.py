"""
vehicle_simulator.py
--------------------
Hardware-in-the-loop (HIL) vehicle ECU simulator.

Each ECU runs its own polling loop in a daemon thread so requests and
responses don't contend over a shared queue.
"""

import os
import threading
import time
import struct
import logging
from dataclasses import dataclass, field
from typing import Optional

from framework.can_interface import CANInterface, CANMessage

logger = logging.getLogger(__name__)


@dataclass
class ECUState:
    name: str
    request_id: int
    response_id: int
    session: int = 0x01
    data_by_id: dict = field(default_factory=dict)
    active_dtcs: list = field(default_factory=list)
    security_seed: Optional[bytes] = None
    force_negative_response: bool = False
    nrc_code: int = 0x22
    response_delay: float = 0.0


class VehicleSimulator:
    NEGATIVE_RESPONSE_SID = 0x7F

    def __init__(self, can: CANInterface):
        if not can.is_simulated:
            raise RuntimeError("VehicleSimulator only works with simulated CANInterface")
        self.can = can
        self._running = False
        self._threads: list[threading.Thread] = []
        self._ecus: dict[int, ECUState] = {}
        self._setup_default_ecus()

    def _setup_default_ecus(self):
        bms = ECUState(name="BMS", request_id=0x7E0, response_id=0x7E8)
        bms.data_by_id = {
            0xF190: b"5YJ3E1EA1PF000001",
            0x0201: struct.pack(">H", 8520),
            0x0202: struct.pack(">H", 3920),
            0x0203: struct.pack(">b", 28),
            0x0204: struct.pack(">H", 980),
            0x0205: struct.pack(">H", 990),
        }
        self._ecus[bms.request_id] = bms

        mcu = ECUState(name="MCU", request_id=0x7E2, response_id=0x7EA)
        mcu.data_by_id = {
            0x0301: struct.pack(">H", 1200),
            0x0302: struct.pack(">b", 45),
            0x0303: struct.pack(">H", 2500),
            0x0304: struct.pack(">b", 0),
        }
        self._ecus[mcu.request_id] = mcu

        vcu = ECUState(name="VCU", request_id=0x7E4, response_id=0x7EC)
        vcu.data_by_id = {
            0x0401: struct.pack(">H", 6500),
            0x0402: struct.pack(">b", 1),
        }
        self._ecus[vcu.request_id] = vcu

        # Register all ECUs on the shared bus
        for ecu in self._ecus.values():
            self.can.register_ecu(ecu.request_id, ecu.response_id)

    # -------------------------------------------------------------------------
    # Fault injection API
    # -------------------------------------------------------------------------

    def _get_ecu(self, ecu_request_id: int) -> ECUState:
        """Look up an ECU by request ID, raising a clear error if unknown."""
        try:
            return self._ecus[ecu_request_id]
        except KeyError:
            registered = ", ".join(f"0x{k:03X}" for k in self._ecus)
            raise ValueError(
                f"No ECU registered for request ID 0x{ecu_request_id:03X}. "
                f"Registered ECUs: [{registered}]"
            ) from None

    def inject_dtc(self, ecu_request_id: int, dtc_code: int, status: int = 0x08):
        self._get_ecu(ecu_request_id).active_dtcs.append((dtc_code, status))

    def clear_dtcs(self, ecu_request_id: int):
        self._get_ecu(ecu_request_id).active_dtcs.clear()

    def set_data(self, ecu_request_id: int, did: int, value: bytes):
        self._get_ecu(ecu_request_id).data_by_id[did] = value

    def force_negative_response(self, ecu_request_id: int, nrc: int = 0x22):
        ecu = self._get_ecu(ecu_request_id)
        ecu.force_negative_response = True
        ecu.nrc_code = nrc

    def clear_forced_response(self, ecu_request_id: int):
        self._get_ecu(ecu_request_id).force_negative_response = False

    def set_response_delay(self, ecu_request_id: int, delay: float):
        self._get_ecu(ecu_request_id).response_delay = delay

    # -------------------------------------------------------------------------
    # Simulator loop — one thread per ECU
    # -------------------------------------------------------------------------

    def start(self):
        self._running = True
        ready_events = []
        for ecu in self._ecus.values():
            ev = threading.Event()
            ready_events.append(ev)
            t = threading.Thread(target=self._run_ecu, args=(ecu, ev), daemon=True)
            self._threads.append(t)
            t.start()
        for ev in ready_events:
            ev.wait(timeout=1.0)
        logger.info("[SIM] VehicleSimulator started (%d ECUs)", len(self._ecus))

    def stop(self):
        self._running = False
        for t in self._threads:
            t.join(timeout=1.0)
        self._threads.clear()

    def _run_ecu(self, ecu: ECUState, ready: threading.Event):
        ready.set()
        while self._running:
            try:
                msg = self.can.recv_for_ecu(ecu.request_id, timeout=0.01)
                if msg is None:
                    continue
                self._handle_request(ecu, msg)
            except Exception:
                logger.exception("[SIM] Unhandled error in %s ECU loop", ecu.name)

    def _handle_request(self, ecu: ECUState, msg: CANMessage):
        if len(msg.data) < 2:
            logger.warning(
                "[SIM] %s: dropped short frame (%d bytes) from 0x%03X",
                ecu.name, len(msg.data), msg.arbitration_id,
            )
            return
        if ecu.response_delay > 0:
            time.sleep(ecu.response_delay)
        if ecu.force_negative_response:
            self._send_negative(ecu, msg.data[1], ecu.nrc_code)
            return

        service = msg.data[1]
        dispatch = {
            0x10: self._handle_session_control,
            0x11: self._handle_ecu_reset,
            0x14: self._handle_clear_dtc,
            0x19: self._handle_read_dtc,
            0x22: self._handle_read_data,
            0x27: self._handle_security_access,
        }
        handler = dispatch.get(service)
        if handler:
            handler(ecu, msg)
        else:
            self._send_negative(ecu, service, 0x11)

    def _send_response(self, ecu: ECUState, payload: bytes):
        frame = bytes([len(payload)]) + payload
        self.can.inject_response(CANMessage(arbitration_id=ecu.response_id, data=frame))

    def _send_negative(self, ecu: ECUState, service: int, nrc: int):
        self._send_response(ecu, bytes([0x7F, service, nrc]))

    def _handle_session_control(self, ecu, msg):
        session = msg.data[2]
        ecu.session = session
        self._send_response(ecu, bytes([0x50, session, 0x00, 0x19, 0x01, 0xF4]))

    def _handle_ecu_reset(self, ecu, msg):
        reset_type = msg.data[2]
        ecu.session = 0x01
        self._send_response(ecu, bytes([0x51, reset_type]))

    def _handle_read_data(self, ecu, msg):
        did = int.from_bytes(msg.data[2:4], "big")
        value = ecu.data_by_id.get(did)
        if value is None:
            self._send_negative(ecu, 0x22, 0x31)
            return
        self._send_response(ecu, bytes([0x62]) + did.to_bytes(2, "big") + value)

    def _handle_read_dtc(self, ecu, msg):
        status_mask = msg.data[3] if len(msg.data) > 3 else 0xFF
        payload = bytes([0x59, 0x02, 0xFF])
        for code, status in ecu.active_dtcs:
            if status & status_mask:
                payload += code.to_bytes(3, "big") + bytes([status])
        self._send_response(ecu, payload)

    def _handle_clear_dtc(self, ecu, msg):
        ecu.active_dtcs.clear()
        self._send_response(ecu, bytes([0x54]))

    def _handle_security_access(self, ecu, msg):
        level = msg.data[2]
        if level % 2 == 1:
            seed = os.urandom(4)
            ecu.security_seed = seed
            self._send_response(ecu, bytes([0x67, level]) + seed)
        else:
            client_key = msg.data[3:7] if len(msg.data) > 3 else b""
            expected_key = bytes([b ^ 0xFF for b in ecu.security_seed]) if ecu.security_seed else b""
            if client_key != expected_key:
                self._send_negative(ecu, 0x27, 0x35)  # invalidKey
                return
            ecu.security_seed = None
            self._send_response(ecu, bytes([0x67, level]))
