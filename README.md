# Tesla Onboard Diagnostic Firmware Test Automation Suite

A Python-based automated testing framework for validating vehicle-side diagnostic routines using the UDS (Unified Diagnostic Services / ISO 14229) protocol over simulated CAN bus communication.

This project demonstrates how to catch firmware regressions in onboard diagnostic routines before they reach production vehicles or Tesla Service Centers.

---

## Project Structure

```
tesla-diag-test/
├── framework/
│   ├── uds_client.py        # UDS protocol client (simulated)
│   ├── can_interface.py     # CAN bus interface abstraction
│   ├── vehicle_simulator.py # Hardware-in-the-loop vehicle simulator
│   └── reporter.py          # Test result reporting
├── tests/
│   ├── test_battery.py      # Battery management diagnostic tests
│   ├── test_motor.py        # Motor controller diagnostic tests
│   ├── test_ecu_comms.py    # ECU communication diagnostic tests
│   └── conftest.py          # Shared pytest fixtures
├── fixtures/
│   └── dtc_definitions.json # Diagnostic Trouble Code reference data
├── reports/                 # Auto-generated test reports
├── docs/
│   └── uds_primer.md        # UDS protocol reference
├── requirements.txt
├── pytest.ini
└── README.md
```

---

## Key Concepts

### UDS (Unified Diagnostic Services)
UDS is the ISO 14229 standard used by virtually all modern OEMs (including Tesla) for diagnostic communication. It defines services like:
- `0x10` — DiagnosticSessionControl (switch between default/extended/programming sessions)
- `0x22` — ReadDataByIdentifier (read sensor values, VIN, calibration data)
- `0x19` — ReadDTCInformation (read stored fault codes)
- `0x14` — ClearDiagnosticInformation (clear fault codes)
- `0x27` — SecurityAccess (unlock ECUs for programming)

### CAN Bus
Controller Area Network — the communication backbone inside every modern vehicle. ECUs broadcast messages with IDs and payloads. UDS runs on top of CAN via the ISO-TP (ISO 15765-2) transport layer.

### Hardware-in-the-Loop (HIL)
Testing without a real vehicle by simulating ECU responses. This framework includes a `VehicleSimulator` that mimics ECU behavior so tests run in CI without hardware.

---

## Setup

```bash
# Clone and install
git clone https://github.com/yourusername/tesla-diag-test.git
cd tesla-diag-test
pip install -e .   # or: pip install -r requirements.txt

# Run all tests (simulated mode — no hardware needed)
pytest

# Run with HTML report
pytest --html=reports/report.html --self-contained-html

# Run a specific test module
pytest tests/test_battery.py -v

# Run only tests tagged for a specific ECU
pytest -m battery -v
```

---

## Running Against Real Hardware

Set the environment variable to switch from simulated to real CAN interface:

```bash
export CAN_INTERFACE=can0          # real SocketCAN interface
export CAN_BITRATE=500000          # 500 kbps (common for Tesla CAN)
export VEHICLE_TARGET_ECU=0x7E0    # Battery Management System ECU ID
pytest tests/ -v
```

Requires a PEAK, Kvaser, or SocketCAN-compatible USB-CAN adapter.

---

## Test Coverage

| Module | Routines Tested | Pass/Fail |
|---|---|---|
| Battery Management System | SOC read, cell voltage, temp sensors, fault codes | ✅ |
| Motor Controller | RPM read, thermal state, torque limits, fault codes | ✅ |
| ECU Communications | Session negotiation, security access, multi-ECU broadcast | ✅ |

---

## CI Integration

Add to your GitHub Actions workflow:

```yaml
- name: Run diagnostic tests
  run: |
    pip install -r requirements.txt
    pytest --html=reports/report.html --self-contained-html
- name: Upload test report
  uses: actions/upload-artifact@v3
  with:
    name: diagnostic-report
    path: reports/report.html
```

---

## Extending the Framework

To add tests for a new ECU:

1. Create `tests/test_<ecu_name>.py`
2. Use the `uds_client` fixture from `conftest.py`
3. Add expected DTC definitions to `fixtures/dtc_definitions.json`
4. Tag tests with `@pytest.mark.<ecu_name>` for selective runs

---

## Tech Stack

- **Python 3.11+**
- **pytest** — test runner
- **python-can** — CAN bus interface (with simulated backend)
- **udsoncan** — UDS protocol implementation
- **pytest-html** — HTML test reports
- **rich** — terminal output formatting

---

## References

- ISO 14229 (UDS Standard)
- ISO 15765-2 (ISO-TP over CAN)
- [python-can docs](https://python-can.readthedocs.io/)
- [udsoncan docs](https://udsoncan.readthedocs.io/)
