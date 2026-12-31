"""Cliente Python para o protocolo de comunicação VIAWEB.

O módulo implementa:

* campos de dados TLV do protocolo VIAWEB;
* autenticação e transporte Direct UDP;
* transporte Bridge e comandos Cloud HTTPS;
* descoberta de recursos, status de partições/zonas e buffer local de eventos;
* armamento, desarmamento e verificação de senha.

As operações de armamento/desarmamento são deliberadamente expostas como
 métodos explícitos. A confirmação interativa fica na CLI; quem usa a
biblioteca deve implementar sua própria política de autorização.
"""

from __future__ import annotations

import json
import socket
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable, Mapping, Optional

import requests
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes


DIRECT_PORT = 1733
DIRECT_VERSION = 0x0101
DIRECT_IV = bytes.fromhex("3dc5e89ab75fcade1aaa6a4102b1ac4b")
DIRECT_FIXED_KEY = bytes.fromhex("18295d070f1a0d114f641b260244373d")
# Alguns módulos montam o buffer de eventos em alguns segundos, mesmo pela
# rede local. Esse prazo é específico do serviço 0x0D; os demais comandos
# continuam usando ``ViawebConfig.timeout``.
EVENT_BUFFER_TIMEOUT = 6.0
CLOUD_REQUEST_SECRET = (
    "VgKRn7LeW88mNASwqxPKX96WuJzPPrxZp9cxSfVZTedt2XhS5AsGGcFxsL2hNELa"
)
CLOUD_RESPONSE_SECRET = (
    "DgAGh9EnHsGodh2GpERSVlBbuA4hwOMdc7Efn8Qz83TkHgJBlWUf8Ynle1qK5p5S"
)
DEFAULT_CLOUD_URL = "https://www.viawebservice.com.br"
DEFAULT_BRIDGE_URL = "https://ipv6.alarmenet.com"
EVENT_DESCRIPTIONS_VERSION = 1694448660


class ViawebError(Exception):
    """Erro de protocolo, conexão ou resposta do serviço."""


class ProtocolError(ViawebError):
    """Pacote recebido não corresponde ao formato VIAWEB esperado."""


@dataclass
class ViawebConfig:
    """Parâmetros de uma instalação.

    ``transport`` pode ser ``udp``, ``bridge`` ou ``cloud``. Para UDP,
    ``host`` é o endereço local/externo do módulo IP. Para Bridge, ``host`` é
    o DNS do equipamento e os bytes são encaminhados pelo serviço VIAWEB.
    """

    serial: str
    key: bytes | str | None = None
    host: Optional[str] = None
    port: int = DIRECT_PORT
    transport: str = "udp"
    installation: Optional[str] = None
    cloud_url: str = DEFAULT_CLOUD_URL
    bridge_url: str = DEFAULT_BRIDGE_URL
    token_fcm: Optional[str] = None
    language: str = "pt"
    social_payload: Optional[Mapping[str, Any]] = None
    timeout: float = 3.0

    def __post_init__(self) -> None:
        self.transport = self.transport.lower()
        if self.transport not in {"udp", "bridge", "cloud"}:
            raise ValueError("transport deve ser udp, bridge ou cloud")
        if not (1 <= self.port <= 65535):
            raise ValueError("porta inválida")
        if self.timeout <= 0:
            raise ValueError("timeout deve ser maior que zero")
        if not self.serial:
            raise ValueError("serial não pode ser vazio")
        if isinstance(self.key, str):
            try:
                self.key = bytes.fromhex(self.key)
            except ValueError as exc:
                raise ValueError("key deve ser hexadecimal") from exc
        if self.key is None and self.transport != "cloud":
            raise ValueError("key é obrigatória para udp/bridge")
        if self.key is not None and len(self.key) not in {16, 24, 32}:
            raise ValueError("key AES deve ter 16, 24 ou 32 bytes")
        if self.installation is None:
            self.installation = self.serial
        if self.transport in {"udp", "bridge"} and not self.host:
            raise ValueError("host é obrigatório para udp/bridge")

    @property
    def serial_bytes(self) -> bytes:
        """Serial de oito bytes usado no cabeçalho Direct.

        O aplicativo preenche o serial com ``F`` até 16 caracteres.
        """

        serial = self.serial
        if "@" in serial:
            raise ValueError("serial Direct não pode conter '@'")
        if len(serial) > 16:
            raise ValueError("serial deve ter no máximo 16 dígitos hexadecimais")
        serial = serial.upper().ljust(16, "F")
        try:
            value = bytes.fromhex(serial)
        except ValueError as exc:
            raise ValueError("serial deve ser hexadecimal") from exc
        if len(value) != 8:
            raise ValueError("serial deve resultar em 8 bytes")
        return value


@dataclass(frozen=True)
class DataField:
    """Um campo ``tamanho + tipo + dados`` do protocolo."""

    service: int
    payload: bytes

    @property
    def children(self) -> list["DataField"]:
        try:
            return parse_fields(self.payload)
        except ProtocolError:
            return []


@dataclass(frozen=True)
class PartitionStatus:
    partition: int
    armed: bool
    triggered: bool


@dataclass(frozen=True)
class ResourceInfo:
    """Recursos e periféricos anunciados pelo equipamento no serviço ``0x20``."""

    peripheral: int
    users: int
    zones: int
    partitions: int
    pgms: int
    sirens: int


@dataclass(frozen=True)
class ZoneStatus:
    zone: int
    open: bool
    triggered: bool
    inhibited: bool
    timing: bool
    tamper_or_wiring_fault: bool
    low_battery: bool


@dataclass
class AlarmStatus:
    """Status geral do equipamento, incluindo recursos, partições e zonas."""

    resources: ResourceInfo
    partitions: list[PartitionStatus]
    zones: list[ZoneStatus]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class EventRecord:
    id: int
    account: int
    code: str
    partition: int
    user_zone: int
    timestamp: Optional[datetime]
    extra: Optional[str] = None
    description: Optional[str] = None

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        if self.timestamp is not None:
            result["timestamp"] = self.timestamp.isoformat()
        return result


@dataclass(frozen=True)
class CommandResult:
    service: int
    result: int
    success: bool
    # O serviço 0x06/0x09 pode ser executado com sucesso mesmo quando a
    # senha não existe. Nessa operação, a validade real fica no número do
    # usuário retornado pelo equipamento.
    password_valid: Optional[bool] = None
    user_number: Optional[int] = None
    partition: Optional[int] = None
    program: Optional[int] = None


def _aes_encrypt(data: bytes, key: bytes) -> bytes:
    padded_size = ((len(data) + 15) // 16) * 16
    padded = data.ljust(padded_size, b"\0")
    cipher = Cipher(algorithms.AES(key), modes.CBC(DIRECT_IV))
    encryptor = cipher.encryptor()
    return encryptor.update(padded) + encryptor.finalize()


def _aes_decrypt(data: bytes, key: bytes) -> bytes:
    if not data or len(data) % 16:
        raise ProtocolError("cifra AES com tamanho inválido")
    cipher = Cipher(algorithms.AES(key), modes.CBC(DIRECT_IV))
    decryptor = cipher.decryptor()
    return decryptor.update(data) + decryptor.finalize()


def encode_field(service: int, payload: bytes = b"") -> bytes:
    """Serializa um campo TLV conforme ``BaseCampoDados`` do APK."""

    if not 0 <= service <= 0xFF:
        raise ValueError("tipo de serviço deve ser um byte")
    if service <= 10 or service == 0xFF:
        if len(payload) > 0xFF:
            raise ValueError("campo curto excede 255 bytes")
        return bytes((len(payload), service)) + payload
    if len(payload) > 0xFFFF:
        raise ValueError("campo longo excede 65535 bytes")
    return bytes((len(payload) & 0xFF, service, len(payload) >> 8)) + payload


def parse_fields(data: bytes, *, stop_at_zero_padding: bool = True) -> list[DataField]:
    """Lê uma sequência de campos TLV.

    O AES do aplicativo usa preenchimento com zeros sem PKCS#7. Por isso, os
    zeros finais do bloco criptográfico não são um campo e são ignorados.
    """

    fields: list[DataField] = []
    offset = 0
    while offset < len(data):
        remaining = data[offset:]
        if stop_at_zero_padding and not any(remaining):
            break
        if len(data) - offset < 2:
            raise ProtocolError("campo TLV truncado")
        length_low = data[offset]
        service = data[offset + 1]
        if service <= 10 or service == 0xFF:
            header_size = 2
            length = length_low
        else:
            if len(data) - offset < 3:
                raise ProtocolError("campo TLV longo truncado")
            header_size = 3
            length = length_low | (data[offset + 2] << 8)
        end = offset + header_size + length
        if end > len(data):
            raise ProtocolError("tamanho de campo TLV não confere")
        fields.append(DataField(service, data[offset + header_size : end]))
        offset = end
    return fields


def _packet_header(packet_type: int, serial: bytes, auth: bytes = b"\0\0\0") -> bytes:
    if len(serial) != 8 or len(auth) != 3:
        raise ValueError("cabeçalho Direct inválido")
    return bytes((packet_type, DIRECT_VERSION >> 8, DIRECT_VERSION & 0xFF)) + serial + auth


def _direct_packet(packet_type: int, serial: bytes, auth: bytes, fields: bytes, key: bytes) -> bytes:
    return _aes_encrypt(_packet_header(packet_type, serial, auth) + fields, key)


def _decode_direct_packet(packet: bytes, expected_type: int, key: bytes) -> tuple[bytes, bytes]:
    plain = _aes_decrypt(packet, key)
    if len(plain) < 14:
        raise ProtocolError("pacote Direct menor que o cabeçalho")
    if plain[0] != expected_type:
        raise ProtocolError(
            f"tipo de pacote inesperado: 0x{plain[0]:02X}, esperado 0x{expected_type:02X}"
        )
    version = (plain[1] << 8) | plain[2]
    if version != DIRECT_VERSION:
        raise ProtocolError(f"versão Direct inesperada: 0x{version:04X}")
    return plain[11:14], plain[14:]


def _bcd(value: int) -> int:
    return ((value >> 4) & 0x0F) * 10 + (value & 0x0F)


def _event_date(month_zero_based: int, day: int, hour: int, minute: int) -> Optional[datetime]:
    if not 0 <= month_zero_based <= 11 or not 1 <= day <= 31:
        return None
    now = datetime.now()
    try:
        date = datetime(now.year, month_zero_based + 1, day, hour, minute)
    except ValueError:
        return None
    # O buffer não envia o ano. O aplicativo considera o ano anterior quando
    # a data reconstruída fica adiante do próximo mês.
    if date > now + timedelta(days=31):
        try:
            date = date.replace(year=date.year - 1)
        except ValueError:
            return None
    return date


def decode_event(record_id: int, data: bytes) -> EventRecord:
    """Decodifica os dez bytes de um registro do serviço 0x0D."""

    if len(data) != 10:
        raise ProtocolError("registro de evento deve ter 10 bytes")
    account = (data[0] << 8) | data[1]
    code = data[2:4].hex().upper()
    partition = data[4]
    user_zone = ((data[5] >> 4) & 0x0F) * 100 + (data[5] & 0x0F) * 10
    user_zone += (data[6] >> 4) & 0x0F
    month = (data[6] & 0x0F) - 1
    day = _bcd(data[7])
    hour = _bcd(data[8])
    minute = _bcd(data[9])
    return EventRecord(
        id=record_id,
        account=account,
        code=code,
        partition=partition,
        user_zone=user_zone,
        timestamp=_event_date(month, day, hour, minute),
    )


def decode_partition_status(field: DataField) -> list[PartitionStatus]:
    if field.service != 0x32 or len(field.payload) < 3:
        raise ProtocolError("campo 0x32 de status inválido")
    first = (field.payload[1] << 8) | field.payload[2]
    return [
        PartitionStatus(
            partition=first + index,
            armed=bool(status & 0x01),
            triggered=bool(status & 0x02),
        )
        for index, status in enumerate(field.payload[3:])
    ]


def decode_resources(field: DataField) -> ResourceInfo:
    """Decodifica a resposta do serviço ``0x20``.

    O payload é: periférico e cinco quantidades de 16 bits, na ordem
    usuários/senhas, zonas, partições, PGMs e sirenes.
    """

    if field.service != 0x20 or len(field.payload) < 11:
        raise ProtocolError("campo 0x20 de recursos inválido")
    values = [
        (field.payload[index] << 8) | field.payload[index + 1]
        for index in range(1, 11, 2)
    ]
    return ResourceInfo(field.payload[0], *values)


def decode_zone_status(field: DataField) -> list[ZoneStatus]:
    """Decodifica a resposta do serviço ``0x30``.

    O bit 0 representa aberto e o bit 1 disparado. Os bits auxiliares seguem
    exatamente a interpretação usada pelo aplicativo: a flag de inibição é
    formada pelos bits 2 e 4, temporização pelos bits 2 e 3, tamper/fiação
    pelos bits 2 e 4 e bateria baixa pelo bit 5.
    """

    if field.service != 0x30 or len(field.payload) < 3:
        raise ProtocolError("campo 0x30 de status inválido")
    first = (field.payload[1] << 8) | field.payload[2]
    return [
        ZoneStatus(
            zone=first + index,
            open=bool(status & 0x01),
            triggered=bool(status & 0x02),
            inhibited=bool(status & 0x14),
            timing=bool(status & 0x0C),
            tamper_or_wiring_fault=bool(status & 0x14),
            low_battery=bool(status & 0x20),
        )
        for index, status in enumerate(field.payload[3:])
    ]


def _password_bytes(password: str) -> tuple[int, bytes]:
    if not password or len(password) > 255:
        raise ValueError("senha inválida")
    if any(character not in "0123456789abcdefABCDEF" for character in password):
        raise ValueError("senha deve conter apenas dígitos hexadecimais")
    encoded = password + ("F" if len(password) % 2 else "")
    return len(password), bytes.fromhex(encoded)


def _partition_mask(partitions: int | Iterable[int]) -> int:
    if isinstance(partitions, int):
        mask = partitions
    else:
        mask = 0
        for partition in partitions:
            if not 1 <= int(partition) <= 8:
                raise ValueError("partições devem estar entre 1 e 8")
            mask |= 1 << (int(partition) - 1)
    if not 1 <= mask <= 0xFF:
        raise ValueError("máscara de partições deve estar entre 0x01 e 0xFF")
    return mask


class ViawebClient:
    """Cliente síncrono para uma instalação VIAWEB."""

    def __init__(self, config: ViawebConfig, session: Optional[requests.Session] = None):
        self.config = config
        self.session = session or requests.Session()
        self._auth_num: Optional[bytes] = None
        self._auth_expires = 0.0
        # O APK mantém o mesmo DatagramSocket entre o pacote AuthNum e o
        # primeiro comando autenticado. Alguns firmwares associam o estado
        # temporário da autenticação à porta de origem; manter o socket também
        # evita uma divergência desnecessária em relação ao aplicativo.
        self._udp_socket: Optional[socket.socket] = None
        self._udp_family: Optional[int] = None
        self.event_descriptions: dict[str, str] = {}
        self._load_event_descriptions()

    def close(self) -> None:
        """Encerra a sessão HTTP e invalida a autenticação Direct."""

        self._auth_num = None
        self._auth_expires = 0.0
        if self._udp_socket is not None:
            self._udp_socket.close()
            self._udp_socket = None
            self._udp_family = None
        self.session.close()

    def __enter__(self) -> "ViawebClient":
        return self

    def __exit__(self, exc_type: Any, exc_value: Any, traceback: Any) -> None:
        self.close()

    def _load_event_descriptions(self) -> None:
        path = Path(__file__).with_name("event_messages.json")
        if not path.exists():
            return
        try:
            values = json.loads(path.read_text(encoding="utf-8"))
            self.event_descriptions = {
                str(item["cod"]).upper(): str(item["msg"])
                for item in values
                if isinstance(item, dict) and item.get("cod") and item.get("msg")
            }
        except (OSError, ValueError, KeyError, TypeError):
            self.event_descriptions = {}

    def _udp_send(self, packet: bytes, timeout: float) -> bytes:
        if not self.config.host:
            raise ViawebError("host não configurado")
        addresses = socket.getaddrinfo(
            self.config.host,
            self.config.port,
            type=socket.SOCK_DGRAM,
        )
        last_error: Optional[Exception] = None
        for family, socktype, proto, _, address in addresses:
            if self._udp_socket is None or self._udp_family != family:
                if self._udp_socket is not None:
                    self._udp_socket.close()
                self._udp_socket = socket.socket(family, socktype, proto)
                self._udp_family = family
            sock = self._udp_socket
            try:
                sock.settimeout(timeout)
                sock.sendto(packet, address)
                response, _ = sock.recvfrom(65535)
                return response
            except (OSError, socket.timeout) as exc:
                last_error = exc
                # O ComunicadorUDP do APK cancela o socket quando o receive
                # expira ou falha; a próxima tentativa deve abrir outro.
                sock.close()
                self._udp_socket = None
                self._udp_family = None
        raise ViawebError(f"falha no transporte UDP: {last_error}")

    @staticmethod
    def _sha256_hex(value: str) -> str:
        import hashlib

        return hashlib.sha256(value.encode("utf-8")).hexdigest()

    def _signed_post(
        self,
        action: str,
        payload: Mapping[str, Any],
        *,
        base_url: str,
        path: str = "/service/mobile/mobile3.php",
        timeout: Optional[float] = None,
    ) -> dict[str, Any]:
        body = dict(payload)
        body["secret"] = CLOUD_REQUEST_SECRET
        body["acao"] = action
        serialized = json.dumps(body, ensure_ascii=False, separators=(",", ":"))
        signed = serialized.replace(
            CLOUD_REQUEST_SECRET,
            self._sha256_hex(serialized),
            1,
        )
        url = base_url.rstrip("/") + path
        try:
            response = self.session.post(
                url,
                data=signed.encode("utf-8"),
                headers={"Content-Type": "application/json; charset=utf-8"},
                timeout=timeout if timeout is not None else self.config.timeout,
            )
            response.raise_for_status()
            raw = response.text
            result = json.loads(raw)
        except (requests.RequestException, ValueError) as exc:
            raise ViawebError(f"falha na requisição Cloud: {exc}") from exc
        if result.get("status") == "erro":
            raise ViawebError(str(result.get("resposta") or result.get("codigo") or "erro Cloud"))
        response_secret = result.get("secret")
        if response_secret:
            expected = self._sha256_hex(
                raw.replace(str(response_secret), CLOUD_RESPONSE_SECRET, 1)
            )
            if str(response_secret) != expected:
                raise ViawebError("assinatura da resposta Cloud inválida")
        else:
            raise ViawebError("resposta Cloud sem assinatura")
        return result

    def _bridge_send(self, packet: bytes, timeout: float) -> bytes:
        payload: dict[str, Any] = {
            "dns": self.config.host,
            "porta": self.config.port,
            "comando": packet.hex().upper(),
        }
        response = self._signed_post(
            "bridge",
            payload,
            base_url=self.config.bridge_url,
            path="/service/mobile/bridge.php",
            timeout=timeout,
        )
        value = response.get("resposta")
        if not isinstance(value, str):
            raise ViawebError("Bridge não retornou resposta")
        try:
            return bytes.fromhex(value)
        except ValueError as exc:
            raise ProtocolError("resposta Bridge não é hexadecimal") from exc

    def _cloud_payload(self) -> dict[str, Any]:
        payload = dict(self.config.social_payload or {})
        payload.setdefault("sistema", "Android")
        payload.setdefault("app", 0)
        if self.config.token_fcm is not None:
            payload["token"] = self.config.token_fcm
        return payload

    def _cloud_send(self, field_bytes: bytes, timeout: float) -> bytes:
        innload_size = len(field_bytes) + 6
        innload = bytes(
            (
                innload_size >> 8,
                innload_size & 0xFF,
                0,
                0,
                0,
                0,
            )
        ) + field_bytes
        payload = self._cloud_payload()
        payload["comando"] = innload.hex().upper()
        payload["instalacao"] = self.config.installation
        payload["timeout"] = max(1, int((60000 + len(field_bytes) + 500) / 1000))
        response = self._signed_post(
            "executarComando",
            payload,
            base_url=self.config.cloud_url,
            timeout=max(60.0, timeout),
        )
        value = response.get("resposta")
        if not isinstance(value, str):
            raise ViawebError("Cloud não retornou resposta")
        try:
            raw = bytes.fromhex(value)
        except ValueError as exc:
            raise ProtocolError("resposta Cloud não é hexadecimal") from exc
        if len(raw) < 6:
            raise ProtocolError("Innload de resposta menor que seis bytes")
        declared = (raw[0] << 8) | raw[1]
        if declared > len(raw) or declared < 6:
            raise ProtocolError("tamanho Innload de resposta inválido")
        return raw[6:declared]

    def _send_raw(self, packet: bytes, timeout: float) -> bytes:
        if self.config.transport == "udp":
            return self._udp_send(packet, timeout)
        if self.config.transport == "bridge":
            return self._bridge_send(packet, timeout)
        raise ViawebError("_send_raw não pode usar o transporte Cloud")

    def _new_auth(self) -> bytes:
        now_ms = int(time.time() * 1000)
        return bytes(((now_ms // 3) & 0xFF, (now_ms // 7) & 0xFF, (now_ms // 11) & 0xFF))

    def _get_auth(self) -> bytes:
        if self.config.key is None:
            raise ViawebError("key AES não configurada")
        now = time.monotonic()
        if self._auth_num is not None and now < self._auth_expires:
            return self._auth_num
        challenge = _direct_packet(
            1,
            self.config.serial_bytes,
            self._new_auth(),
            b"",
            self.config.key,
        )
        response = self._send_raw(challenge, 10.0)
        auth, _ = _decode_direct_packet(response, 2, self.config.key)
        self._auth_num = auth
        self._auth_expires = time.monotonic() + 10.0
        return auth

    def _execute_direct(self, field_bytes: bytes, timeout: float) -> list[DataField]:
        for attempt in range(2):
            try:
                auth = self._get_auth()
                packet = _direct_packet(
                    3,
                    self.config.serial_bytes,
                    auth,
                    field_bytes,
                    self.config.key,
                )
                response = self._send_raw(packet, timeout)
                new_auth, field_data = _decode_direct_packet(response, 4, self.config.key)
                self._auth_num = new_auth
                self._auth_expires = time.monotonic() + 10.0
                return parse_fields(field_data)
            except (ViawebError, OSError, socket.timeout):
                if attempt == 0:
                    self._auth_num = None
                    self._auth_expires = 0.0
                    continue
                raise
        raise ViawebError("falha no comando Direct")

    @staticmethod
    def _raise_device_error(field: DataField) -> None:
        if field.service != 0:
            return
        code = field.payload[0] if field.payload else None
        names = {
            0: "timeout do equipamento",
            1: "comando não suportado",
            2: "comando não executado",
            3: "plugin offline",
            4: "receiver offline",
            32: "overflow de memória",
            49: "acesso negado",
        }
        raise ViawebError(names.get(code, f"erro do equipamento: 0x{code:02X}" if code is not None else "erro do equipamento"))

    def _execute(self, fields: list[DataField], timeout: Optional[float] = None) -> list[DataField]:
        field_bytes = b"".join(encode_field(field.service, field.payload) for field in fields)
        command_timeout = timeout if timeout is not None else self.config.timeout
        if self.config.transport == "cloud":
            response_bytes = self._cloud_send(field_bytes, command_timeout)
            result = parse_fields(response_bytes)
        else:
            result = self._execute_direct(field_bytes, command_timeout)
        for field in result:
            self._raise_device_error(field)
        return result

    def resources(self, peripheral: int = 0) -> ResourceInfo:
        """Descobre quantidades de usuários, zonas e partições do alarme."""

        if not 0 <= peripheral <= 0xFF:
            raise ValueError("peripheral inválido")
        response = self._execute([DataField(0x20, bytes((peripheral,)))])
        for field in response:
            if field.service == 0x20:
                return decode_resources(field)
        raise ProtocolError("resposta não contém recursos do equipamento")

    def connect(self) -> ResourceInfo:
        """Abre/valida a comunicação fazendo a primeira consulta de recursos."""

        return self.resources()

    def available_partitions(self) -> list[int]:
        """Retorna os números das partições existentes no equipamento."""

        count = self.resources().partitions
        return list(range(1, count + 1))

    def available_zones(self) -> list[int]:
        """Retorna os números das zonas existentes no equipamento."""

        count = self.resources().zones
        return list(range(1, count + 1))

    # Nomes alternativos para deixar a API autoexplicativa em scripts.
    def list_partitions(self) -> list[int]:
        return self.available_partitions()

    def list_zones(self) -> list[int]:
        return self.available_zones()

    def partition_status(
        self,
        first: int = 1,
        count: Optional[int] = 8,
    ) -> list[PartitionStatus]:
        """Consulta partições usando o serviço novo ``0x32``."""

        if count is None:
            count = self.resources().partitions
        if not 1 <= first <= 0xFFFF or not 1 <= count <= 0xFFFF:
            raise ValueError("first/count inválidos")
        payload = bytes((1, first >> 8, first & 0xFF, count >> 8, count & 0xFF))
        response = self._execute([DataField(0x32, payload)])
        statuses: list[PartitionStatus] = []
        for field in response:
            if field.service == 0x32:
                statuses.extend(decode_partition_status(field))
        if not statuses:
            raise ProtocolError("resposta não contém status de partições")
        return statuses

    def zone_status(
        self,
        first: int = 1,
        count: Optional[int] = None,
    ) -> list[ZoneStatus]:
        """Consulta se as zonas estão abertas, fechadas ou disparadas."""

        if count is None:
            count = self.resources().zones
        if not 1 <= first <= 0xFFFF or not 1 <= count <= 0xFFFF:
            raise ValueError("first/count inválidos")
        payload = bytes((0, first >> 8, first & 0xFF, count >> 8, count & 0xFF))
        response = self._execute([DataField(0x30, payload)])
        statuses: list[ZoneStatus] = []
        for field in response:
            if field.service == 0x30:
                statuses.extend(decode_zone_status(field))
        if not statuses:
            raise ProtocolError("resposta não contém status de zonas")
        return statuses

    def status_zones(
        self,
        first: int = 1,
        count: Optional[int] = None,
    ) -> list[ZoneStatus]:
        return self.zone_status(first, count)

    def listar_zonas(self) -> list[int]:
        """Alias em português para ``list_zones``."""

        return self.list_zones()

    def status_partitions(
        self,
        first: int = 1,
        count: Optional[int] = 8,
    ) -> list[PartitionStatus]:
        return self.partition_status(first, count)

    def listar_particoes(self) -> list[int]:
        """Alias em português para ``list_partitions``."""

        return self.list_partitions()

    def status_particoes(
        self,
        first: int = 1,
        count: Optional[int] = None,
    ) -> list[PartitionStatus]:
        """Alias em português para ``partition_status``."""

        return self.partition_status(first, count)

    def status_zonas(
        self,
        first: int = 1,
        count: Optional[int] = None,
    ) -> list[ZoneStatus]:
        """Alias em português para ``zone_status``."""

        return self.zone_status(first, count)

    def status(self, resources: Optional[ResourceInfo] = None) -> AlarmStatus:
        """Consulta o status geral: periféricos, partições e zonas."""

        resources = resources or self.resources()
        partitions = (
            self.partition_status(count=resources.partitions)
            if resources.partitions
            else []
        )
        zones = (
            self.zone_status(count=resources.zones)
            if resources.zones
            else []
        )
        return AlarmStatus(resources, partitions, zones)

    def recent_events(self, position: int = 0, limit: int = 100) -> list[EventRecord]:
        """Consulta até 100 eventos locais a partir de ``position``."""

        if not 0 <= position <= 0xFFFF:
            raise ValueError("position inválido")
        if not 1 <= limit <= 100:
            raise ValueError("limit deve estar entre 1 e 100")
        payload = bytes((0, position >> 8, position & 0xFF, 0, 100))
        response = self._execute(
            [DataField(0x0D, payload)],
            timeout=max(self.config.timeout, EVENT_BUFFER_TIMEOUT),
        )
        events: list[EventRecord] = []
        for field in response:
            if field.service != 0x0D:
                continue
            if len(field.payload) < 3:
                raise ProtocolError("resposta de eventos inválida")
            first = (field.payload[1] << 8) | field.payload[2]
            records = field.payload[3:]
            if len(records) % 10:
                raise ProtocolError("buffer de eventos não é múltiplo de 10")
            for offset in range(0, len(records), 10):
                events.append(decode_event(first + offset // 10, records[offset : offset + 10]))
        for event in events:
            event.description = self._describe_event(event)
        # A UI do APK apresenta os itens mais recentes primeiro.
        return list(reversed(events))[:limit]

    def last_events(self, position: int = 0, limit: int = 100) -> list[EventRecord]:
        return self.recent_events(position, limit)

    def listar_eventos(self, position: int = 0, limit: int = 100) -> list[EventRecord]:
        """Alias em português para ``recent_events``."""

        return self.recent_events(position, limit)

    def arm(
        self,
        partitions: int | Iterable[int],
        password: str,
        inhibit_zones: Optional[Iterable[int]] = None,
    ) -> CommandResult:
        """Arma as partições selecionadas (comando real ``0x10``)."""

        mask = _partition_mask(partitions)
        digits, encoded_password = _password_bytes(password)
        arm_payload = bytes((0x10, mask, digits)) + encoded_password
        fields: list[DataField] = []
        zones = list(inhibit_zones or [])
        if zones:
            zone_bytes = bytearray()
            for zone in zones:
                if not 1 <= int(zone) <= 0xFFFF:
                    raise ValueError("zonas devem estar entre 1 e 65535")
                zone_bytes.extend((int(zone) >> 8, int(zone) & 0xFF))
            fields.append(DataField(0x06, bytes((0x11,)) + bytes(zone_bytes)))
        fields.append(DataField(0x06, arm_payload))
        return self._command_result(
            self._execute(fields, timeout=self.config.timeout + 0.4 + 0.2 * len(zones))
        )

    def disarm(self, partitions: int | Iterable[int], password: str) -> CommandResult:
        """Desarma as partições selecionadas (comando real ``0x20``)."""

        mask = _partition_mask(partitions)
        digits, encoded_password = _password_bytes(password)
        payload = bytes((0x20, mask, digits)) + encoded_password
        return self._command_result(
            self._execute([DataField(0x06, payload)], timeout=self.config.timeout + 0.4)
        )

    def armar(
        self,
        partitions: int | Iterable[int],
        password: str,
        inhibit_zones: Optional[Iterable[int]] = None,
    ) -> CommandResult:
        """Alias em português para ``arm``."""

        return self.arm(partitions, password, inhibit_zones)

    def desarmar(
        self,
        partitions: int | Iterable[int],
        password: str,
    ) -> CommandResult:
        """Alias em português para ``disarm``."""

        return self.disarm(partitions, password)

    def verify_password(self, password: str) -> CommandResult:
        """Verifica uma senha no equipamento (comando ``0x09``)."""

        digits, encoded_password = _password_bytes(password)
        payload = bytes((0x09, digits)) + encoded_password
        return self._password_result(
            self._execute([DataField(0x06, payload)], timeout=self.config.timeout + 0.4)
        )

    @staticmethod
    def _last_command_field(response: list[DataField]) -> DataField:
        # Com ``inibir_zones`` podem existir dois 0x06 na resposta: primeiro
        # o 0x11 (inibição) e depois o 0x10 (armamento). O resultado da
        # operação solicitada é o último comando da cadeia.
        command_fields = [field for field in response if field.service == 0x06]
        command_field = command_fields[-1] if command_fields else None
        if command_field is None or not command_field.payload:
            raise ProtocolError("resposta não contém resultado de execução")
        return command_field

    @staticmethod
    def _command_result(response: list[DataField]) -> CommandResult:
        command_field = ViawebClient._last_command_field(response)
        result = command_field.payload[0]
        return CommandResult(0x06, result, result == 0)

    @staticmethod
    def _password_result(response: list[DataField]) -> CommandResult:
        """Decodifica a resposta especial do comando 0x06/0x09.

        O módulo retorna ``resultado, comando, usuário(16 bits), partição,
        programa``. O APK transforma usuário ``0xFFFF`` em zero e considera
        usuário zero como senha inválida. ``success`` continua representando
        a execução do comando; ``password_valid`` representa a conferência
        efetiva da senha.
        """

        command_field = ViawebClient._last_command_field(response)
        if len(command_field.payload) < 6 or command_field.payload[1] != 0x09:
            raise ProtocolError("resposta de verificação de senha inválida")
        result = command_field.payload[0]
        user_number = (command_field.payload[2] << 8) | command_field.payload[3]
        if user_number == 0xFFFF:
            user_number = 0
        return CommandResult(
            0x06,
            result,
            result == 0,
            password_valid=result == 0 and user_number != 0,
            user_number=user_number,
            partition=command_field.payload[4],
            program=command_field.payload[5],
        )

    def cloud_events(self, last_message: int = 0) -> list[EventRecord]:
        """Lista os eventos armazenados no VIAWEB Cloud."""

        payload = self._cloud_payload()
        payload.update(
            {
                "instalacao": self.config.installation,
                "linguagem": self.config.language,
                "versaoEventoDesc": EVENT_DESCRIPTIONS_VERSION,
            }
        )
        if last_message > 0:
            payload["ultimaMensagem"] = last_message
        response = self._signed_post(
            "listarMensagensEventos",
            payload,
            base_url=self.config.cloud_url,
        )
        descriptions = response.get("eventoDesc")
        if isinstance(descriptions, list):
            for item in descriptions:
                if isinstance(item, dict) and item.get("cod") and item.get("msg"):
                    self.event_descriptions[str(item["cod"]).upper()] = str(item["msg"])
        result: list[EventRecord] = []
        values = response.get("mensagens")
        if isinstance(values, list):
            for item in values:
                if isinstance(item, dict):
                    event = self._event_from_cloud(item)
                    event.description = self._describe_event(event)
                    result.append(event)
        return result

    def _event_from_cloud(self, item: Mapping[str, Any]) -> EventRecord:
        timestamp: Optional[datetime] = None
        if all(item.get(key) is not None for key in ("mes", "dia", "hora", "minuto")):
            try:
                timestamp = _event_date(
                    int(item["mes"]),
                    int(item["dia"]),
                    int(item["hora"]),
                    int(item["minuto"]),
                )
            except (TypeError, ValueError):
                timestamp = None
        if timestamp is None and item.get("dataProcess") is not None:
            try:
                timestamp = datetime.fromtimestamp(float(item["dataProcess"]))
            except (TypeError, ValueError, OSError):
                timestamp = None
        return EventRecord(
            id=int(item.get("idMensagem", 0)),
            account=int(item.get("conta", 0)),
            code=str(item.get("codEvento", "0000")).upper(),
            partition=int(item.get("particao", 0)),
            user_zone=int(item.get("userZone", 0)),
            timestamp=timestamp,
            extra=None if item.get("extra") is None else str(item["extra"]),
        )

    def _describe_event(self, event: EventRecord) -> str:
        template = self.event_descriptions.get(event.code)
        if not template:
            return f"Evento {event.code}"
        values = {
            "%p": str(event.partition) if event.partition else "",
            "%z": str(event.user_zone) if event.user_zone else "",
            "%u": str(event.user_zone) if event.user_zone else "",
            "%s": event.extra or "???",
            "%P": f"Partição {event.partition}" if event.partition else "",
            "%Z": f"Zona {event.user_zone}" if event.user_zone else "",
            "%U": f"Usuário {event.user_zone}" if event.user_zone else "",
        }
        description = template
        for marker, value in values.items():
            description = description.replace(marker, value)
        return description
