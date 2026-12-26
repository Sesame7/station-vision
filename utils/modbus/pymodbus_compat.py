"""Compatibility helpers for pymodbus 3.x imports and APIs."""

from __future__ import annotations

import importlib
from typing import TYPE_CHECKING, Any, TypeAlias


def _import_attr(module_name: str, attr_name: str) -> Any | None:
    try:
        module = importlib.import_module(module_name)
    except ImportError:
        return None
    return getattr(module, attr_name, None)


def _first_attr(candidates: list[tuple[str, str]], label: str) -> Any:
    for module_name, attr_name in candidates:
        value = _import_attr(module_name, attr_name)
        if value is not None:
            return value
    raise ImportError(f"pymodbus missing {label}; tried {candidates!r}")


ExcCodes = _import_attr("pymodbus.constants", "ExcCodes")
ExceptionResponse = _import_attr("pymodbus.pdu", "ExceptionResponse")
ModbusSequentialDataBlock = _first_attr(
    [
        ("pymodbus.datastore", "ModbusSequentialDataBlock"),
        ("pymodbus.datastore.store", "ModbusSequentialDataBlock"),
    ],
    "ModbusSequentialDataBlock",
)
ModbusServerContext = _first_attr(
    [
        ("pymodbus.datastore", "ModbusServerContext"),
        ("pymodbus.datastore.context", "ModbusServerContext"),
    ],
    "ModbusServerContext",
)
ModbusTcpServer = _first_attr(
    [
        ("pymodbus.server", "ModbusTcpServer"),
        ("pymodbus.server.async_io", "ModbusTcpServer"),
    ],
    "ModbusTcpServer",
)

ModbusDeviceContext = _first_attr(
    [
        ("pymodbus.datastore", "ModbusDeviceContext"),
        ("pymodbus.datastore", "ModbusSlaveContext"),
    ],
    "ModbusDeviceContext/ModbusSlaveContext",
)

if TYPE_CHECKING:
    try:
        from pymodbus.datastore import ModbusDeviceContext as _ModbusDeviceContextType  # type: ignore[reportAttributeAccessIssue]
    except ImportError:
        from pymodbus.datastore import ModbusSlaveContext as _ModbusDeviceContextType  # type: ignore[reportAttributeAccessIssue]
    try:
        from pymodbus.datastore import ModbusServerContext as _ModbusServerContextType  # type: ignore[reportAttributeAccessIssue]
    except ImportError:
        from pymodbus.datastore.context import (
            ModbusServerContext as _ModbusServerContextType,
        )  # type: ignore[reportAttributeAccessIssue]
    try:
        from pymodbus.server import ModbusTcpServer as _ModbusTcpServerType  # type: ignore[reportAttributeAccessIssue]
    except ImportError:
        from pymodbus.server.async_io import ModbusTcpServer as _ModbusTcpServerType  # type: ignore[reportAttributeAccessIssue]
    ModbusDeviceContextType: TypeAlias = _ModbusDeviceContextType
    ModbusServerContextType: TypeAlias = _ModbusServerContextType
    ModbusTcpServerType: TypeAlias = _ModbusTcpServerType
else:
    ModbusDeviceContextType: TypeAlias = Any
    ModbusServerContextType: TypeAlias = Any
    ModbusTcpServerType: TypeAlias = Any


def is_modbus_exception(value: object) -> bool:
    if ExceptionResponse is not None and isinstance(value, ExceptionResponse):
        return True
    return bool(ExcCodes is not None and isinstance(value, ExcCodes))


def build_modbus_server_context(device_ctx: Any) -> Any:
    try:
        return ModbusServerContext(devices=device_ctx, single=True)
    except TypeError:
        return ModbusServerContext(slaves=device_ctx, single=True)


__all__ = [
    "ExcCodes",
    "ExceptionResponse",
    "ModbusDeviceContext",
    "ModbusDeviceContextType",
    "ModbusSequentialDataBlock",
    "ModbusServerContext",
    "ModbusServerContextType",
    "ModbusTcpServer",
    "ModbusTcpServerType",
    "build_modbus_server_context",
    "is_modbus_exception",
]
