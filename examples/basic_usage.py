"""Exemplo de uso da biblioteca Python para consultar uma instalação.

Exemplo local:

    python examples/basic_usage.py --serial SERIAL --key CHAVE_AES --host IP_DO_MODULO

Exemplo via Cloud:

    python examples/basic_usage.py --transport cloud --serial SERIAL
        --installation IDENTIFICADOR_CLOUD --token-fcm TOKEN_FCM
        --token-user TOKEN_USER

O exemplo demonstra as operações de consulta mais comuns:
resources(), list_partitions(), list_zones(), partition_status(),
zone_status(), status() (status geral) e recent_events().
"""

from __future__ import annotations

import argparse
import json
import sys

from viaweb_protocol import ViawebClient, ViawebConfig, ViawebError


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Exemplo de consultas usando a biblioteca Viaweb Protocol"
    )
    parser.add_argument("--serial", required=True)
    parser.add_argument("--key", help="chave AES hexadecimal; não é necessária para Cloud")
    parser.add_argument("--host", help="IP local ou DNS do equipamento")
    parser.add_argument("--port", type=int, default=1733)
    parser.add_argument("--installation", help="identificador Cloud; por padrão usa --serial")
    parser.add_argument("--transport", choices=("udp", "bridge", "cloud"), default="udp")
    parser.add_argument("--token-fcm")
    parser.add_argument("--token-user")
    parser.add_argument("--events", type=int, default=10)
    args = parser.parse_args()

    if args.transport in {"udp", "bridge"} and (not args.host or not args.key):
        parser.error("--host e --key são obrigatórios para udp/bridge")

    try:
        with ViawebClient(
            ViawebConfig(
                serial=args.serial,
                key=args.key,
                host=args.host,
                port=args.port,
                transport=args.transport,
                installation=args.installation,
                token_fcm=args.token_fcm,
                social_payload=(
                    {"tokenUser": args.token_user} if args.token_user else None
                ),
            )
        ) as client:
            resources = client.resources()
            partitions = client.list_partitions()
            zones = client.list_zones()
            partition_status = client.partition_status(
                first=1, count=resources.partitions
            )
            zone_status = client.zone_status(first=1, count=resources.zones)
            events = client.recent_events(limit=args.events)
            general_status = client.status(resources)
            result = {
                "resources": resources.__dict__,
                "partitions": partitions,
                "zones": zones,
                "partition_status": [
                    partition.__dict__ for partition in partition_status
                ],
                "zone_status": [zone.__dict__ for zone in zone_status],
                "events": [event.to_dict() for event in events],
                "general_status": general_status.to_dict(),
            }
            print(json.dumps(result, ensure_ascii=False, indent=2, default=str))
        # O bloco with chama close(), mesmo se uma consulta lançar erro.
        return 0
    except (ViawebError, ValueError, OSError) as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
