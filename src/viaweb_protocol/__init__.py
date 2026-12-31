"""API pública do Viaweb Protocol.

O arquivo principal do protocolo se chama ``viaweb-protocol.py`` por
compatibilidade com a organização do projeto. Como o hífen não é válido em um
import Python convencional, ele é carregado internamente como ``_protocol``.
"""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys

_MODULE_NAME = f"{__name__}._protocol"
_MODULE_PATH = Path(__file__).with_name("viaweb-protocol.py")
_SPEC = spec_from_file_location(_MODULE_NAME, _MODULE_PATH)
if _SPEC is None or _SPEC.loader is None:
    raise ImportError(f"não foi possível carregar {_MODULE_PATH}")
_protocol = module_from_spec(_SPEC)
sys.modules[_MODULE_NAME] = _protocol
_SPEC.loader.exec_module(_protocol)

from ._protocol import (
    AlarmStatus,
    CommandResult,
    DataField,
    EventRecord,
    PartitionStatus,
    ProtocolError,
    ResourceInfo,
    ViawebClient,
    ViawebConfig,
    ViawebError,
    ZoneStatus,
)

__all__ = [
    "AlarmStatus",
    "CommandResult",
    "DataField",
    "EventRecord",
    "PartitionStatus",
    "ProtocolError",
    "ResourceInfo",
    "ViawebClient",
    "ViawebConfig",
    "ViawebError",
    "ZoneStatus",
]
