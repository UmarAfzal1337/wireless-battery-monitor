"""Device battery protocol implementations across major global and Chinese wireless brands."""

from .attack_shark_x85 import AttackSharkX85Provider
from .bluetooth import BluetoothBatteryProvider
from .chinese_oem import ChineseOemProvider
from .controllers import ControllersProvider
from .eweadn import EweadnProvider
from .gaming_brands import GamingBrandsProvider
from .glorious import GloriousMouseProvider
from .logitech import LogitechHidppProvider
from .rawm import RawmMouseProvider
from .razer import RazerPeripheralProvider

__all__ = [
    "GloriousMouseProvider",
    "AttackSharkX85Provider",
    "LogitechHidppProvider",
    "RazerPeripheralProvider",
    "ChineseOemProvider",
    "RawmMouseProvider",
    "EweadnProvider",
    "GamingBrandsProvider",
    "ControllersProvider",
    "BluetoothBatteryProvider",
]
