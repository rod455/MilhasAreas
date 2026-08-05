"""Tarifas em dinheiro via Google Flights.

Usa apenas a biblioteca padrão. O Google Flights aceita a busca inteira
codificada no parâmetro ``tfs`` — um protobuf em base64 — e devolve os
resultados já renderizados no HTML, sem precisar executar JavaScript.

O protobuf é montado à mão aqui (varint + campos length-delimited) para
manter o projeto sem dependências.

    from milhas.dinheiro import GoogleFlightsClient
    cli = GoogleFlightsClient()
    fares = cli.search([("2027-02-03", "CNF", "SSA"), ("2027-02-10", "SSA", "CNF")])

Aviso: isto é scraping. O HTML do Google muda sem aviso. Toda a extração
está concentrada em ``parse_fares`` e falha alto com ``LayoutChanged`` em
vez de devolver preço errado calado.
"""

from __future__ import annotations

import base64
import html as _html
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Iterable, Sequence

BASE_URL = "https://www.google.com/travel/flights"
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)

# Códigos de cabine do protobuf do Google. Propositalmente iguais aos
# rótulos de api.CABIN_LABEL para o comparador cruzar os dois lados.
SEAT_CODE = {"Y": 1, "W": 2, "J": 3, "F": 4}


class DinheiroError(RuntimeError):
    """Falha ao buscar tarifa em dinheiro."""


class LayoutChanged(DinheiroError):
    """A página respondeu, mas não veio nenhum voo no formato esperado.

    Quase sempre significa que o Google mexeu no HTML e o parser precisa
    de ajuste — não que a rota esteja sem voos.
    """


class NetworkBlocked(DinheiroError):
    """A conexão nem saiu — proxy, firewall ou política de egress."""


# ------------------------------------------------------------------ protobuf


def _varint(n: int) -> bytes:
    out = b""
    while True:
        byte = n & 0x7F
        n >>= 7
        out += bytes([byte | 0x80]) if n else bytes([byte])
        if not n:
            return out


def _tag(num: int, wire: int) -> bytes:
    return _varint((num << 3) | wire)


def _string(num: int, value: str) -> bytes:
    raw = value.encode("utf-8")
    return _tag(num, 2) + _varint(len(raw)) + raw


def _submessage(num: int, body: bytes) -> bytes:
    return _tag(num, 2) + _varint(len(body)) + body


def _int(num: int, value: int) -> bytes:
    return _tag(num, 0) + _varint(value)


def _leg(date: str, origin: str, destination: str, max_stops: int | None) -> bytes:
    body = _string(2, date)
    if max_stops is not None:
        body += _int(5, max_stops)
    body += _submessage(13, _string(2, origin))
    body += _submessage(14, _string(2, destination))
    return body


def build_tfs(
    legs: Sequence[tuple[str, str, str]],
    *,
    cabin: str = "Y",
    adults: int = 1,
    max_stops: int | None = None,
) -> str:
    """Monta o parâmetro ``tfs``.

    ``legs`` são tuplas ``(data ISO, origem, destino)``. Um trecho vira
    busca só-ida; dois trechos viram ida e volta.
    """
    if not 1 <= len(legs) <= 2:
        raise ValueError("Passe 1 trecho (só ida) ou 2 trechos (ida e volta).")
    for indice, trecho in enumerate(legs):
        if len(trecho) != 3 or not all(isinstance(campo, str) and campo for campo in trecho):
            raise ValueError(
                f"Trecho {indice} inválido: {trecho!r}. Esperado "
                "(data ISO, origem, destino) com os três preenchidos — um None "
                "aqui costuma ser trecho de volta montado à mão numa busca só de ida."
            )
    if cabin not in SEAT_CODE:
        raise ValueError(f"Cabine desconhecida: {cabin!r}. Use uma de {sorted(SEAT_CODE)}.")
    if adults < 1:
        raise ValueError("Precisa de pelo menos 1 passageiro.")

    body = b"".join(_submessage(3, _leg(d, o, x, max_stops)) for d, o, x in legs)
    body += _int(8, 1) * adults  # cada passageiro adulto entra como uma entrada
    body += _int(9, SEAT_CODE[cabin])
    body += _int(19, 1 if len(legs) == 2 else 2)  # 1=ida e volta, 2=só ida
    return base64.b64encode(body).decode("ascii")


# -------------------------------------------------------------------- parser


@dataclass
class CashFare:
    """Um itinerário com preço em dinheiro."""

    price: int  # em reais, já sem centavos (o Google arredonda na listagem)
    currency: str
    airlines: list[str] = field(default_factory=list)
    depart: str | None = None
    arrive: str | None = None
    duration_min: int | None = None
    stops: int | None = None
    origin: str | None = None
    destination: str | None = None
    round_trip: bool = False

    @property
    def airline(self) -> str:
        return ", ".join(self.airlines) if self.airlines else "?"

    @property
    def duration_label(self) -> str:
        if self.duration_min is None:
            return "?"
        return f"{self.duration_min // 60}h{self.duration_min % 60:02d}"

    @property
    def stops_label(self) -> str:
        if self.stops is None:
            return "?"
        if self.stops == 0:
            return "direto"
        return f"{self.stops} parada" + ("s" if self.stops > 1 else "")


_ROW_RE = re.compile(r'<li class="pIav2d".*?</li>', re.S)
_TAGS_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")

_PRICE_RE = re.compile(r"R\$\s?([\d.]+)")
_TIME_RE = re.compile(r"\|(\d{2}:\d{2})\|")
_DURATION_RE = re.compile(r"\|(\d+)\s*h(?:\s*(\d+)\s*min)?\|")
_STOPS_RE = re.compile(r"\|(Sem escalas|(\d+) parada[s]?)\|")
_IATA_RE = re.compile(r"\|([A-Z]{3})\|Aeroporto")
_ROUNDTRIP_RE = re.compile(r"\|ida e volta\|")

# Cias que aparecem no mercado que este projeto cobre. Uma cia fora desta
# lista não invalida a linha — só deixa `airlines` vazio.
_AIRLINES = (
    "Azul", "Gol", "LATAM", "Voepass", "Passaredo", "TAP", "TAP Air Portugal",
    "American Airlines", "United", "Delta", "Air France", "KLM", "Iberia",
    "Air Europa", "Lufthansa", "Swiss", "British Airways", "Emirates",
    "Qatar Airways", "Turkish Airlines", "Copa", "Avianca", "Aerolineas Argentinas",
    "Ita", "SKY", "JetSMART",
)
_AIRLINE_RE = re.compile("|".join(re.escape(a) for a in sorted(_AIRLINES, key=len, reverse=True)))


_PIPES_RE = re.compile(r"\|+")


def _flatten(fragment: str) -> str:
    """Troca as tags por ``|`` para os campos virarem células delimitadas.

    Tags aninhadas viram pipes seguidos, então colapsa a repetição para os
    padrões abaixo poderem ancorar em ``|campo|``.
    """
    text = _html.unescape(_SPACE_RE.sub(" ", _TAGS_RE.sub("|", fragment)))
    return _PIPES_RE.sub("|", text)


def parse_fares(page: str) -> list[CashFare]:
    """Extrai os itinerários de uma página de resultados do Google Flights."""
    rows = _ROW_RE.findall(page)
    if not rows:
        # Distingue "rota sem voos" de "o HTML mudou". Se a página nem tem a
        # marca de moeda, o layout provavelmente mudou.
        if "R$" in page or "US$" in page or "&#36;" in page:
            return []
        raise LayoutChanged(
            "Nenhum voo encontrado no HTML e nenhum preço reconhecível. "
            "O layout do Google Flights provavelmente mudou — o parser em "
            "milhas/dinheiro.py precisa de ajuste."
        )

    fares: list[CashFare] = []
    for row in rows:
        text = _flatten(row)

        price_match = _PRICE_RE.search(text)
        if not price_match:
            continue
        price = int(price_match.group(1).replace(".", ""))

        times = _TIME_RE.findall(text)
        duration = _DURATION_RE.search(text)
        stops_match = _STOPS_RE.search(text)
        iatas = _IATA_RE.findall(text)

        if stops_match:
            stops = 0 if stops_match.group(1) == "Sem escalas" else int(stops_match.group(2))
        else:
            stops = None

        fares.append(
            CashFare(
                price=price,
                currency="BRL",
                airlines=sorted(set(_AIRLINE_RE.findall(text))),
                depart=times[0] if times else None,
                arrive=times[1] if len(times) > 1 else None,
                duration_min=(
                    int(duration.group(1)) * 60 + int(duration.group(2) or 0)
                    if duration
                    else None
                ),
                stops=stops,
                origin=iatas[0] if iatas else None,
                destination=iatas[1] if len(iatas) > 1 else None,
                round_trip=bool(_ROUNDTRIP_RE.search(text)),
            )
        )

    if not fares:
        raise LayoutChanged(
            f"{len(rows)} linhas de voo no HTML, mas nenhum preço foi extraído. "
            "O formato do preço provavelmente mudou."
        )
    return dedupe(fares)


def dedupe(fares: Iterable[CashFare]) -> list[CashFare]:
    """Remove itinerários repetidos, preservando a ordem.

    O Google lista o mesmo voo em blocos diferentes da página ("melhores"
    e "todos"), então a mesma opção aparece mais de uma vez.
    """
    seen: set[tuple] = set()
    out: list[CashFare] = []
    for fare in fares:
        key = (fare.price, fare.depart, fare.arrive, fare.duration_min,
               fare.stops, tuple(fare.airlines))
        if key not in seen:
            seen.add(key)
            out.append(fare)
    return out


# -------------------------------------------------------------------- cliente


class GoogleFlightsClient:
    """Busca tarifas em dinheiro no Google Flights."""

    def __init__(
        self,
        *,
        timeout: float = 45.0,
        language: str = "pt-BR",
        country: str = "BR",
        currency: str = "BRL",
    ):
        self.timeout = timeout
        self.language = language
        self.country = country
        self.currency = currency

    def url_for(
        self,
        legs: Sequence[tuple[str, str, str]],
        *,
        cabin: str = "Y",
        adults: int = 1,
        max_stops: int | None = None,
    ) -> str:
        query = urllib.parse.urlencode(
            {
                "tfs": build_tfs(legs, cabin=cabin, adults=adults, max_stops=max_stops),
                "hl": self.language,
                "gl": self.country,
                "curr": self.currency,
                "tfu": "EgQIABABIgA",  # pede a listagem completa, não o resumo
            }
        )
        return f"{BASE_URL}?{query}"

    def fetch(self, url: str) -> str:
        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT,
                "Accept-Language": f"{self.language},{self.language.split('-')[0]};q=0.9",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as exc:
            raise DinheiroError(
                f"Google Flights respondeu HTTP {exc.code}. "
                "Pode ser bloqueio anti-bot — tente de novo mais tarde."
            ) from exc
        except urllib.error.URLError as exc:
            raise NetworkBlocked(
                f"Não consegui alcançar o Google Flights: {exc.reason}. "
                "Confira a política de rede do ambiente."
            ) from exc

    def search(
        self,
        legs: Sequence[tuple[str, str, str]],
        *,
        cabin: str = "Y",
        adults: int = 1,
        max_stops: int | None = None,
    ) -> list[CashFare]:
        """Devolve os itinerários ordenados do mais barato para o mais caro."""
        page = self.fetch(self.url_for(legs, cabin=cabin, adults=adults, max_stops=max_stops))
        return sorted(parse_fares(page), key=lambda f: f.price)


def cheapest(fares: Iterable[CashFare]) -> CashFare | None:
    fares = list(fares)
    return min(fares, key=lambda f: f.price) if fares else None
