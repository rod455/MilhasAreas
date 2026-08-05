"""Cruza tarifa em dinheiro (Google Flights) com resgate em milhas (seats.aero).

A pergunta que este módulo responde é sempre a mesma: *vale queimar milha?*
A resposta é o **cpm** — quanto cada milha economiza de dinheiro:

    cpm = (preço em dinheiro − taxas do resgate) / milhas × 1000

Ou seja, quantos reais você "compra" com 1.000 milhas. Quanto maior, melhor
o resgate. Abaixo do que você paga para comprar milha, não compensa.
"""

from __future__ import annotations

import itertools
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Iterable, Sequence

from .dinheiro import CashFare, GoogleFlightsClient
from .format import Offer

# Referência de mercado: comprar milha no Brasil costuma sair entre R$ 16 e
# R$ 22 por 1.000 (varia muito com promoção). Abaixo dessa faixa, o resgate
# está pior do que simplesmente comprar a passagem.
CPM_REFERENCIA = 18.0

# Tradução da cabine interna (Y/W/J/F) para o nome que a API do seats.aero usa.
CABIN_API_NAME = {"Y": "economy", "W": "premium", "J": "business", "F": "first"}

# As taxas do seats.aero vêm na moeda do programa: Smiles em BRL, AAdvantage
# em USD, Aeroplan em CAD. Comparar com um preço em reais exige converter —
# sem isso, USD 6,90 vira R$ 6,90 e o resgate parece melhor do que é.
#
# Nenhuma API de câmbio é alcançável do ambiente remoto, então estas cotações
# são um fallback estático. Estão desatualizadas por definição: passe
# `--cotacao USD=5.40,CAD=3.95` para usar as do dia. Toda linha que depender
# do fallback sai marcada com `~` no cpm.
COTACOES_FALLBACK = {
    "BRL": 1.0,
    "USD": 5.40,
    "CAD": 3.95,
    "EUR": 5.90,
    "GBP": 6.90,
}


@dataclass
class TaxaFixa:
    """Resgate a taxa fixa, tipo Azul Pelo Mundo na tarifa Comercial.

    Programas como o Azul Pelo Mundo não dependem de assento-prêmio: eles
    convertem a tarifa de mercado em pontos. Isso muda tudo em relação ao
    resgate tradicional —

    - não existe "disponibilidade": qualquer voo vendido pode ser emitido;
    - o seats.aero nunca vai listar essas ofertas, porque não são award;
    - o custo em pontos acompanha o preço em dinheiro, então monitorar a
      tarifa já é monitorar o custo em pontos.

    A Azul não publica a razão pontos/real e ela varia com rota, parceira e
    categoria do cliente. Por isso ela entra aqui como parâmetro: você
    consulta uma vez no site e informa o que viu.
    """

    pontos_por_real: float
    nome: str = "Azul Pelo Mundo"

    def __post_init__(self) -> None:
        if self.pontos_por_real <= 0:
            raise ValueError("A razão pontos/real precisa ser positiva.")

    @classmethod
    def de_cotacao(cls, pontos: float, reais: float, nome: str = "Azul Pelo Mundo") -> "TaxaFixa":
        """Deriva a razão de uma cotação observada: 46.400 pontos por R$ 1.161."""
        if reais <= 0:
            raise ValueError("O valor em reais da cotação precisa ser positivo.")
        return cls(pontos_por_real=pontos / reais, nome=nome)

    def pontos(self, preco_brl: float) -> int:
        return round(preco_brl * self.pontos_por_real)

    @property
    def cpm(self) -> float:
        """Reais por 1.000 pontos — constante, por ser taxa fixa."""
        return 1000.0 / self.pontos_por_real


def converter(valor: float | None, moeda: str, cotacoes: dict[str, float]) -> tuple[float | None, bool]:
    """Converte para BRL. Devolve ``(valor, exato)``.

    ``exato`` é falso quando a moeda precisou de uma cotação estimada — o
    chamador usa isso para marcar o resultado em vez de fingir precisão.
    """
    if valor is None:
        return None, True
    codigo = (moeda or "BRL").strip().upper()
    if codigo in ("BRL", "R$", ""):
        return valor, True
    taxa = cotacoes.get(codigo)
    if taxa is None:
        return None, False
    return valor * taxa, False


@dataclass
class Combo:
    """Um par ida/volta com os dois lados precificados."""

    ida: str
    volta: str | None  # None = só ida
    origem: str
    destino: str
    cash: CashFare | None = None
    milhas_ida: Offer | None = None
    milhas_volta: Offer | None = None
    cotacoes: dict[str, float] = field(default_factory=lambda: dict(COTACOES_FALLBACK))
    taxa_fixa: TaxaFixa | None = None

    @property
    def pontos_taxa_fixa(self) -> int | None:
        """Custo em pontos num programa de taxa fixa, derivado da tarifa."""
        if self.taxa_fixa is None or self.cash is None:
            return None
        return self.taxa_fixa.pontos(self.cash.price)

    @property
    def so_ida(self) -> bool:
        return self.volta is None

    @property
    def noites(self) -> int | None:
        if self.volta is None:
            return None
        return (date.fromisoformat(self.volta) - date.fromisoformat(self.ida)).days

    def legs(self) -> list[tuple[str, str, str]]:
        """Trechos no formato que o Google Flights espera."""
        trechos = [(self.ida, self.origem, self.destino)]
        if self.volta is not None:
            trechos.append((self.volta, self.destino, self.origem))
        return trechos

    @property
    def programas(self) -> str:
        """Programas de milhagem dos dois trechos, ex.: ``smiles/aeroplan``."""
        pernas = [o.source for o in (self.milhas_ida, self.milhas_volta) if o]
        if not pernas:
            return "—"
        return pernas[0] if len(set(pernas)) == 1 else "/".join(pernas)

    @property
    def assentos(self) -> int | None:
        """Assentos do trecho mais apertado — é ele que limita a reserva."""
        vagas = [o.seats for o in (self.milhas_ida, self.milhas_volta) if o and o.seats is not None]
        return min(vagas) if vagas else None

    @property
    def _pernas_milhas(self) -> list[Offer] | None:
        """As ofertas de milhas necessárias, ou None se faltar alguma."""
        precisa = [self.milhas_ida] if self.so_ida else [self.milhas_ida, self.milhas_volta]
        if any(o is None or o.miles is None for o in precisa):
            return None
        return precisa  # type: ignore[return-value]

    @property
    def milhas_total(self) -> int | None:
        pernas = self._pernas_milhas
        return sum(o.miles for o in pernas) if pernas else None

    @property
    def taxas_total(self) -> float | None:
        """Taxas dos dois trechos somadas, já convertidas para BRL."""
        valor, _ = self._taxas()
        return valor

    @property
    def taxas_exatas(self) -> bool:
        """Falso quando alguma perna precisou de cotação estimada."""
        _, exato = self._taxas()
        return exato

    def _taxas(self) -> tuple[float | None, bool]:
        pernas = self._pernas_milhas
        if pernas is None:
            return None, True
        total = 0.0
        exato = True
        for oferta in pernas:
            valor, ok = converter(oferta.taxes or 0.0, oferta.taxes_currency, self.cotacoes)
            if valor is None:
                return None, False  # moeda sem cotação — não dá para comparar
            total += valor
            exato = exato and ok
        return total, exato

    @property
    def cpm(self) -> float | None:
        """Reais economizados por 1.000 milhas. ``None`` se faltar um lado."""
        milhas = self.milhas_total
        if not milhas or self.cash is None:
            return None
        taxas = self.taxas_total
        if taxas is None:
            return None
        economia = self.cash.price - taxas
        if economia <= 0:
            return 0.0
        return economia / milhas * 1000

    @property
    def veredito(self) -> str:
        cpm = self.cpm
        if cpm is None:
            return "sem comparação"
        if cpm >= CPM_REFERENCIA * 1.25:
            return "ótimo resgate"
        if cpm >= CPM_REFERENCIA:
            return "vale a milha"
        return "melhor pagar"


def pascoa(ano: int) -> date:
    """Domingo de Páscoa pelo algoritmo de Meeus/Butcher (calendário gregoriano)."""
    a = ano % 19
    b, c = divmod(ano, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes, dia = divmod(h + l - 7 * m + 114, 31)
    return date(ano, mes, dia + 1)


@dataclass
class Carnaval:
    """As datas âncora do Carnaval de um ano."""

    ano: int
    sabado: date
    terca: date
    cinzas: date

    @classmethod
    def do_ano(cls, ano: int) -> "Carnaval":
        terca = pascoa(ano) - timedelta(days=47)
        return cls(
            ano=ano,
            sabado=terca - timedelta(days=3),
            terca=terca,
            cinzas=terca + timedelta(days=1),
        )

    @property
    def quarta_antes(self) -> date:
        """A quarta-feira anterior ao sábado de Carnaval."""
        return self.sabado - timedelta(days=3)

    def janela_ida(self) -> list[str]:
        """Quarta antes do Carnaval até o sábado de Carnaval."""
        return [
            (self.quarta_antes + timedelta(days=i)).isoformat()
            for i in range((self.sabado - self.quarta_antes).days + 1)
        ]

    def janela_volta(self) -> list[str]:
        """Quarta de Cinzas até o sábado seguinte."""
        return [(self.cinzas + timedelta(days=i)).isoformat() for i in range(4)]


def janela(inicio: str, dias: int) -> list[str]:
    """Lista de datas ISO a partir de ``inicio``, inclusive."""
    primeiro = date.fromisoformat(inicio)
    return [(primeiro + timedelta(days=i)).isoformat() for i in range(dias)]


def combos(
    idas: Sequence[str],
    voltas: Sequence[str] | None,
    origem: str,
    destino: str,
    *,
    min_noites: int = 1,
) -> list[Combo]:
    """Produto cartesiano ida × volta, descartando voltas antes da ida.

    ``voltas=None`` (ou vazio) produz combos só-ida, um por data.
    """
    if not voltas:
        return [Combo(ida=ida, volta=None, origem=origem, destino=destino) for ida in idas]

    saida = []
    for ida, volta in itertools.product(idas, voltas):
        combo = Combo(ida=ida, volta=volta, origem=origem, destino=destino)
        if combo.noites is not None and combo.noites >= min_noites:
            saida.append(combo)
    return saida


def preencher_dinheiro(
    lista: Iterable[Combo],
    *,
    cabin: str = "Y",
    adults: int = 1,
    client: GoogleFlightsClient | None = None,
    direto: bool = False,
    on_error=None,
) -> None:
    """Busca a tarifa em dinheiro de cada combo, no lugar.

    Falha de um combo não derruba os outros — o erro vai para ``on_error``
    e aquele combo fica sem lado dinheiro.
    """
    cliente = client or GoogleFlightsClient()
    for combo in lista:
        try:
            fares = cliente.search(
                combo.legs(), cabin=cabin, adults=adults, max_stops=0 if direto else None
            )
        except Exception as exc:  # noqa: BLE001 — um combo ruim não pode parar a rodada
            if on_error:
                on_error(combo, exc)
            continue
        if fares:
            combo.cash = fares[0]


def preencher_milhas(
    lista: Sequence[Combo],
    client,
    *,
    cabin: str = "Y",
    sources: str | None = None,
    min_assentos: int = 1,
) -> None:
    """Busca o resgate em milhas de cada perna e casa com os combos, no lugar.

    Faz duas chamadas ao seats.aero (uma por sentido) cobrindo a janela
    inteira, em vez de uma por combo — a grade toda cabe em dois requests.

    ``min_assentos`` existe porque a API marca ``YAvailable: true`` em
    ofertas com ``YRemainingSeats: 0``. Sem o filtro, a tarifa mais barata
    da grade costuma ser justamente uma que não dá para reservar — e ela
    envenena o cpm para cima.
    """
    from .format import to_offers

    if not lista:
        return
    origem, destino = lista[0].origem, lista[0].destino
    idas = sorted({c.ida for c in lista})
    voltas = sorted({c.volta for c in lista if c.volta is not None})

    def buscar(de: str, para: str, datas: Sequence[str]) -> dict[str, Offer]:
        linhas = client.search_all(
            origin=de,
            destination=para,
            start_date=datas[0],
            end_date=datas[-1],
            cabin=CABIN_API_NAME.get(cabin),
            sources=sources,
        )
        # Guarda a oferta mais barata de cada data, entre as reserváveis.
        por_data: dict[str, Offer] = {}
        for linha in linhas:
            for oferta in to_offers(linha):
                if oferta.cabin != cabin or oferta.miles is None:
                    continue
                # Assento desconhecido (None) passa; zero explícito não.
                if oferta.seats is not None and oferta.seats < min_assentos:
                    continue
                atual = por_data.get(oferta.date)
                if atual is None or oferta.miles < atual.miles:
                    por_data[oferta.date] = oferta
        return por_data

    ida_por_data = buscar(origem, destino, idas)
    volta_por_data = buscar(destino, origem, voltas) if voltas else {}
    for combo in lista:
        combo.milhas_ida = ida_por_data.get(combo.ida)
        if combo.volta is not None:
            combo.milhas_volta = volta_por_data.get(combo.volta)


def melhor(lista: Iterable[Combo]) -> Combo | None:
    """O combo mais barato em dinheiro."""
    com_preco = [c for c in lista if c.cash]
    return min(com_preco, key=lambda c: c.cash.price) if com_preco else None


def melhor_cpm(lista: Iterable[Combo]) -> Combo | None:
    """O combo onde a milha rende mais."""
    com_cpm = [c for c in lista if c.cpm]
    return max(com_cpm, key=lambda c: c.cpm) if com_cpm else None


def render(lista: Sequence[Combo]) -> str:
    """Tabela de texto com os dois lados lado a lado."""
    if not lista:
        return "Nenhuma combinação para comparar."

    so_ida = all(c.so_ida for c in lista)
    fixa = next((c.taxa_fixa for c in lista if c.taxa_fixa), None)
    col_fixa = f"  {fixa.nome[:16]:>16}" if fixa else ""
    if so_ida:
        cab = (
            f"{'Data':<11} {'Dinheiro':>10}  {'Cia':<10} {'Voo':<9} {'Horário':<14} "
            f"{'Milhas':>8}  {'Taxas':>8}  {'Programa':<12} {'Vagas':>5}  "
            f"{'R$/1k mi':>9}{col_fixa}  Veredito"
        )
    else:
        cab = (
            f"{'Ida':<11} {'Volta':<11} {'N':>2}  {'Dinheiro':>10}  {'Cia':<10} "
            f"{'Voo':<9} {'Milhas':>8}  {'Taxas':>8}  {'Programa':<12} {'Vagas':>5}  "
            f"{'R$/1k mi':>9}{col_fixa}  Veredito"
        )
    linhas = [cab, "-" * len(cab)]
    aproximado = False
    for c in sorted(lista, key=lambda x: (x.cash.price if x.cash else 10**9)):
        preco = f"R$ {c.cash.price:,}".replace(",", ".") if c.cash else "—"
        cia = c.cash.airline[:10] if c.cash else "—"
        voo = c.cash.stops_label if c.cash else "—"
        milhas = f"{c.milhas_total:,}".replace(",", ".") if c.milhas_total else "—"
        taxas = f"R$ {c.taxas_total:,.0f}".replace(",", ".") if c.taxas_total is not None else "—"
        vagas = str(c.assentos) if c.assentos is not None else "—"
        if c.cpm:
            marca = "" if c.taxas_exatas else "~"
            aproximado = aproximado or not c.taxas_exatas
            cpm = f"{marca}{c.cpm:,.2f}".replace(".", ",")
        else:
            cpm = "—"
        if fixa:
            pontos = c.pontos_taxa_fixa
            val_fixa = f"  {pontos:>16,}".replace(",", ".") if pontos else f"  {'—':>16}"
        else:
            val_fixa = ""

        if so_ida:
            horario = (
                f"{c.cash.depart}→{c.cash.arrive}" if c.cash and c.cash.depart else "—"
            )
            linhas.append(
                f"{c.ida:<11} {preco:>10}  {cia:<10} {voo:<9} {horario:<14} "
                f"{milhas:>8}  {taxas:>8}  {c.programas[:12]:<12} {vagas:>5}  "
                f"{cpm:>9}{val_fixa}  {c.veredito}"
            )
        else:
            linhas.append(
                f"{c.ida:<11} {str(c.volta):<11} {c.noites:>2}  {preco:>10}  {cia:<10} "
                f"{voo:<9} {milhas:>8}  {taxas:>8}  {c.programas[:12]:<12} {vagas:>5}  "
                f"{cpm:>9}{val_fixa}  {c.veredito}"
            )
    if aproximado:
        linhas.append(
            "\n~ taxas convertidas com cotação estimada — passe --cotacao USD=x,CAD=y "
            "para o câmbio do dia."
        )
    if fixa:
        linhas.append(
            f"\n{fixa.nome}: {fixa.pontos_por_real:.1f} pontos por real "
            f"(R$ {fixa.cpm:.2f} por 1.000 pontos, fixo). Não depende de "
            "assento-prêmio — qualquer voo da tabela pode ser emitido."
        )
    return "\n".join(linhas)
