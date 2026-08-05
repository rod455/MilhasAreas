"""Normalização e exibição dos resultados de disponibilidade."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterable

from .api import CABIN_LABEL, CABINS


@dataclass
class Offer:
    """Uma disponibilidade achatada em uma linha por cabine."""

    availability_id: str
    date: str
    origin: str
    destination: str
    cabin: str  # Y / W / J / F
    miles: int | None
    taxes: float | None
    currency: str
    seats: int | None
    airlines: str
    direct: bool
    source: str

    @property
    def cabin_label(self) -> str:
        return CABIN_LABEL.get(self.cabin, self.cabin)


def _as_int(value: Any) -> int | None:
    """A API mistura int e str numérica no mesmo campo."""
    if value is None or value == "":
        return None
    try:
        return int(str(value).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def _as_bool(value: Any) -> bool:
    return value is True or str(value).strip().lower() == "true"


def to_offers(availability: dict[str, Any]) -> list[Offer]:
    """Explode uma disponibilidade em uma Offer por cabine disponível."""
    route = availability.get("Route") or {}
    origin = route.get("OriginAirport") or availability.get("OriginAirport") or "?"
    destination = route.get("DestinationAirport") or availability.get("DestinationAirport") or "?"
    source = availability.get("Source") or route.get("Source") or "?"
    date = availability.get("Date") or availability.get("ParsedDate") or "?"
    availability_id = str(availability.get("ID") or availability.get("Id") or "")
    # A resposta real traz só TaxesCurrency ("USD", "CAD", "BRL"); o símbolo é opcional.
    currency = availability.get("TaxesCurrencySymbol") or availability.get("TaxesCurrency") or ""

    offers: list[Offer] = []
    for code in ("Y", "W", "J", "F"):
        if not _as_bool(availability.get(f"{code}Available")):
            continue

        direct = _as_bool(availability.get(f"{code}Direct"))
        miles = _as_int(availability.get(f"{code}MileageCost"))
        if direct:
            miles = _as_int(availability.get(f"{code}DirectMileageCost")) or miles

        # TotalTaxes vem na menor unidade da moeda (centavos).
        raw_taxes = _as_int(availability.get(f"{code}TotalTaxes"))
        taxes = raw_taxes / 100.0 if raw_taxes is not None else None

        offers.append(
            Offer(
                availability_id=availability_id,
                date=str(date)[:10],
                origin=origin,
                destination=destination,
                cabin=code,
                miles=miles,
                taxes=taxes,
                currency=currency,
                seats=_as_int(availability.get(f"{code}RemainingSeats")),
                airlines=str(availability.get(f"{code}Airlines") or "").strip(),
                direct=direct,
                source=source,
            )
        )
    return offers


def filter_offers(
    offers: Iterable[Offer],
    *,
    cabins: set[str] | None = None,
    max_miles: int | None = None,
    min_seats: int | None = None,
    direct_only: bool = False,
) -> list[Offer]:
    result = []
    for offer in offers:
        if cabins and offer.cabin not in cabins:
            continue
        if direct_only and not offer.direct:
            continue
        if max_miles is not None and (offer.miles is None or offer.miles > max_miles):
            continue
        if min_seats is not None and (offer.seats is None or offer.seats < min_seats):
            continue
        result.append(offer)
    return result


def sort_offers(offers: list[Offer], key: str = "miles") -> list[Offer]:
    if key == "date":
        return sorted(offers, key=lambda o: (o.date, o.miles if o.miles is not None else 1 << 30))
    return sorted(offers, key=lambda o: (o.miles if o.miles is not None else 1 << 30, o.date))


# --------------------------------------------------------------------- tabela

_HEADERS = ["Data", "Rota", "Cabine", "Milhas", "Taxas", "Assentos", "Cias", "Voo", "Programa"]


def _money(offer: Offer) -> str:
    """Formata as taxas no padrão brasileiro, prefixadas pela moeda: ``USD 27,70``."""
    if offer.taxes is None:
        return "—"
    value = f"{offer.taxes:,.2f}".replace(",", "\x00").replace(".", ",").replace("\x00", ".")
    currency = offer.currency.strip()
    return f"{currency} {value}" if currency else value


def _cell(offer: Offer) -> list[str]:
    return [
        offer.date,
        f"{offer.origin}→{offer.destination}",
        offer.cabin_label,
        f"{offer.miles:,}".replace(",", ".") if offer.miles is not None else "—",
        _money(offer),
        str(offer.seats) if offer.seats is not None else "—",
        offer.airlines or "—",
        "direto" if offer.direct else "conexão",
        offer.source,
    ]


def render_table(offers: list[Offer]) -> str:
    if not offers:
        return "Nenhuma disponibilidade bateu com os filtros."

    rows = [_HEADERS] + [_cell(o) for o in offers]
    widths = [max(len(row[i]) for row in rows) for i in range(len(_HEADERS))]

    def line(row: list[str]) -> str:
        return "  ".join(cell.ljust(widths[i]) for i, cell in enumerate(row)).rstrip()

    out = [line(_HEADERS), "  ".join("-" * w for w in widths)]
    out.extend(line(row) for row in rows[1:])
    return "\n".join(out)


def summarize(offers: list[Offer]) -> str:
    """Uma linha por cabine com o menor preço encontrado."""
    if not offers:
        return ""
    best: dict[str, Offer] = {}
    for offer in offers:
        if offer.miles is None:
            continue
        current = best.get(offer.cabin)
        if current is None or offer.miles < (current.miles or 1 << 30):
            best[offer.cabin] = offer

    parts = []
    for code in ("Y", "W", "J", "F"):
        offer = best.get(code)
        if offer:
            miles = f"{offer.miles:,}".replace(",", ".")
            parts.append(f"{CABIN_LABEL[code]}: {miles} ({offer.date}, {offer.source})")
    return "Melhor preço — " + " | ".join(parts) if parts else ""


def parse_cabins(value: str | None) -> set[str] | None:
    """Aceita 'business', 'J', ou 'business,first'."""
    if not value:
        return None
    codes = set()
    for token in value.split(","):
        token = token.strip().lower()
        if not token:
            continue
        if token in CABINS:
            codes.add(CABINS[token])
        elif token.upper() in CABIN_LABEL:
            codes.add(token.upper())
        else:
            raise ValueError(
                f"Cabine desconhecida: {token!r}. Use economy, premium, business ou first."
            )
    return codes or None
