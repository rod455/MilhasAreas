"""Cliente HTTP para a Partner API do seats.aero.

Usa apenas a biblioteca padrão do Python — nada para instalar.
Autenticação via header ``Partner-Authorization``.
"""

from __future__ import annotations

import json
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any, Iterator

BASE_URL = "https://seats.aero/partnerapi"
USER_AGENT = "MilhasAreas/0.1"

# Códigos de cabine usados como prefixo nos campos da resposta
# (YMileageCost, JAvailable, FRemainingSeats, ...).
CABINS = {
    "economy": "Y",
    "premium": "W",
    "business": "J",
    "first": "F",
}
CABIN_LABEL = {
    "Y": "Econômica",
    "W": "Premium",
    "J": "Executiva",
    "F": "Primeira",
}


class SeatsAeroError(RuntimeError):
    """Falha ao falar com a API do seats.aero."""

    def __init__(self, message: str, *, status: int | None = None, body: str | None = None):
        super().__init__(message)
        self.status = status
        self.body = body


class AuthError(SeatsAeroError):
    """Chave ausente, inválida ou sem permissão para o endpoint."""


class RateLimited(SeatsAeroError):
    """Estourou o limite de requisições do plano."""

    def __init__(self, message: str, *, retry_after: float | None = None, **kwargs: Any):
        super().__init__(message, **kwargs)
        self.retry_after = retry_after


class NetworkBlocked(SeatsAeroError):
    """A conexão nem saiu — proxy corporativo, firewall ou política de egress."""


@dataclass
class RateLimit:
    """Último estado de rate limit reportado pelos headers da resposta."""

    limit: int | None = None
    remaining: int | None = None
    reset: str | None = None

    def summary(self) -> str | None:
        if self.remaining is None:
            return None
        total = f"/{self.limit}" if self.limit is not None else ""
        extra = f", reset em {self.reset}" if self.reset else ""
        return f"{self.remaining}{total} requisições restantes{extra}"


def _clean(params: dict[str, Any]) -> dict[str, Any]:
    """Remove chaves nulas e normaliza booleanos para o formato da API."""
    out: dict[str, Any] = {}
    for key, value in params.items():
        if value is None or value == "":
            continue
        if isinstance(value, bool):
            out[key] = "true" if value else "false"
        elif isinstance(value, (list, tuple, set)):
            joined = ",".join(str(v) for v in value if v)
            if joined:
                out[key] = joined
        else:
            out[key] = str(value)
    return out


class SeatsAeroClient:
    """Wrapper fino sobre os endpoints da Partner API."""

    def __init__(
        self,
        api_key: str | None = None,
        *,
        base_url: str = BASE_URL,
        timeout: float = 45.0,
        max_retries: int = 3,
    ):
        key = api_key or os.environ.get("SEATS_AERO_API_KEY", "").strip()
        if not key:
            raise AuthError(
                "Chave da API não encontrada. Defina SEATS_AERO_API_KEY no ambiente "
                "ou em um arquivo .env (veja .env.example)."
            )
        self.api_key = key
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.rate_limit = RateLimit()
        # True quando a última paginação parou no teto de páginas, não no fim.
        self.truncated = False

    # ------------------------------------------------------------------ HTTP

    def _absorb_rate_limit(self, headers: Any) -> None:
        def pick(*names: str) -> str | None:
            for name in names:
                value = headers.get(name)
                if value:
                    return value
            return None

        def as_int(value: str | None) -> int | None:
            try:
                return int(value) if value is not None else None
            except (TypeError, ValueError):
                return None

        self.rate_limit = RateLimit(
            limit=as_int(pick("x-ratelimit-limit", "ratelimit-limit")),
            remaining=as_int(pick("x-ratelimit-remaining", "ratelimit-remaining")),
            reset=pick("x-ratelimit-reset", "ratelimit-reset"),
        )

    def _get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        url = f"{self.base_url}{path}"
        if params:
            url = f"{url}?{urllib.parse.urlencode(_clean(params))}"

        request = urllib.request.Request(
            url,
            headers={
                "Partner-Authorization": self.api_key,
                "Accept": "application/json",
                "User-Agent": USER_AGENT,
            },
        )

        last_error: Exception | None = None
        for attempt in range(self.max_retries + 1):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    self._absorb_rate_limit(response.headers)
                    payload = response.read().decode("utf-8", errors="replace")
                    if not payload.strip():
                        return {}
                    try:
                        return json.loads(payload)
                    except json.JSONDecodeError as exc:
                        raise SeatsAeroError(
                            f"Resposta não é JSON válido: {exc}", body=payload[:500]
                        ) from exc

            except urllib.error.HTTPError as exc:
                self._absorb_rate_limit(exc.headers)
                body = exc.read().decode("utf-8", errors="replace")[:500]

                if exc.code in (401, 403):
                    raise AuthError(
                        f"HTTP {exc.code} — chave rejeitada ou sem acesso a {path}. "
                        "Confira SEATS_AERO_API_KEY e o plano da sua assinatura.",
                        status=exc.code,
                        body=body,
                    ) from exc

                if exc.code == 429:
                    retry_after = exc.headers.get("Retry-After")
                    wait = float(retry_after) if retry_after and retry_after.isdigit() else 2.0 * (2**attempt)
                    if attempt < self.max_retries:
                        time.sleep(min(wait, 60.0))
                        last_error = exc
                        continue
                    raise RateLimited(
                        "HTTP 429 — limite de requisições estourado.",
                        status=429,
                        body=body,
                        retry_after=wait,
                    ) from exc

                if 500 <= exc.code < 600 and attempt < self.max_retries:
                    time.sleep(2.0 * (2**attempt))
                    last_error = exc
                    continue

                raise SeatsAeroError(
                    f"HTTP {exc.code} em {path}: {body or exc.reason}",
                    status=exc.code,
                    body=body,
                ) from exc

            except urllib.error.URLError as exc:
                reason = str(exc.reason)
                # Proxies de egress recusam o CONNECT antes do TLS subir.
                if "403" in reason or "407" in reason or "tunnel" in reason.lower():
                    raise NetworkBlocked(
                        f"A conexão com {self.base_url} foi bloqueada pela rede "
                        f"({reason}). Não é problema de chave: o tráfego não sai desta "
                        "máquina. Libere seats.aero na política de rede e tente de novo."
                    ) from exc
                if attempt < self.max_retries:
                    time.sleep(2.0 * (2**attempt))
                    last_error = exc
                    continue
                raise NetworkBlocked(f"Falha de rede ao chamar {path}: {reason}") from exc

        raise SeatsAeroError(f"Esgotou as tentativas em {path}: {last_error}")

    # ------------------------------------------------------------- endpoints

    def search(
        self,
        *,
        origin: str | list[str],
        destination: str | list[str],
        start_date: str,
        end_date: str,
        cabin: str | None = None,
        sources: str | list[str] | None = None,
        carriers: str | list[str] | None = None,
        only_direct: bool | None = None,
        include_trips: bool | None = None,
        take: int = 500,
        skip: int | None = None,
        cursor: int | None = None,
        order_by: str | None = None,
    ) -> dict[str, Any]:
        """Busca disponibilidade viva. Uma página por chamada."""
        return self._get(
            "/search",
            {
                "origin_airport": origin,
                "destination_airport": destination,
                "start_date": start_date,
                "end_date": end_date,
                "cabin": cabin,
                "sources": sources,
                "carriers": carriers,
                "only_direct_flights": only_direct,
                "include_trips": include_trips,
                "take": take,
                "skip": skip,
                "cursor": cursor,
                "order_by": order_by,
            },
        )

    def _paginate(
        self, fetch: Any, *, max_pages: int, kwargs: dict[str, Any]
    ) -> Iterator[dict[str, Any]]:
        """Percorre a paginação por ``skip``.

        O campo ``cursor`` da resposta **não** é um cursor de página: é um
        timestamp Unix que se repete de página em página. Passá-lo de volta
        devolve a primeira página para sempre — 60 páginas viram 60 cópias das
        mesmas 1000 linhas. Só ``skip`` avança de verdade.

        Quando ``max_pages`` acaba antes de ``hasMore`` virar falso, marca
        ``self.truncated`` para quem chamou poder avisar em vez de fingir
        que a lista está completa.
        """
        kwargs.pop("cursor", None)
        skip: int = kwargs.pop("skip", None) or 0
        self.truncated = False

        for _ in range(max_pages):
            page = fetch(skip=skip or None, **kwargs)
            rows = page.get("data") or []
            yield from rows

            if not page.get("hasMore") or not rows:
                return
            skip += len(rows)

        self.truncated = True

    def search_all(self, *, max_pages: int = 20, **kwargs: Any) -> Iterator[dict[str, Any]]:
        """Percorre a paginação e entrega cada disponibilidade individualmente."""
        return self._paginate(self.search, max_pages=max_pages, kwargs=kwargs)

    def availability(
        self,
        *,
        source: str,
        cabin: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        origin_region: str | None = None,
        destination_region: str | None = None,
        take: int = 500,
        skip: int | None = None,
        cursor: int | None = None,
        order_by: str | None = None,
    ) -> dict[str, Any]:
        """Disponibilidade em lote de um programa inteiro, sem par origem/destino."""
        return self._get(
            "/availability",
            {
                "source": source,
                "cabin": cabin,
                "start_date": start_date,
                "end_date": end_date,
                "origin_region": origin_region,
                "destination_region": destination_region,
                "take": take,
                "skip": skip,
                "cursor": cursor,
                "order_by": order_by,
            },
        )

    def availability_all(self, *, max_pages: int = 5, **kwargs: Any) -> Iterator[dict[str, Any]]:
        """Paginação do ``/availability`` — cuidado: um programa inteiro é enorme."""
        return self._paginate(self.availability, max_pages=max_pages, kwargs=kwargs)

    def routes(self, source: str) -> Any:
        """Todas as rotas cobertas por um programa (ex.: ``lifemiles``, ``smiles``)."""
        return self._get("/routes", {"source": source})

    def trips(self, availability_id: str) -> Any:
        """Voos concretos (números, horários, conexões) de uma disponibilidade."""
        return self._get(f"/trips/{urllib.parse.quote(availability_id)}")

    def get(self, availability_id: str) -> Any:
        """Uma disponibilidade específica pelo ID."""
        return self._get(f"/get/{urllib.parse.quote(availability_id)}")
