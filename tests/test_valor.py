"""Testes da comparação milhas x dinheiro."""

import unittest

from milhas.valor import comparar, render


class TestComparacao(unittest.TestCase):
    def test_economia_desconta_as_taxas(self):
        c = comparar(milhas=70000, taxas=87.87, dinheiro=1850.00)
        self.assertAlmostEqual(c.economia, 1762.13, places=2)

    def test_valor_do_milheiro(self):
        c = comparar(milhas=70000, taxas=87.87, dinheiro=1850.00)
        self.assertAlmostEqual(c.valor_milheiro, 25.17, places=2)
        self.assertTrue(c.vale_a_pena)

    def test_resgate_ruim_quando_milheiro_rende_pouco(self):
        # 110.000 milhas por uma tarifa de R$ 1.200 dá menos de R$ 11 o milheiro.
        c = comparar(milhas=110000, taxas=86.16, dinheiro=1200.00)
        self.assertLess(c.valor_milheiro, 20.0)
        self.assertFalse(c.vale_a_pena)

    def test_custo_equivalente_soma_compra_mais_taxas(self):
        c = comparar(milhas=70000, taxas=87.87, dinheiro=1850.00, custo_milheiro=20.0)
        self.assertAlmostEqual(c.custo_equivalente, 1487.87, places=2)
        self.assertAlmostEqual(c.diferenca, 362.13, places=2)

    def test_regua_propria_muda_o_veredito(self):
        dados = dict(milhas=70000, taxas=87.87, dinheiro=1850.00)
        self.assertTrue(comparar(**dados, custo_milheiro=20.0).vale_a_pena)
        self.assertFalse(comparar(**dados, custo_milheiro=30.0).vale_a_pena)

    def test_taxas_maiores_que_a_tarifa(self):
        c = comparar(milhas=20000, taxas=300.0, dinheiro=250.0)
        self.assertLess(c.economia, 0)
        self.assertIn("Pagar em dinheiro", render(c))

    def test_milhas_zero_levanta(self):
        with self.assertRaises(ValueError):
            comparar(milhas=0, taxas=10.0, dinheiro=500.0)

    def test_valores_negativos_levantam(self):
        with self.assertRaises(ValueError):
            comparar(milhas=1000, taxas=-1.0, dinheiro=500.0)


class TestRender(unittest.TestCase):
    def test_moeda_em_padrao_brasileiro(self):
        texto = render(comparar(milhas=70000, taxas=87.87, dinheiro=1850.00))
        self.assertIn("R$ 1.850,00", texto)
        self.assertIn("70.000 milhas", texto)

    def test_veredito_positivo(self):
        self.assertIn("VALE A PENA", render(comparar(milhas=70000, taxas=87.87, dinheiro=1850.0)))

    def test_veredito_negativo(self):
        self.assertIn("MELHOR PAGAR", render(comparar(milhas=110000, taxas=86.16, dinheiro=1200.0)))


if __name__ == "__main__":
    unittest.main()
