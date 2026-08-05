"""Histórico de preços e descoberta do horário de atualização.

Ninguém sabe de antemão a que horas uma rota reprecifica. Em vez de chutar,
este módulo tira retratos periódicos da mesma busca, guarda tudo em JSONL e
depois olha *quando* o preço mudou de um retrato para o outro.

    python3 -m milhas monitorar   # tira um retrato e anexa ao histórico
    python3 -m milhas horarios    # diz a que horas a rota costuma mudar

O arquivo é JSONL de propósito: cada retrato é uma linha, dá para anexar sem
reescrever nada e o git faz diff de forma legível. Isso importa porque a
rotina agendada roda em container efêmero — o histórico só sobrevive se for
commitado no repositório.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Iterable, Sequence

# O Brasil não usa horário de verão desde 2019, então UTC-3 é fixo. Ainda
# assim tenta o zoneinfo primeiro, que é correto se a regra mudar de novo.
try:  # pragma: no cover - depende do tzdata do sistema
    from zoneinfo import ZoneInfo

    TZ_BR = ZoneInfo("America/Sao_Paulo")
except Exception:  # pragma: no cover
    TZ_BR = timezone(timedelta(hours=-3), "BRT")

HISTORICO_PADRAO = Path("historico/precos.jsonl")


@dataclass
class Snapshot:
    """Um retrato de preço de uma busca, num instante."""

    ts: str  # ISO 8601 em UTC
    origem: str
    destino: str
    ida: str
    volta: str | None  # None quando a busca é só de ida
    cabine: str
    menor_preco: int | None
    moeda: str = "BRL"
    n_ofertas: int = 0
    # Assinatura do conjunto inteiro de preços. Duas buscas com o mesmo menor
    # preço podem ter mudado no resto da grade — isto detecta esse caso.
    assinatura: str = ""
    precos: list[int] = field(default_factory=list)
    erro: str | None = None

    @property
    def quando(self) -> datetime:
        return datetime.fromisoformat(self.ts)

    @property
    def hora_br(self) -> int:
        return self.quando.astimezone(TZ_BR).hour

    @property
    def chave(self) -> tuple:
        """Identifica a busca (não o instante)."""
        return (self.origem, self.destino, self.ida, self.volta, self.cabine)


def agora_utc() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def assinar(precos: Sequence[int]) -> str:
    """Assinatura curta e estável do conjunto de preços."""
    import hashlib

    crua = ",".join(str(p) for p in sorted(precos))
    return hashlib.sha256(crua.encode()).hexdigest()[:12]


def gravar(snapshot: Snapshot, caminho: Path = HISTORICO_PADRAO) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with caminho.open("a", encoding="utf-8") as arquivo:
        arquivo.write(json.dumps(asdict(snapshot), ensure_ascii=False) + "\n")


def ler(caminho: Path = HISTORICO_PADRAO) -> list[Snapshot]:
    if not caminho.is_file():
        return []
    saida = []
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        linha = linha.strip()
        if not linha:
            continue
        try:
            saida.append(Snapshot(**json.loads(linha)))
        except (json.JSONDecodeError, TypeError):
            continue  # linha corrompida não invalida o histórico inteiro
    return saida


# ----------------------------------------------------- análise de atualização


@dataclass
class Mudanca:
    """Uma alteração de preço detectada entre dois retratos consecutivos."""

    chave: tuple
    de: Snapshot
    para: Snapshot

    @property
    def delta(self) -> int | None:
        if self.de.menor_preco is None or self.para.menor_preco is None:
            return None
        return self.para.menor_preco - self.de.menor_preco

    @property
    def horas_incerteza(self) -> float:
        """Largura da janela onde a mudança pode ter acontecido."""
        return (self.para.quando - self.de.quando).total_seconds() / 3600

    @property
    def hora_br(self) -> int:
        """Hora (BRT) atribuída à mudança — a do retrato que a detectou."""
        return self.para.hora_br


def detectar_mudancas(snapshots: Iterable[Snapshot]) -> list[Mudanca]:
    """Compara retratos consecutivos da mesma busca."""
    por_busca: dict[tuple, list[Snapshot]] = defaultdict(list)
    for s in snapshots:
        if s.erro is None:
            por_busca[s.chave].append(s)

    mudancas = []
    for chave, lista in por_busca.items():
        lista.sort(key=lambda s: s.ts)
        for anterior, atual in zip(lista, lista[1:]):
            if anterior.assinatura != atual.assinatura:
                mudancas.append(Mudanca(chave=chave, de=anterior, para=atual))
    return mudancas


def histograma_por_hora(mudancas: Iterable[Mudanca]) -> dict[int, int]:
    """Quantas mudanças caíram em cada hora do dia (BRT)."""
    contagem = {h: 0 for h in range(24)}
    for m in mudancas:
        contagem[m.hora_br] += 1
    return contagem


def cobertura_por_hora(snapshots: Iterable[Snapshot]) -> dict[int, int]:
    """Quantos retratos foram tirados em cada hora — o denominador.

    Sem isto o histograma engana: uma hora com mais amostras acumula mais
    mudanças só por ter sido observada mais vezes.
    """
    contagem = {h: 0 for h in range(24)}
    for s in snapshots:
        if s.erro is None:
            contagem[s.hora_br] += 1
    return contagem


def melhor_horario(
    snapshots: Sequence[Snapshot], *, min_amostras: int = 3
) -> tuple[int | None, str]:
    """Sugere a hora (BRT) de rodar a conferência diária.

    A ideia é rodar *logo depois* da hora em que a rota mais reprecifica,
    para pegar o preço do dia já assentado. Devolve ``(hora, explicação)``;
    hora é ``None`` enquanto não houver amostra suficiente.
    """
    lista = [s for s in snapshots if s.erro is None]
    if not lista:
        return None, "Histórico vazio — rode `monitorar` algumas vezes antes."

    mudancas = detectar_mudancas(lista)
    cobertura = cobertura_por_hora(lista)
    horas_observadas = sum(1 for n in cobertura.values() if n >= min_amostras)

    if not mudancas:
        return None, (
            f"{len(lista)} retratos, nenhuma mudança de preço ainda. "
            "Ou a rota está estável, ou falta tempo de observação."
        )
    if horas_observadas < 6:
        return None, (
            f"{len(mudancas)} mudanças em {len(lista)} retratos, mas só "
            f"{horas_observadas} horas do dia têm {min_amostras}+ amostras. "
            "Continue coletando antes de fixar o horário."
        )

    # Taxa de mudança por hora observada, não contagem crua.
    hist = histograma_por_hora(mudancas)
    taxas = {
        h: hist[h] / cobertura[h]
        for h in range(24)
        if cobertura[h] >= min_amostras
    }
    pico = max(taxas, key=lambda h: taxas[h])
    sugerida = (pico + 1) % 24
    return sugerida, (
        f"Pico de reprecificação às {pico:02d}h BRT "
        f"({taxas[pico]:.0%} dos retratos daquela hora vieram diferentes). "
        f"Sugestão: rodar às {sugerida:02d}h, logo depois do preço assentar. "
        f"Base: {len(mudancas)} mudanças em {len(lista)} retratos."
    )


def render_horarios(snapshots: Sequence[Snapshot]) -> str:
    """Relatório de texto do que o histórico já sabe."""
    lista = [s for s in snapshots if s.erro is None]
    erros = [s for s in snapshots if s.erro]
    if not lista:
        return "Histórico vazio. Rode `python3 -m milhas monitorar` para começar."

    mudancas = detectar_mudancas(lista)
    hist = histograma_por_hora(mudancas)
    cobertura = cobertura_por_hora(lista)
    inicio = min(s.quando for s in lista).astimezone(TZ_BR)
    fim = max(s.quando for s in lista).astimezone(TZ_BR)

    linhas = [
        f"Retratos: {len(lista)}   Mudanças: {len(mudancas)}   Erros: {len(erros)}",
        f"Janela:   {inicio:%d/%m %H:%M} → {fim:%d/%m %H:%M} BRT "
        f"({(fim - inicio).days}d {(fim - inicio).seconds // 3600}h)",
        "",
        f"{'Hora BRT':<9} {'Retratos':>9} {'Mudanças':>9} {'Taxa':>7}  ",
        "-" * 44,
    ]
    for h in range(24):
        if cobertura[h] == 0 and hist[h] == 0:
            continue
        taxa = hist[h] / cobertura[h] if cobertura[h] else 0
        barra = "#" * round(taxa * 20)
        linhas.append(
            f"{h:02d}h{'':<6} {cobertura[h]:>9} {hist[h]:>9} {taxa:>6.0%}  {barra}"
        )

    hora, explicacao = melhor_horario(lista)
    linhas += ["", explicacao]
    if hora is not None:
        linhas.append(f"\nCron sugerido (UTC): 0 {(hora + 3) % 24} * * *")
    return "\n".join(linhas)
