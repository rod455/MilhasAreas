"""Testes do parsing e da renderização — não tocam na rede."""

import unittest

from milhas.format import (
    filter_offers,
    parse_cabins,
    render_table,
    sort_offers,
    summarize,
    to_offers,
)

AVAILABILITY = {
    "ID": "abc123",
    "Date": "2026-09-14",
    "Source": "smiles",
    "TaxesCurrency": "BRL",
    "TaxesCurrencySymbol": "R$ ",
    "Route": {"OriginAirport": "GRU", "DestinationAirport": "LIS", "Source": "smiles"},
    "YAvailable": True,
    "YMileageCost": "35000",
    "YDirectMileageCost": 33000,
    "YTotalTaxes": 21240,
    "YRemainingSeats": 5,
    "YAirlines": "TP",
    "YDirect": True,
    "JAvailable": "true",
    "JMileageCost": "60000",
    "JTotalTaxes": 31240,
    "JRemainingSeats": 2,
    "JAirlines": "LH, LX",
    "JDirect": False,
    "WAvailable": False,
    "FAvailable": False,
}


class TestToOffers(unittest.TestCase):
    def test_explode_apenas_cabines_disponiveis(self):
        offers = to_offers(AVAILABILITY)
        self.assertEqual({o.cabin for o in offers}, {"Y", "J"})

    def test_aceita_bool_e_string_em_available(self):
        # YAvailable é bool, JAvailable é a string "true".
        self.assertEqual(len(to_offers(AVAILABILITY)), 2)

    def test_voo_direto_usa_custo_direto(self):
        economica = next(o for o in to_offers(AVAILABILITY) if o.cabin == "Y")
        self.assertTrue(economica.direct)
        self.assertEqual(economica.miles, 33000)

    def test_voo_com_conexao_usa_custo_padrao(self):
        executiva = next(o for o in to_offers(AVAILABILITY) if o.cabin == "J")
        self.assertFalse(executiva.direct)
        self.assertEqual(executiva.miles, 60000)

    def test_taxas_convertidas_de_centavos(self):
        executiva = next(o for o in to_offers(AVAILABILITY) if o.cabin == "J")
        self.assertAlmostEqual(executiva.taxes, 312.40, places=2)

    def test_rota_e_metadados(self):
        offer = to_offers(AVAILABILITY)[0]
        self.assertEqual((offer.origin, offer.destination), ("GRU", "LIS"))
        self.assertEqual(offer.source, "smiles")
        self.assertEqual(offer.availability_id, "abc123")
        self.assertEqual(offer.date, "2026-09-14")

    def test_campos_ausentes_nao_quebram(self):
        offers = to_offers({"JAvailable": True})
        self.assertEqual(len(offers), 1)
        self.assertIsNone(offers[0].miles)
        self.assertIsNone(offers[0].seats)
        self.assertEqual(offers[0].origin, "?")

    def test_payload_vazio(self):
        self.assertEqual(to_offers({}), [])

    def test_data_iso_com_hora_e_truncada(self):
        offers = to_offers({"JAvailable": True, "Date": "2026-09-14T00:00:00Z"})
        self.assertEqual(offers[0].date, "2026-09-14")


class TestFiltros(unittest.TestCase):
    def setUp(self):
        self.offers = to_offers(AVAILABILITY)

    def test_filtra_por_cabine(self):
        result = filter_offers(self.offers, cabins={"J"})
        self.assertEqual([o.cabin for o in result], ["J"])

    def test_filtra_somente_diretos(self):
        result = filter_offers(self.offers, direct_only=True)
        self.assertEqual([o.cabin for o in result], ["Y"])

    def test_filtra_por_teto_de_milhas(self):
        self.assertEqual(len(filter_offers(self.offers, max_miles=40000)), 1)

    def test_filtra_por_assentos_minimos(self):
        self.assertEqual(len(filter_offers(self.offers, min_seats=3)), 1)

    def test_milhas_desconhecidas_sao_descartadas_com_teto(self):
        offers = to_offers({"JAvailable": True})
        self.assertEqual(filter_offers(offers, max_miles=100000), [])


class TestOrdenacao(unittest.TestCase):
    def test_ordena_por_milhas(self):
        result = sort_offers(to_offers(AVAILABILITY), key="miles")
        self.assertEqual([o.miles for o in result], [33000, 60000])

    def test_milhas_nulas_vao_para_o_fim(self):
        offers = to_offers(AVAILABILITY) + to_offers({"FAvailable": True})
        self.assertIsNone(sort_offers(offers, key="miles")[-1].miles)


class TestRender(unittest.TestCase):
    def test_tabela_tem_uma_linha_por_oferta(self):
        table = render_table(sort_offers(to_offers(AVAILABILITY)))
        self.assertIn("GRU→LIS", table)
        self.assertIn("60.000", table)
        self.assertIn("R$ 312,40".replace(",", "."), table.replace(",", "."))
        self.assertEqual(len(table.splitlines()), 4)  # cabeçalho + régua + 2

    def test_lista_vazia_tem_mensagem(self):
        self.assertIn("Nenhuma disponibilidade", render_table([]))

    def test_resumo_traz_o_menor_preco_por_cabine(self):
        resumo = summarize(to_offers(AVAILABILITY))
        self.assertIn("Executiva: 60.000", resumo)
        self.assertIn("Econômica: 33.000", resumo)


class TestParseCabins(unittest.TestCase):
    def test_nome_por_extenso(self):
        self.assertEqual(parse_cabins("business"), {"J"})

    def test_lista_combinada(self):
        self.assertEqual(parse_cabins("business,first"), {"J", "F"})

    def test_codigo_da_api(self):
        self.assertEqual(parse_cabins("J"), {"J"})

    def test_vazio_vira_none(self):
        self.assertIsNone(parse_cabins(None))
        self.assertIsNone(parse_cabins(""))

    def test_cabine_invalida_levanta(self):
        with self.assertRaises(ValueError):
            parse_cabins("primeira_classe")


if __name__ == "__main__":
    unittest.main()
