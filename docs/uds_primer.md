# UDS Protocol Primer

UDS (Unified Diagnostic Services) is defined in ISO 14229 and is the standard diagnostic protocol used by virtually all modern vehicle OEMs.

## How it works

UDS runs on top of CAN via the ISO-TP (ISO 15765-2) transport layer. Each ECU has two CAN IDs:

| Direction | ID example | Purpose |
|---|---|---|
| Request (tester → ECU) | 0x7E0 | Diagnostic tool sends commands |
| Response (ECU → tester) | 0x7E8 | ECU sends data or acknowledgement |

The response ID is conventionally request ID + 0x08.

## Key services

| SID | Name | What it does |
|---|---|---|
| 0x10 | DiagnosticSessionControl | Switch between default, extended, and programming sessions |
| 0x11 | ECUReset | Reboot the ECU (hard, soft, key-off/on) |
| 0x14 | ClearDiagnosticInformation | Clear stored fault codes |
| 0x19 | ReadDTCInformation | Read stored Diagnostic Trouble Codes |
| 0x22 | ReadDataByIdentifier | Read any sensor value or calibration data via a 2-byte DID |
| 0x27 | SecurityAccess | Unlock ECU for programming via seed/key challenge |

## Request/response structure

A simple ReadDataByIdentifier request:
```
[ISO-TP length] [SID 0x22] [DID high byte] [DID low byte]
       03           22           02              01
```

Positive response (SID + 0x40):
```
[length] [0x62] [DID high] [DID low] [data bytes...]
   05      62      02         01        XX XX
```

Negative response:
```
[length] [0x7F] [requested SID] [NRC code]
   03      7F         22            31
```

## Common NRC codes

| Code | Meaning |
|---|---|
| 0x11 | serviceNotSupported |
| 0x22 | conditionsNotCorrect |
| 0x31 | requestOutOfRange (unknown DID) |
| 0x33 | securityAccessDenied |
| 0x78 | responsePending (ECU is busy, retry) |

## Diagnostic sessions

- **Default (0x01)**: Basic reads only. Available without any special access.
- **Extended (0x03)**: Full read/write access to DIDs, DTC management.
- **Programming (0x02)**: Firmware flashing. Requires security access first.

## Resources

- ISO 14229 — the full UDS standard
- [python-can](https://python-can.readthedocs.io/) — open-source Python CAN library
- [udsoncan](https://udsoncan.readthedocs.io/) — Python UDS implementation
- Vector CANdb++ / CANalyzer — industry tools for CAN analysis
