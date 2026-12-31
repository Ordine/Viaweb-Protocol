"""Interface de linha de comando do Viaweb Protocol."""

from __future__ import annotations

import argparse
import json
import sys
from typing import Iterable

from viaweb_protocol import ViawebClient, ViawebConfig, ViawebError


def _csv_ints(value: str) -> list[int]:
    try:
        values = [int(item.strip(), 0) for item in value.split(",") if item.strip()]
    except ValueError as exc:
        raise argparse.ArgumentTypeError("lista deve conter inteiros separados por vírgulas") from exc
    if not values:
        raise argparse.ArgumentTypeError("lista vazia")
    return values


def _mask(value: str) -> int | Iterable[int]:
    if "," in value:
        return _csv_ints(value)
    try:
        return int(value, 0)
    except ValueError as exc:
        raise argparse.ArgumentTypeError("partições: use 0x03 ou 1,2") from exc


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pyViaweb",
        description="pyViaweb - Viaweb Protocol 1.0",
        epilog=(
            "Comandos de status:\n"
            "  status       status geral do equipamento, com recursos/periféricos,\n"
            "               partições e zonas.\n"
            "  zone-status  status somente das zonas do alarme."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--serial", required=True, help="serial da instalação, por exemplo 12345678")
    parser.add_argument("--key", help="chave AES da instalação em hexadecimal")
    parser.add_argument("--transport", choices=("udp", "bridge", "cloud"), default="udp")
    parser.add_argument("--host", help="IP/DNS do módulo (UDP) ou DNS do alarme (Bridge)")
    parser.add_argument("--port", type=int, default=1733)
    parser.add_argument("--installation", help="identificador Cloud; por padrão usa --serial")
    parser.add_argument("--timeout", type=float, default=3.0)
    parser.add_argument("--cloud-url", default="https://www.viawebservice.com.br")
    parser.add_argument("--bridge-url", default="https://ipv6.alarmenet.com")
    parser.add_argument("--token-fcm")
    parser.add_argument("--token-user")
    parser.add_argument("--language", default="pt")
    parser.add_argument(
        "command",
        choices=(
            "status",
            "resources",
            "partitions",
            "zones",
            "partition-status",
            "zone-status",
            "events",
            "cloud-events",
            "arm",
            "disarm",
            "verify-password",
        ),
    )
    parser.add_argument("--first", type=int, default=1)
    parser.add_argument("--count", type=int)
    parser.add_argument("--position", type=int, default=0)
    parser.add_argument("--limit", type=int, default=20)
    parser.add_argument("--last-message", type=int, default=0)
    parser.add_argument("--partitions", type=_mask)
    parser.add_argument("--password")
    parser.add_argument("--inhibit-zones", type=_csv_ints)
    parser.add_argument(
        "--yes",
        action="store_true",
        help="confirma explicitamente uma operação de armamento/desarmamento",
    )
    return parser


def _confirm(command: str, yes: bool) -> None:
    if yes:
        return
    if not sys.stdin.isatty():
        raise SystemExit("operação destrutiva exige --yes em modo não interativo")
    answer = input(f"Digite CONFIRMAR para {command}: ")
    if answer != "CONFIRMAR":
        raise SystemExit("operação cancelada")


def main() -> int:
    args = _parser().parse_args()
    if args.transport in {"udp", "bridge"} and not args.host:
        raise SystemExit("--host é obrigatório para udp/bridge")
    if args.transport in {"udp", "bridge"} and not args.key:
        raise SystemExit("--key é obrigatória para udp/bridge")
    social = {"tokenUser": args.token_user} if args.token_user else {}
    try:
        with ViawebClient(
            ViawebConfig(
                serial=args.serial,
                key=args.key,
                host=args.host,
                port=args.port,
                transport=args.transport,
                installation=args.installation,
                cloud_url=args.cloud_url,
                bridge_url=args.bridge_url,
                token_fcm=args.token_fcm,
                language=args.language,
                social_payload=social,
                timeout=args.timeout,
            )
        ) as client:
            if args.command == "status":
                # Status geral: inclui recursos/periféricos, partições e zonas.
                result = client.status().to_dict()
            elif args.command == "resources":
                result = client.resources().__dict__
            elif args.command == "partitions":
                result = client.list_partitions()
            elif args.command == "zones":
                result = client.list_zones()
            elif args.command == "partition-status":
                result = [
                    item.__dict__
                    for item in client.partition_status(args.first, args.count)
                ]
            elif args.command == "zone-status":
                # Consulta específica das zonas, equivalente a partition-status.
                result = [
                    item.__dict__ for item in client.zone_status(args.first, args.count)
                ]
            elif args.command == "events":
                result = [
                    item.to_dict()
                    for item in client.recent_events(args.position, args.limit)
                ]
            elif args.command == "cloud-events":
                result = [item.to_dict() for item in client.cloud_events(args.last_message)]
            elif args.command in {"arm", "disarm"}:
                _confirm(args.command, args.yes)
                if args.partitions is None or args.password is None:
                    raise SystemExit("--partitions e --password são obrigatórios")
                if args.command == "arm":
                    result = client.arm(
                        args.partitions, args.password, args.inhibit_zones
                    ).__dict__
                else:
                    result = client.disarm(args.partitions, args.password).__dict__
            else:
                if args.password is None:
                    raise SystemExit("--password é obrigatório")
                result = client.verify_password(args.password).__dict__
    except (ViawebError, ValueError, OSError) as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
