"""Compara resgate em milhas contra a tarifa paga em dinheiro.

A conta que decide é sempre a mesma: as milhas não economizam o preço cheio da
passagem, economizam o preço **menos as taxas** que você paga mesmo assim. O
que sobra, dividido pelas milhas, é quanto cada milheiro (1.000 milhas) está
valendo naquele resgate. Se valer menos do que você paga para comprar milhas,
o resgate é ruim — melhor pagar em dinheiro e guardar as milhas.
"""

from __future__ import annotations

from dataclasses import dataclass

# Quanto costuma custar comprar 1.000 milhas em promoção, em reais. Serve só
# como régua padrão; cada um tem o seu custo real de aquisição.
CUSTO_MILHEIRO_PADRAO = 20.00


@dataclass
class Comparacao:
    milhas: int
    taxas: float
    dinheiro: float
    custo_milheiro: float

    @property
    def economia(self) -> float:
        """Quanto o resgate tira do bolso em relação a pagar a tarifa."""
        return self.dinheiro - self.taxas

    @property
    def valor_milheiro(self) -> float:
        """Quanto cada 1.000 milhas está valendo neste resgate, em reais."""
        return self.economia / self.milhas * 1000

    @property
    def custo_equivalente(self) -> float:
        """Quanto sairia comprar essas milhas e pagar as taxas."""
        return self.milhas / 1000 * self.custo_milheiro + self.taxas

    @property
    def vale_a_pena(self) -> bool:
        return self.valor_milheiro > self.custo_milheiro

    @property
    def diferenca(self) -> float:
        """Positivo: o resgate ganha da compra. Negativo: pagar sai melhor."""
        return self.dinheiro - self.custo_equivalente


def comparar(
    *,
    milhas: int,
    taxas: float,
    dinheiro: float,
    custo_milheiro: float = CUSTO_MILHEIRO_PADRAO,
) -> Comparacao:
    if milhas <= 0:
        raise ValueError("A quantidade de milhas precisa ser maior que zero.")
    if dinheiro < 0 or taxas < 0:
        raise ValueError("Preço e taxas não podem ser negativos.")
    if custo_milheiro <= 0:
        raise ValueError("O custo do milheiro precisa ser maior que zero.")
    return Comparacao(
        milhas=milhas, taxas=taxas, dinheiro=dinheiro, custo_milheiro=custo_milheiro
    )


def brl(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def render(c: Comparacao) -> str:
    milhas = f"{c.milhas:,}".replace(",", ".")
    linhas = [
        f"Resgate ....... {milhas} milhas + {brl(c.taxas)} de taxas",
        f"Tarifa paga ... {brl(c.dinheiro)}",
        "",
        f"Economia real ......... {brl(c.economia)}  (tarifa menos as taxas do resgate)",
        f"Valor do milheiro ..... {brl(c.valor_milheiro)} por 1.000 milhas",
        f"Sua régua ............. {brl(c.custo_milheiro)} por 1.000 milhas",
        "",
        f"Comprar as milhas e emitir sairia por {brl(c.custo_equivalente)}.",
    ]

    if c.economia <= 0:
        linhas.append(
            "\nAs taxas do resgate custam mais que a tarifa. Pagar em dinheiro, sem dúvida."
        )
    elif c.vale_a_pena:
        linhas.append(
            f"\nUsar milhas VALE A PENA: cada milheiro rende {brl(c.valor_milheiro)}, "
            f"acima dos {brl(c.custo_milheiro)} que você paga por ele. "
            f"Vantagem de {brl(c.diferenca)}."
        )
    else:
        linhas.append(
            f"\nMELHOR PAGAR: o milheiro só rende {brl(c.valor_milheiro)} aqui, "
            f"abaixo dos {brl(c.custo_milheiro)} que ele custa. "
            f"Pagando a tarifa você guarda {milhas} milhas e ainda "
            f"{'perde' if c.diferenca > 0 else 'economiza'} {brl(abs(c.diferenca))}."
        )
    return "\n".join(linhas)
