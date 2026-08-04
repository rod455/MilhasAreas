"""Linha de comando do MilhasAreas.

    python3 -m milhas search --de GRU --para LIS --inicio 2026-09-01 --fim 2026-09-30
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from .api import SeatsAeroClient, SeatsAeroError
from .format import (
    filter_offers,
    parse_cabins,
    render_table,
    sort_offers,
    summarize,
    to_offers,
)

CABIN_API_NAME = {"Y": "economy", "W": "premium", "J": "business", "F": "first"}


def load_dotenv(path: Path = Path(".env")) -> None:
    """Carrega um .env simples sem depender de python-dotenv."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip("'\"")
        if key and key not in os.environ:
            os.environ[key] = value


def dump(data: Any) -> None:
    json.dump(data, sys.stdout, indent=2, ensure_ascii=False)
    sys.stdout.write("\n")


# ------------------------------------------------------------------ comandos


def cmd_search(client: SeatsAeroClient, args: argparse.Namespace) -> int:
    cabins = parse_cabins(args.cabine)
    # Com uma única cabine, deixa a API filtrar; com várias, filtramos aqui.
    api_cabin = CABIN_API_NAME[next(iter(cabins))] if cabins and len(cabins) == 1 else None

    rows = list(
        client.search_all(
            origin=args.de,
            destination=args.para,
            start_date=args.inicio,
            end_date=args.fim,
            cabin=api_cabin,
            sources=args.programas,
            carriers=args.cias,
            only_direct=args.direto or None,
            max_pages=args.max_paginas,
        )
    )

    if args.raw:
        dump(rows)
        return 0

    offers = [offer for row in rows for offer in to_offers(row)]
    offers = filter_offers(
        offers,
        cabins=cabins,
        max_miles=args.max_milhas,
        min_seats=args.min_assentos,
        direct_only=args.direto,
    )
    offers = sort_offers(offers, key=args.ordenar)

    if args.limite:
        offers = offers[: args.limite]

    print(render_table(offers))
    resumo = summarize(offers)
    if resumo:
        print()
        print(resumo)
    print(f"\n{len(rows)} datas retornadas, {len(offers)} ofertas após filtros.")
    return 0


def cmd_cached(client: SeatsAeroClient, args: argparse.Namespace) -> int:
    cabins = parse_cabins(args.cabine)
    api_cabin = CABIN_API_NAME[next(iter(cabins))] if cabins and len(cabins) == 1 else None

    payload = client.cached(
        origin=args.de,
        destination=args.para,
        start_date=args.inicio,
        end_date=args.fim,
        cabin=api_cabin,
        sources=args.programas,
    )

    if args.raw:
        dump(payload)
        return 0

    rows = payload.get("data") if isinstance(payload, dict) else payload
    offers = [offer for row in (rows or []) for offer in to_offers(row)]
    offers = sort_offers(filter_offers(offers, cabins=cabins), key=args.ordenar)
    print(render_table(offers))
    return 0


def cmd_routes(client: SeatsAeroClient, args: argparse.Namespace) -> int:
    dump(client.routes(args.programa))
    return 0


def cmd_trips(client: SeatsAeroClient, args: argparse.Namespace) -> int:
    dump(client.trips(args.id))
    return 0


def cmd_get(client: SeatsAeroClient, args: argparse.Namespace) -> int:
    dump(client.get(args.id))
    return 0


# -------------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="milhas",
        description="Consulta disponibilidade de passagens com milhas via seats.aero.",
    )
    parser.add_argument("--chave", help="Chave da API (padrão: SEATS_AERO_API_KEY).")
    parser.add_argument("--raw", action="store_true", help="Imprime o JSON cru da API.")
    sub = parser.add_subparsers(dest="comando", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--de", required=True, help="Origem IATA, ex.: GRU ou GRU,VCP,CGH.")
        p.add_argument("--para", required=True, help="Destino IATA, ex.: LIS ou LIS,OPO,MAD.")
        p.add_argument("--cabine", help="economy, premium, business, first (pode combinar).")
        p.add_argument("--programas", help="Fontes, ex.: smiles,lifemiles,aeroplan.")
        p.add_argument("--ordenar", choices=["miles", "date"], default="miles")

    s = sub.add_parser("search", help="Busca disponibilidade ao vivo.")
    add_common(s)
    s.add_argument("--inicio", required=True, help="Data inicial YYYY-MM-DD.")
    s.add_argument("--fim", required=True, help="Data final YYYY-MM-DD.")
    s.add_argument("--cias", help="Filtra companhias, ex.: LH,LX,TP.")
    s.add_argument("--direto", action="store_true", help="Somente voos diretos.")
    s.add_argument("--max-milhas", type=int, help="Descarta ofertas acima deste custo.")
    s.add_argument("--min-assentos", type=int, help="Mínimo de assentos restantes.")
    s.add_argument("--limite", type=int, default=40, help="Máximo de linhas exibidas.")
    s.add_argument("--max-paginas", type=int, default=20, help="Teto de páginas paginadas.")
    s.set_defaults(func=cmd_search)

    c = sub.add_parser("cached", help="Consulta o cache (mais leve no rate limit).")
    add_common(c)
    c.add_argument("--inicio", help="Data inicial YYYY-MM-DD.")
    c.add_argument("--fim", help="Data final YYYY-MM-DD.")
    c.set_defaults(func=cmd_cached)

    r = sub.add_parser("routes", help="Lista as rotas cobertas por um programa.")
    r.add_argument("programa", help="Ex.: smiles, lifemiles, aeroplan, flyingblue.")
    r.set_defaults(func=cmd_routes)

    t = sub.add_parser("trips", help="Voos concretos de uma disponibilidade.")
    t.add_argument("id", help="ID da disponibilidade (coluna ID no --raw).")
    t.set_defaults(func=cmd_trips)

    g = sub.add_parser("get", help="Busca uma disponibilidade pelo ID.")
    g.add_argument("id")
    g.set_defaults(func=cmd_get)

    return parser


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = build_parser().parse_args(argv)

    try:
        client = SeatsAeroClient(args.chave)
        code = args.func(client, args)
    except SeatsAeroError as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130

    limite = client.rate_limit.summary()
    if limite and not args.raw:
        print(f"[rate limit] {limite}", file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
