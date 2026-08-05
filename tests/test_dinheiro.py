"""Testes do lado dinheiro (Google Flights) — não tocam na rede.

O fixture é um recorte de HTML real da busca CNF↔SSA, incluindo uma linha
duplicada de propósito para exercitar a deduplicação.
"""

import base64
import unittest
from pathlib import Path

from milhas.dinheiro import (
    CashFare,
    LayoutChanged,
    build_tfs,
    cheapest,
    dedupe,
    parse_fares,
)

FIXTURE = Path(__file__).parent / "fixtures" / "google_flights_cnf_ssa.html"


class TestBuildTfs(unittest.TestCase):
    def test_so_ida_marca_trip_2(self):
        tfs = build_tfs([("2027-02-03", "CNF", "SSA")])
        # campo 19 varint = tag 0x98 0x01, valor 2
        self.assertIn(b"\x98\x01\x02", base64.b64decode(tfs))

    def test_ida_e_volta_marca_trip_1(self):
        tfs = build_tfs([("2027-02-03", "CNF", "SSA"), ("2027-02-10", "SSA", "CNF")])
        self.assertIn(b"\x98\x01\x01", base64.b64decode(tfs))

    def test_datas_e_aeroportos_entram_no_payload(self):
        cru = base64.b64decode(build_tfs([("2027-02-03", "CNF", "SSA")]))
        self.assertIn(b"2027-02-03", cru)
        self.assertIn(b"CNF", cru)
        self.assertIn(b"SSA", cru)

    def test_cabine_muda_o_payload(self):
        eco = build_tfs([("2027-02-03", "CNF", "SSA")], cabin="Y")
        exe = build_tfs([("2027-02-03", "CNF", "SSA")], cabin="J")
        self.assertNotEqual(eco, exe)

    def test_recusa_cabine_desconhecida(self):
        with self.assertRaises(ValueError):
            build_tfs([("2027-02-03", "CNF", "SSA")], cabin="Z")

    def test_recusa_zero_ou_tres_trechos(self):
        with self.assertRaises(ValueError):
            build_tfs([])
        with self.assertRaises(ValueError):
            build_tfs([("2027-02-03", "CNF", "SSA")] * 3)

    def test_recusa_zero_passageiros(self):
        with self.assertRaises(ValueError):
            build_tfs([("2027-02-03", "CNF", "SSA")], adults=0)

    def test_recusa_data_none(self):
        # Montar o trecho de volta à mão numa busca só de ida produzia
        # (None, destino, origem) e estourava um AttributeError obscuro.
        with self.assertRaises(ValueError) as ctx:
            build_tfs([("2027-01-06", "PNT", "SCL"), (None, "SCL", "PNT")])
        self.assertIn("Trecho 1", str(ctx.exception))

    def test_recusa_aeroporto_vazio(self):
        with self.assertRaises(ValueError):
            build_tfs([("2027-01-06", "", "SCL")])

    def test_recusa_trecho_com_tamanho_errado(self):
        with self.assertRaises(ValueError):
            build_tfs([("2027-01-06", "PNT")])

    def test_base64_valido(self):
        base64.b64decode(build_tfs([("2027-02-03", "CNF", "SSA")]), validate=True)


class TestParseFares(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = FIXTURE.read_text(encoding="utf-8")
        cls.fares = parse_fares(cls.page)

    def test_extrai_alguma_coisa(self):
        self.assertTrue(self.fares)

    def test_deduplica_linha_repetida(self):
        assinaturas = {
            (f.price, f.depart, f.arrive, f.duration_min, f.stops, tuple(f.airlines))
            for f in self.fares
        }
        self.assertEqual(len(assinaturas), len(self.fares))

    def test_preco_vira_inteiro_sem_separador(self):
        for f in self.fares:
            self.assertIsInstance(f.price, int)
            self.assertGreater(f.price, 0)

    def test_campos_essenciais_preenchidos(self):
        for f in self.fares:
            self.assertIsNotNone(f.depart, f"sem horário de saída: {f}")
            self.assertIsNotNone(f.duration_min, f"sem duração: {f}")
            self.assertIsNotNone(f.stops, f"sem escalas: {f}")

    def test_rota_reconhecida(self):
        for f in self.fares:
            self.assertEqual(f.origin, "CNF")
            self.assertEqual(f.destination, "SSA")

    def test_sem_escalas_vira_zero(self):
        # "Sem escalas" tem S maiúsculo no HTML do Google — o parser não pode
        # depender de minúscula.
        diretos = [f for f in self.fares if f.stops == 0]
        self.assertTrue(diretos, "nenhum voo direto reconhecido no fixture")
        self.assertEqual(diretos[0].stops_label, "direto")

    def test_paradas_contadas(self):
        rotulos = {f.stops_label for f in self.fares}
        self.assertTrue(
            rotulos & {"1 parada", "2 paradas"},
            f"nenhuma escala reconhecida, só {rotulos}",
        )

    def test_marca_ida_e_volta(self):
        self.assertTrue(all(f.round_trip for f in self.fares))

    def test_companhia_identificada(self):
        self.assertTrue(all(f.airlines for f in self.fares))

    def test_pagina_sem_voos_mas_com_preco_devolve_vazio(self):
        self.assertEqual(parse_fares("<div>nada aqui, mas R$ 100</div>"), [])

    def test_pagina_irreconhecivel_levanta_layout_changed(self):
        with self.assertRaises(LayoutChanged):
            parse_fares("<html><body>totalmente diferente</body></html>")


class TestAuxiliares(unittest.TestCase):
    def test_duration_label(self):
        self.assertEqual(CashFare(price=1, currency="BRL", duration_min=100).duration_label, "1h40")
        self.assertEqual(CashFare(price=1, currency="BRL", duration_min=60).duration_label, "1h00")
        self.assertEqual(CashFare(price=1, currency="BRL").duration_label, "?")

    def test_stops_label(self):
        mk = lambda n: CashFare(price=1, currency="BRL", stops=n)
        self.assertEqual(mk(0).stops_label, "direto")
        self.assertEqual(mk(1).stops_label, "1 parada")
        self.assertEqual(mk(2).stops_label, "2 paradas")

    def test_cheapest(self):
        a = CashFare(price=500, currency="BRL")
        b = CashFare(price=300, currency="BRL")
        self.assertIs(cheapest([a, b]), b)
        self.assertIsNone(cheapest([]))

    def test_dedupe_preserva_ordem(self):
        a = CashFare(price=100, currency="BRL", depart="08:00")
        b = CashFare(price=200, currency="BRL", depart="09:00")
        self.assertEqual([f.price for f in dedupe([a, b, a])], [100, 200])


if __name__ == "__main__":
    unittest.main()
