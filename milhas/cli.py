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

from .api import CABIN_LABEL, SeatsAeroClient, SeatsAeroError
from .comparar import (
    TaxaFixa,
    Carnaval,
    combos,
    janela,
    melhor,
    melhor_cpm,
    preencher_dinheiro,
    preencher_milhas,
    render,
)
from .dinheiro import GoogleFlightsClient
from .format import (
    filter_offers,
    parse_cabins,
    render_table,
    sort_offers,
    summarize,
    to_offers,
)
from .historico import (
    HISTORICO_PADRAO,
    Snapshot,
    agora_utc,
    assinar,
    gravar,
    ler,
    render_horarios,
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


def parse_taxa_fixa(texto: str, nome: str = "Azul Pelo Mundo") -> TaxaFixa:
    """Lê a razão de conversão de um programa de taxa fixa.

    Duas formas:
      ``40``            → 40 pontos por real
      ``46400@1161``    → cotação observada: 46.400 pontos custaram R$ 1.161
    """
    texto = texto.strip()
    if "@" in texto:
        pontos, _, reais = texto.partition("@")
        try:
            return TaxaFixa.de_cotacao(float(pontos), float(reais), nome=nome)
        except ValueError as exc:
            raise ValueError(
                f"Cotação inválida: {texto!r}. Use PONTOS@REAIS, ex.: 46400@1161."
            ) from exc
    try:
        return TaxaFixa(pontos_por_real=float(texto), nome=nome)
    except ValueError as exc:
        raise ValueError(
            f"Razão inválida: {texto!r}. Use um número (pontos por real) "
            "ou PONTOS@REAIS, ex.: 46400@1161."
        ) from exc


def parse_cotacao(texto: str) -> dict[str, float]:
    """Lê ``USD=5.40,CAD=3.95`` como dicionário de cotações em BRL."""
    taxas: dict[str, float] = {}
    for parte in texto.split(","):
        parte = parte.strip()
        if not parte:
            continue
        moeda, _, valor = parte.partition("=")
        if not valor:
            raise ValueError(f"Cotação sem valor: {parte!r}. Use USD=5.40,CAD=3.95.")
        try:
            taxas[moeda.strip().upper()] = float(valor)
        except ValueError:
            raise ValueError(f"Cotação inválida: {parte!r}.") from None
    return taxas


def _janelas(args: argparse.Namespace) -> tuple[list[str], list[str], str]:
    """Resolve as janelas de ida e volta, do preset de Carnaval ou das flags.

    A janela de volta vem vazia quando a busca é só de ida.
    """
    if getattr(args, "data", None):
        # Dia único, sem desvio de data.
        if getattr(args, "volta", None):
            return [args.data], [args.volta], f"{args.data} → {args.volta}"
        return [args.data], [], f"{args.data} (só ida)"

    if args.carnaval:
        festa = Carnaval.do_ano(args.carnaval)
        rotulo = (
            f"Carnaval {festa.ano} — sábado {festa.sabado:%d/%m}, "
            f"terça {festa.terca:%d/%m}, cinzas {festa.cinzas:%d/%m}"
        )
        return festa.janela_ida(), festa.janela_volta(), rotulo
    from datetime import date as _date

    def faixa(inicio: str, fim: str) -> list[str]:
        a, b = _date.fromisoformat(inicio), _date.fromisoformat(fim)
        if b < a:
            raise ValueError(f"Janela invertida: {inicio} → {fim}.")
        return janela(inicio, (b - a).days + 1)

    if not args.ida_de or not args.ida_ate:
        raise ValueError(
            "Informe --data YYYY-MM-DD (dia único), --carnaval ANO, ou as "
            "janelas --ida-de/--ida-ate (mais --volta-de/--volta-ate se for ida e volta)."
        )

    if getattr(args, "so_ida", False) or not (args.volta_de or args.volta_ate):
        return faixa(args.ida_de, args.ida_ate), [], f"{args.ida_de}→{args.ida_ate} (só ida)"

    if not (args.volta_de and args.volta_ate):
        raise ValueError("Para ida e volta, informe --volta-de e --volta-ate.")

    return (
        faixa(args.ida_de, args.ida_ate),
        faixa(args.volta_de, args.volta_ate),
        f"{args.ida_de}→{args.ida_ate} / {args.volta_de}→{args.volta_ate}",
    )


def cmd_comparar(client: SeatsAeroClient | None, args: argparse.Namespace) -> int:
    """Cruza dinheiro (Google Flights) com milhas (seats.aero)."""
    idas, voltas, rotulo = _janelas(args)
    cabine = next(iter(parse_cabins(args.cabine))) if args.cabine else "Y"
    grade = combos(idas, voltas, args.de, args.para, min_noites=args.min_noites)

    print(f"{rotulo}")
    print(f"{args.de} ↔ {args.para} · {CABIN_LABEL.get(cabine, cabine)} · "
          f"{len(grade)} combinações · buscando dinheiro...", file=sys.stderr)

    falhas: list[str] = []
    preencher_dinheiro(
        grade,
        cabin=cabine,
        adults=args.adultos,
        direto=args.direto,
        on_error=lambda c, e: falhas.append(f"{c.ida}/{c.volta}: {e}"),
    )

    if args.cotacao:
        taxas_cambio = parse_cotacao(args.cotacao)
        for combo in grade:
            combo.cotacoes.update(taxas_cambio)

    if args.azul_pelo_mundo:
        fixa = parse_taxa_fixa(args.azul_pelo_mundo)
        for combo in grade:
            combo.taxa_fixa = fixa

    if client is not None:
        try:
            preencher_milhas(
                grade, client, cabin=cabine,
                sources=args.programas, min_assentos=args.min_assentos,
            )
        except SeatsAeroError as exc:
            print(f"aviso: lado milhas indisponível ({exc})", file=sys.stderr)
    else:
        print(
            "aviso: sem SEATS_AERO_API_KEY — mostrando só o lado dinheiro.",
            file=sys.stderr,
        )

    print()
    print(render(grade))

    def trecho(c) -> str:
        return c.ida if c.so_ida else f"{c.ida} → {c.volta}"

    barato = melhor(grade)
    rende = melhor_cpm(grade)
    if barato:
        print(f"\nMais barato:  {trecho(barato)}  "
              f"R$ {barato.cash.price:,}".replace(",", ".") +
              f"  ({barato.cash.airline}, {barato.cash.stops_label})")
    if rende:
        print(f"Milha rende mais: {trecho(rende)}  "
              f"R$ {rende.cpm:.2f}/1.000 milhas — {rende.veredito}")
    elif client is not None and not any(c.milhas_total for c in grade):
        print("\nSem resgate em milhas nesta rota/data para os programas consultados.")
    if falhas:
        print(f"\n{len(falhas)} busca(s) falharam:", file=sys.stderr)
        for f in falhas[:5]:
            print(f"  {f}", file=sys.stderr)
    return 0


def cmd_monitorar(client: SeatsAeroClient | None, args: argparse.Namespace) -> int:
    """Tira um retrato de preço e anexa ao histórico."""
    caminho = Path(args.arquivo)
    cabine = next(iter(parse_cabins(args.cabine))) if args.cabine else "Y"
    idas, voltas, _ = _janelas(args)
    grade = combos(idas, voltas, args.de, args.para, min_noites=args.min_noites)
    if args.so_primeiro:
        grade = grade[:1]

    gflights = GoogleFlightsClient()
    gravados = 0
    for combo in grade:
        base = dict(
            ts=agora_utc(), origem=combo.origem, destino=combo.destino,
            ida=combo.ida, volta=combo.volta, cabine=cabine,
        )
        try:
            fares = gflights.search(combo.legs(), cabin=cabine, adults=args.adultos)
            precos = sorted(f.price for f in fares)
            snap = Snapshot(
                **base, menor_preco=precos[0] if precos else None,
                n_ofertas=len(fares), precos=precos, assinatura=assinar(precos),
            )
        except Exception as exc:  # noqa: BLE001 — registrar a falha é o objetivo
            snap = Snapshot(**base, menor_preco=None, erro=f"{type(exc).__name__}: {exc}")
        gravar(snap, caminho)
        gravados += 1
        marca = f"R$ {snap.menor_preco:,}".replace(",", ".") if snap.menor_preco else snap.erro
        print(f"{snap.ts}  {combo.ida}/{combo.volta}  {marca}")

    print(f"\n{gravados} retrato(s) em {caminho}", file=sys.stderr)
    return 0


def cmd_horarios(client: SeatsAeroClient | None, args: argparse.Namespace) -> int:
    """Analisa o histórico e sugere a que horas rodar."""
    print(render_horarios(ler(Path(args.arquivo))))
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

    # ---------------------------------------------- dinheiro × milhas

    def add_janelas(p: argparse.ArgumentParser) -> None:
        p.add_argument("--de", required=True, help="Origem IATA, ex.: CNF.")
        p.add_argument("--para", required=True, help="Destino IATA, ex.: SSA.")
        p.add_argument("--cabine", help="economy (padrão), premium, business, first.")
        p.add_argument("--adultos", type=int, default=1, help="Passageiros adultos.")
        p.add_argument(
            "--carnaval",
            type=int,
            metavar="ANO",
            help="Preset: ida da quarta anterior ao sábado de Carnaval, "
                 "volta da quarta de Cinzas ao sábado seguinte.",
        )
        p.add_argument(
            "--data",
            help="Dia único, sem desvio de data. Combine com --volta para ida e volta "
                 "em datas fixas; sozinho, busca só ida.",
        )
        p.add_argument("--volta", help="Data única de volta, para usar junto de --data.")
        p.add_argument("--ida-de", help="Início da janela de ida YYYY-MM-DD.")
        p.add_argument("--ida-ate", help="Fim da janela de ida YYYY-MM-DD.")
        p.add_argument("--volta-de", help="Início da janela de volta YYYY-MM-DD.")
        p.add_argument("--volta-ate", help="Fim da janela de volta YYYY-MM-DD.")
        p.add_argument("--so-ida", action="store_true", help="Busca só de ida.")
        p.add_argument("--min-noites", type=int, default=1, help="Descarta estadias curtas.")

    cp = sub.add_parser("comparar", help="Cruza dinheiro × milhas e calcula R$/1.000 milhas.")
    add_janelas(cp)
    cp.add_argument("--direto", action="store_true", help="Somente voos sem escala.")
    cp.add_argument("--programas", help="Restringe as fontes, ex.: smiles,aeroplan.")
    cp.add_argument(
        "--min-assentos",
        type=int,
        default=1,
        help="Descarta resgates com menos assentos que isto (padrão 1 — a API "
             "marca como disponível oferta com 0 assentos).",
    )
    cp.add_argument(
        "--cotacao",
        help="Câmbio do dia para as taxas em moeda estrangeira, ex.: USD=5.40,CAD=3.95.",
    )
    cp.add_argument(
        "--azul-pelo-mundo",
        metavar="RAZAO",
        help="Converte a tarifa em pontos TudoAzul (tarifa Comercial do Azul Pelo "
             "Mundo, que não depende de assento-prêmio). Aceite a razão direta "
             "(ex.: 40 = 40 pontos por real) ou uma cotação observada no site "
             "(ex.: 46400@1161 = 46.400 pontos por R$ 1.161).",
    )
    cp.set_defaults(func=cmd_comparar, precisa_chave=False)

    mo = sub.add_parser("monitorar", help="Tira um retrato de preço para o histórico.")
    add_janelas(mo)
    mo.add_argument("--arquivo", default=str(HISTORICO_PADRAO), help="JSONL do histórico.")
    mo.add_argument(
        "--so-primeiro",
        action="store_true",
        help="Amostra só a primeira combinação — barato para rodar de hora em hora.",
    )
    mo.set_defaults(func=cmd_monitorar, precisa_chave=False)

    ho = sub.add_parser("horarios", help="Diz a que horas a rota costuma reprecificar.")
    ho.add_argument("--arquivo", default=str(HISTORICO_PADRAO), help="JSONL do histórico.")
    ho.set_defaults(func=cmd_horarios, precisa_chave=False)

    return parser


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = build_parser().parse_args(argv)

    # `comparar`, `monitorar` e `horarios` funcionam sem chave — o lado
    # dinheiro não depende do seats.aero. Só exige a chave quem precisa dela.
    precisa_chave = getattr(args, "precisa_chave", True)
    client: SeatsAeroClient | None = None

    try:
        if precisa_chave:
            client = SeatsAeroClient(args.chave)
        else:
            try:
                client = SeatsAeroClient(args.chave)
            except SeatsAeroError:
                client = None  # segue só com o lado dinheiro
        code = args.func(client, args)
    except SeatsAeroError as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 1
    except ValueError as exc:
        print(f"erro: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130

    limite = client.rate_limit.summary() if client else None
    if limite and not args.raw:
        print(f"[rate limit] {limite}", file=sys.stderr)
    return code


if __name__ == "__main__":
    raise SystemExit(main())
