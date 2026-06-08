"""
uds_client.py
-------------
UDS (Unified Diagnostic Services / ISO 14229) client built on top of CANInterface.

Implements the most common diagnostic services:
  - 0x10  DiagnosticSessionControl
  - 0x11  ECUReset
  - 0x14  ClearDiagnosticInformation
  - 0x19  ReadDTCInformation
  - 0x22  ReadDataByIdentifier
  - 0x27  SecurityAccess

In simulated mode, the VehicleSimulator injects responses automatically.
In real-hardware mode, responses arrive from the physical ECU over CAN.
"""

import time
import logging
import struct
from enum import IntEnum
from dataclasses import dataclass
from typing import Optional

from framework.can_interface import CANInterface, CANMessage

logger = logging.getLogger(__name__)


class UDSService(IntEnum):
    DIAGNOSTIC_SESSION_CONTROL = 0x10
    ECU_RESET = 0x11
    CLEAR_DTC = 0x14
    READ_DTC = 0x19
    READ_DATA_BY_ID = 0x22
    SECURITY_ACCESS = 0x27


class DiagnosticSession(IntEnum):
    DEFAULT = 0x01
    EXTENDED = 0x03
    PROGRAMMING = 0x02


class DTCStatusMask(IntEnum):
    ALL = 0xFF
    CONFIRMED = 0x08
    PENDING = 0x04


@dataclass
class DTC:
    code: int
    status: int

    @property
    def code_str(self) -> str:
        """Format DTC as standard 5-char code e.g. P0A1B"""
        prefix_map = {0: "P", 1: "C", 2: "B", 3: "U"}
        prefix = prefix_map.get((self.code >> 14) & 0x3, "P")
        digits = self.code & 0x3FFF
        return f"{prefix}{digits:04X}"

    def __repr__(self):
        return f"DTC({self.code_str}, status=0x{self.status:02X})"


class UDSProtocolError(Exception):
    """Raised when the response payload is malformed or the SID is unexpected."""


class UDSNegativeResponse(Exception):
    NRC_CODES = {
        0x10: "generalReject",
        0x11: "serviceNotSupported",
        0x12: "subFunctionNotSupported",
        0x13: "incorrectMessageLengthOrInvalidFormat",
        0x22: "conditionsNotCorrect",
        0x24: "requestSequenceError",
        0x31: "requestOutOfRange",
        0x33: "securityAccessDenied",
        0x35: "invalidKey",
        0x36: "exceededNumberOfAttempts",
        0x37: "requiredTimeDelayNotExpired",
        0x78: "requestCorrectlyReceivedResponsePending",
    }

    def __init__(self, service: int, nrc: int):
        self.service = service
        self.nrc = nrc
        desc = self.NRC_CODES.get(nrc, "unknown")
        super().__init__(f"Negative response for service 0x{service:02X}: 0x{nrc:02X} ({desc})")


class UDSClient:
    """
    UDS client that communicates over a CANInterface.

    Args:
        can: CANInterface instance
        request_id: CAN arbitration ID for outgoing requests (e.g. 0x7E0 for BMS)
        response_id: CAN arbitration ID for incoming responses (e.g. 0x7E8 for BMS)
        timeout: Response timeout in seconds
    """

    NEGATIVE_RESPONSE_SID = 0x7F

    def __init__(
        self,
        can: CANInterface,
        request_id: int = 0x7E0,
        response_id: int = 0x7E8,
        timeout: float = 2.0,
    ):
        self.can = can
        self.request_id = request_id
        self.response_id = response_id
        self.timeout = timeout
        self._session = DiagnosticSession.DEFAULT

    def _send_request(self, data: bytes):
        """Send a UDS request frame over CAN."""
        # Prepend ISO-TP single-frame length byte for payloads <= 7 bytes
        if len(data) <= 7:
            frame = bytes([len(data)]) + data
        else:
            raise NotImplementedError("Multi-frame ISO-TP not implemented in this prototype")
        logger.debug(f"UDS TX 0x{self.request_id:03X}: {frame.hex()}")
        self.can.send(self.request_id, frame)

    def _recv_response(self, expected_sid: int | None = None) -> bytes:
        """Wait for a UDS response and strip ISO-TP framing.

        Args:
            expected_sid: If provided, validate that the positive-response SID
                          matches ``expected_sid + 0x40``.
        """
        msg = self.can.recv(timeout=self.timeout)
        if msg is None:
            raise TimeoutError(f"No UDS response from 0x{self.response_id:03X} within {self.timeout}s")
        logger.debug(f"UDS RX 0x{self.response_id:03X}: {msg.data.hex()}")
        payload = msg.data[1:]  # strip ISO-TP length byte
        if len(payload) == 0:
            raise UDSProtocolError(
                f"Empty payload in response from 0x{self.response_id:03X}"
            )
        if payload[0] == self.NEGATIVE_RESPONSE_SID:
            if len(payload) < 3:
                raise UDSProtocolError(
                    f"Truncated negative response ({len(payload)} bytes) "
                    f"from 0x{self.response_id:03X}"
                )
            raise UDSNegativeResponse(service=payload[1], nrc=payload[2])
        if expected_sid is not None:
            expected = expected_sid + 0x40
            if payload[0] != expected:
                raise UDSProtocolError(
                    f"Unexpected response SID 0x{payload[0]:02X} "
                    f"(expected 0x{expected:02X}) from 0x{self.response_id:03X}"
                )
        return payload

    # -------------------------------------------------------------------------
    # UDS Services
    # -------------------------------------------------------------------------

    def change_session(self, session: DiagnosticSession = DiagnosticSession.EXTENDED) -> bool:
        """0x10 — DiagnosticSessionControl"""
        self._send_request(bytes([UDSService.DIAGNOSTIC_SESSION_CONTROL, session]))
        resp = self._recv_response(expected_sid=UDSService.DIAGNOSTIC_SESSION_CONTROL)
        self._session = session
        return True

    def ecu_reset(self, reset_type: int = 0x01) -> bool:
        """0x11 — ECUReset (0x01=hard, 0x02=key off/on, 0x03=soft)"""
        self._send_request(bytes([UDSService.ECU_RESET, reset_type]))
        self._recv_response(expected_sid=UDSService.ECU_RESET)
        return True

    def read_data_by_id(self, did: int) -> bytes:
        """0x22 — ReadDataByIdentifier. Returns raw payload bytes."""
        did_bytes = did.to_bytes(2, "big")
        self._send_request(bytes([UDSService.READ_DATA_BY_ID]) + did_bytes)
        resp = self._recv_response(expected_sid=UDSService.READ_DATA_BY_ID)
        # Response: [0x62, DID_high, DID_low, data...]
        if len(resp) < 3:
            raise UDSProtocolError(
                f"ReadDataByIdentifier response too short ({len(resp)} bytes) "
                f"for DID 0x{did:04X}"
            )
        return resp[3:]

    def read_dtcs(self, status_mask: int = DTCStatusMask.ALL) -> list[DTC]:
        """0x19 — ReadDTCInformation (subfunction 0x02: reportDTCByStatusMask)"""
        self._send_request(bytes([UDSService.READ_DTC, 0x02, status_mask]))
        resp = self._recv_response(expected_sid=UDSService.READ_DTC)
        if len(resp) < 3:
            raise UDSProtocolError(
                f"ReadDTCInformation response too short ({len(resp)} bytes)"
            )
        # Response: [0x59, 0x02, status_availability_mask, DTC1_b0, DTC1_b1, DTC1_b2, status, ...]
        dtcs = []
        data = resp[3:]  # skip SID+0x40, subfunction, mask byte
        if len(data) % 4 != 0:
            logger.warning(
                "DTC payload length %d is not a multiple of 4; "
                "trailing %d bytes ignored",
                len(data), len(data) % 4,
            )
        for i in range(0, len(data) - 3, 4):
            code = int.from_bytes(data[i:i+3], "big")
            status = data[i+3]
            dtcs.append(DTC(code=code, status=status))
        return dtcs

    def clear_dtcs(self, group: int = 0xFFFFFF) -> bool:
        """0x14 — ClearDiagnosticInformation"""
        group_bytes = group.to_bytes(3, "big")
        self._send_request(bytes([UDSService.CLEAR_DTC]) + group_bytes)
        self._recv_response(expected_sid=UDSService.CLEAR_DTC)
        return True

    def security_access_request_seed(self, level: int = 0x01) -> bytes:
        """0x27 — SecurityAccess step 1: request seed"""
        self._send_request(bytes([UDSService.SECURITY_ACCESS, level]))
        resp = self._recv_response(expected_sid=UDSService.SECURITY_ACCESS)
        if len(resp) < 2:
            raise UDSProtocolError(
                f"SecurityAccess seed response too short ({len(resp)} bytes)"
            )
        return resp[2:]  # seed bytes

    def security_access_send_key(self, level: int = 0x02, key: bytes = b"") -> bool:
        """0x27 — SecurityAccess step 2: send computed key"""
        self._send_request(bytes([UDSService.SECURITY_ACCESS, level]) + key)
        self._recv_response(expected_sid=UDSService.SECURITY_ACCESS)
        return True

    @property
    def current_session(self) -> DiagnosticSession:
        return self._session
