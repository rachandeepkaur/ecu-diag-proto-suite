"""
conftest.py
-----------
Shared pytest fixtures for the diagnostic test suite.
"""

import pytest
from framework.can_interface import CANInterface
from framework.vehicle_simulator import VehicleSimulator
from tests.helpers import make_ecu_client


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
    yield make_ecu_client(can_bus, request_id=0x7E0, response_id=0x7E8)


@pytest.fixture(scope="function")
def mcu_client(can_bus, simulator):
    """UDS client for Motor Controller (0x7E2 req / 0x7EA resp)."""
    yield make_ecu_client(can_bus, request_id=0x7E2, response_id=0x7EA)


@pytest.fixture(scope="function")
def vcu_client(can_bus, simulator):
    """UDS client for Vehicle Control Unit (0x7E4 req / 0x7EC resp)."""
    yield make_ecu_client(can_bus, request_id=0x7E4, response_id=0x7EC)
