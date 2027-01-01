"""Device battery protocol implementations."""

from .attack_shark_x85 import AttackSharkX85Provider
from .bluetooth import BluetoothBatteryProvider
from .glorious import GloriousMouseProvider

__all__ = [
    "GloriousMouseProvider",
    "AttackSharkX85Provider",
    "BluetoothBatteryProvider",
]
