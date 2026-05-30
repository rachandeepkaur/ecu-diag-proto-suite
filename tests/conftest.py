"""
conftest.py
-----------
Shared pytest fixtures for the diagnostic test suite.
"""

import pytest
from framework.can_interface import CANInterface
from framework.uds_client import UDSClient, DiagnosticSession
from framework.vehicle_simulator import VehicleSimulator


@pytest.fixture(scope="function")
def can_bus():
    """Shared simulated CAN bus (all ECUs and clients share one bus instance)."""
    iface = CANInterface()
    yield iface
    iface.shutdown()


@pytest.fixture(scope="function")
def simulator(can_bus):
    """Running VehicleSimulator backed by the simulated CAN bus."""
    sim = VehicleSimulator(can_bus)
    sim.start()
    yield sim
    sim.stop()


@pytest.fixture(scope="function")
def bms_client(can_bus, simulator):
    """UDS client for Battery Management System (0x7E0 req / 0x7E8 resp)."""
    # Create a client-side view of the bus that reads from the BMS response queue
    client_iface = CANInterface()
    client_iface._bus = can_bus._bus   # share the same underlying SimulatedCANBus
    client_iface._response_id = 0x7E8
    yield UDSClient(can=client_iface, request_id=0x7E0, response_id=0x7E8)


@pytest.fixture(scope="function")
def mcu_client(can_bus, simulator):
    """UDS client for Motor Controller (0x7E2 req / 0x7EA resp)."""
    client_iface = CANInterface()
    client_iface._bus = can_bus._bus
    client_iface._response_id = 0x7EA
    yield UDSClient(can=client_iface, request_id=0x7E2, response_id=0x7EA)


@pytest.fixture(scope="function")
def vcu_client(can_bus, simulator):
    """UDS client for Vehicle Control Unit (0x7E4 req / 0x7EC resp)."""
    client_iface = CANInterface()
    client_iface._bus = can_bus._bus
    client_iface._response_id = 0x7EC
    yield UDSClient(can=client_iface, request_id=0x7E4, response_id=0x7EC)
