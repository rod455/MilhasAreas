"""Testes do cruzamento dinheiro × milhas e da análise de histórico."""

import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from milhas.comparar import (
    render,
    CPM_REFERENCIA,
    Carnaval,
    Combo,
    combos,
    janela,
    melhor,
    melhor_cpm,
    pascoa,
)
from milhas.dinheiro import CashFare
from milhas.format import Offer
from milhas.historico import (
    Snapshot,
    assinar,
    cobertura_por_hora,
    detectar_mudancas,
    gravar,
    histograma_por_hora,
    ler,
    melhor_horario,
)


def oferta(miles, taxes=100.0, data="2027-02-03", moeda="BRL", seats=2, source="smiles"):
    return Offer(
        availability_id="x", date=data, origin="CNF", destination="SSA",
        cabin="Y", miles=miles, taxes=taxes, currency=moeda, seats=seats,
        airlines="G3", direct=True, source=source, taxes_currency=moeda,
    )


class ClienteFalso:
    """Devolve disponibilidades cruas sem tocar na rede."""

    def __init__(self, linhas):
        self.linhas = linhas

    def search_all(self, **kwargs):
        return list(self.linhas)


def disponibilidade(source, miles, seats, data="2027-02-03", origem="CNF", destino="SSA"):
    return {
        "ID": f"{source}-{data}",
        "Date": data,
        "Source": source,
        "TaxesCurrency": "BRL",
        "Route": {"OriginAirport": origem, "DestinationAirport": destino},
        "YAvailable": True,
        "YMileageCost": str(miles),
        "YDirectMileageCost": miles,
        "YDirect": True,
        "YTotalTaxes": 3500,
        "YRemainingSeats": seats,
    }


class TestPascoaECarnaval(unittest.TestCase):
    def test_pascoa_conhecidas(self):
        # Datas verificáveis em qualquer calendário litúrgico.
        self.assertEqual(pascoa(2027), date(2027, 3, 28))
        self.assertEqual(pascoa(2026), date(2026, 4, 5))
        self.assertEqual(pascoa(2024), date(2024, 3, 31))

    def test_carnaval_2027(self):
        c = Carnaval.do_ano(2027)
        self.assertEqual(c.sabado, date(2027, 2, 6))
        self.assertEqual(c.terca, date(2027, 2, 9))
        self.assertEqual(c.cinzas, date(2027, 2, 10))

    def test_terca_e_sempre_terca_e_cinzas_sempre_quarta(self):
        for ano in range(2025, 2041):
            c = Carnaval.do_ano(ano)
            self.assertEqual(c.terca.weekday(), 1, f"{ano}: terça não é terça")
            self.assertEqual(c.cinzas.weekday(), 2, f"{ano}: cinzas não é quarta")
            self.assertEqual(c.sabado.weekday(), 5, f"{ano}: sábado não é sábado")
            self.assertEqual(c.quarta_antes.weekday(), 2, f"{ano}: quarta anterior errada")

    def test_janela_ida_vai_de_quarta_a_sabado(self):
        ida = Carnaval.do_ano(2027).janela_ida()
        self.assertEqual(ida, ["2027-02-03", "2027-02-04", "2027-02-05", "2027-02-06"])

    def test_janela_volta_vai_de_cinzas_a_sabado(self):
        volta = Carnaval.do_ano(2027).janela_volta()
        self.assertEqual(volta, ["2027-02-10", "2027-02-11", "2027-02-12", "2027-02-13"])

    def test_ano_bissexto_2028(self):
        c = Carnaval.do_ano(2028)
        self.assertEqual(c.terca, date(2028, 2, 29))
        self.assertEqual(c.cinzas, date(2028, 3, 1))


class TestCombos(unittest.TestCase):
    def test_produto_cartesiano(self):
        k = combos(["2027-02-03", "2027-02-04"], ["2027-02-10", "2027-02-11"], "CNF", "SSA")
        self.assertEqual(len(k), 4)

    def test_descarta_volta_antes_da_ida(self):
        k = combos(["2027-02-10"], ["2027-02-03"], "CNF", "SSA")
        self.assertEqual(k, [])

    def test_min_noites(self):
        k = combos(["2027-02-03"], ["2027-02-04", "2027-02-10"], "CNF", "SSA", min_noites=5)
        self.assertEqual(len(k), 1)
        self.assertEqual(k[0].volta, "2027-02-10")

    def test_noites_calculadas(self):
        c = Combo(ida="2027-02-03", volta="2027-02-10", origem="CNF", destino="SSA")
        self.assertEqual(c.noites, 7)

    def test_janela(self):
        self.assertEqual(janela("2027-02-03", 3), ["2027-02-03", "2027-02-04", "2027-02-05"])


class TestCpm(unittest.TestCase):
    def _combo(self, preco, milhas, taxas):
        c = Combo(ida="2027-02-03", volta="2027-02-10", origem="CNF", destino="SSA")
        c.cash = CashFare(price=preco, currency="BRL")
        c.milhas_ida = oferta(milhas // 2, taxas / 2)
        c.milhas_volta = oferta(milhas // 2, taxas / 2, data="2027-02-10")
        return c

    def test_cpm_desconta_taxas(self):
        # R$ 2.000 de passagem, R$ 200 de taxa, 40.000 milhas
        # → (2000-200)/40000*1000 = R$ 45 por 1.000 milhas
        self.assertAlmostEqual(self._combo(2000, 40000, 200).cpm, 45.0)

    def test_cpm_none_sem_lado_milhas(self):
        c = Combo(ida="2027-02-03", volta="2027-02-10", origem="CNF", destino="SSA")
        c.cash = CashFare(price=1000, currency="BRL")
        self.assertIsNone(c.cpm)

    def test_cpm_none_sem_lado_dinheiro(self):
        c = Combo(ida="2027-02-03", volta="2027-02-10", origem="CNF", destino="SSA")
        c.milhas_ida = oferta(20000)
        c.milhas_volta = oferta(20000)
        self.assertIsNone(c.cpm)

    def test_milhas_none_nao_quebra(self):
        c = Combo(ida="2027-02-03", volta="2027-02-10", origem="CNF", destino="SSA")
        c.cash = CashFare(price=1000, currency="BRL")
        c.milhas_ida = oferta(None)
        c.milhas_volta = oferta(20000)
        self.assertIsNone(c.milhas_total)
        self.assertIsNone(c.cpm)

    def test_taxa_maior_que_passagem_zera_cpm(self):
        self.assertEqual(self._combo(300, 40000, 500).cpm, 0.0)

    def test_veredito(self):
        self.assertEqual(self._combo(2000, 40000, 200).veredito, "ótimo resgate")
        # cpm exatamente na referência
        na_faixa = self._combo(int(CPM_REFERENCIA * 40) + 200, 40000, 200)
        self.assertEqual(na_faixa.veredito, "vale a milha")
        self.assertEqual(self._combo(500, 40000, 100).veredito, "melhor pagar")

    def test_melhor_e_melhor_cpm(self):
        barato = self._combo(1000, 40000, 100)
        rende = self._combo(3000, 20000, 100)
        self.assertIs(melhor([barato, rende]), barato)
        self.assertIs(melhor_cpm([barato, rende]), rende)


class TestSoIda(unittest.TestCase):
    """Busca de um trecho só — volta é None em toda a cadeia."""

    def _combo(self):
        return Combo(ida="2027-01-06", volta=None, origem="PNT", destino="SCL")

    def test_combos_sem_voltas_gera_um_por_data(self):
        k = combos(["2027-01-06", "2027-01-07"], None, "PNT", "SCL")
        self.assertEqual(len(k), 2)
        self.assertTrue(all(c.so_ida for c in k))
        self.assertIsNone(k[0].volta)

    def test_lista_de_voltas_vazia_equivale_a_none(self):
        self.assertEqual(len(combos(["2027-01-06"], [], "PNT", "SCL")), 1)

    def test_noites_none_em_so_ida(self):
        self.assertIsNone(self._combo().noites)

    def test_legs_tem_um_trecho(self):
        self.assertEqual(self._combo().legs(), [("2027-01-06", "PNT", "SCL")])

    def test_legs_ida_e_volta_tem_dois(self):
        c = Combo(ida="2027-02-03", volta="2027-02-10", origem="CNF", destino="SSA")
        self.assertEqual(
            c.legs(),
            [("2027-02-03", "CNF", "SSA"), ("2027-02-10", "SSA", "CNF")],
        )

    def test_milhas_total_usa_so_a_ida(self):
        c = self._combo()
        c.milhas_ida = oferta(10000)
        self.assertEqual(c.milhas_total, 10000)

    def test_ida_e_volta_ainda_exige_as_duas_pernas(self):
        c = Combo(ida="2027-02-03", volta="2027-02-10", origem="CNF", destino="SSA")
        c.milhas_ida = oferta(10000)
        self.assertIsNone(c.milhas_total)  # falta a volta

    def test_cpm_so_ida(self):
        c = self._combo()
        c.cash = CashFare(price=1161, currency="BRL")
        c.milhas_ida = oferta(10000, taxes=161.0)
        self.assertAlmostEqual(c.cpm, 100.0)  # (1161-161)/10000*1000

    def test_taxas_so_ida_nao_soma_volta(self):
        c = self._combo()
        c.milhas_ida = oferta(10000, taxes=50.0)
        self.assertEqual(c.taxas_total, 50.0)

    def test_render_so_ida_nao_mostra_coluna_volta(self):
        c = self._combo()
        c.cash = CashFare(price=1161, currency="BRL", depart="09:05", arrive="12:14")
        saida = render([c])
        self.assertIn("Data", saida)
        self.assertNotIn("Volta", saida)
        self.assertIn("09:05→12:14", saida)

    def test_render_ida_e_volta_mantem_coluna_volta(self):
        c = Combo(ida="2027-02-03", volta="2027-02-10", origem="CNF", destino="SSA")
        c.cash = CashFare(price=1853, currency="BRL")
        self.assertIn("Volta", render([c]))

    def test_preencher_milhas_nao_busca_volta(self):
        from milhas.comparar import preencher_milhas

        grade = combos(["2027-01-06"], None, "PNT", "SCL")
        preencher_milhas(grade, ClienteFalso([disponibilidade(
            "smiles", 10000, seats=4, data="2027-01-06", origem="PNT", destino="SCL")]))
        self.assertIsNotNone(grade[0].milhas_ida)
        self.assertIsNone(grade[0].milhas_volta)
        self.assertEqual(grade[0].milhas_total, 10000)


class TestConversaoDeMoeda(unittest.TestCase):
    """As taxas vêm na moeda do programa — comparar com preço em BRL exige converter."""

    def _combo(self, moeda, taxa_por_perna):
        c = Combo(ida="2027-02-03", volta="2027-02-10", origem="CNF", destino="SSA")
        c.cash = CashFare(price=2000, currency="BRL")
        c.milhas_ida = oferta(10000, taxa_por_perna, moeda=moeda)
        c.milhas_volta = oferta(10000, taxa_por_perna, moeda=moeda, data="2027-02-10")
        return c

    def test_brl_nao_converte_e_e_exato(self):
        c = self._combo("BRL", 50.0)
        self.assertEqual(c.taxas_total, 100.0)
        self.assertTrue(c.taxas_exatas)

    def test_usd_e_convertido(self):
        c = self._combo("USD", 10.0)
        c.cotacoes["USD"] = 5.0
        self.assertEqual(c.taxas_total, 100.0)  # 10 USD × 2 pernas × 5,0

    def test_usd_nao_convertido_seria_muito_mais_barato(self):
        # O bug original: USD 10 virava R$ 10 e o resgate parecia melhor.
        usd = self._combo("USD", 10.0)
        usd.cotacoes["USD"] = 5.0
        brl = self._combo("BRL", 10.0)
        self.assertLess(usd.cpm, brl.cpm)

    def test_moeda_estrangeira_marca_como_estimado(self):
        self.assertFalse(self._combo("CAD", 40.0).taxas_exatas)

    def test_moeda_sem_cotacao_nao_inventa_numero(self):
        c = self._combo("JPY", 1000.0)
        self.assertIsNone(c.taxas_total)
        self.assertIsNone(c.cpm)

    def test_simbolo_de_real_conta_como_brl(self):
        self.assertTrue(self._combo("R$", 50.0).taxas_exatas)

    def test_moeda_vazia_assume_brl(self):
        self.assertTrue(self._combo("", 50.0).taxas_exatas)

    def test_converter_direto(self):
        from milhas.comparar import converter

        self.assertEqual(converter(None, "USD", {"USD": 5.0}), (None, True))
        self.assertEqual(converter(10.0, "BRL", {}), (10.0, True))
        self.assertEqual(converter(10.0, "usd", {"USD": 5.0}), (50.0, False))
        self.assertEqual(converter(10.0, "XYZ", {}), (None, False))


class TestFiltroDeAssentos(unittest.TestCase):
    """A API marca YAvailable=true em oferta com YRemainingSeats=0."""

    def _rodar(self, linhas, **kwargs):
        from milhas.comparar import preencher_milhas

        grade = combos(["2027-02-03"], ["2027-02-10"], "CNF", "SSA")
        preencher_milhas(grade, ClienteFalso(linhas), **kwargs)
        return grade[0]

    def test_descarta_oferta_sem_assento(self):
        linhas = [
            disponibilidade("american", 7500, seats=0),
            disponibilidade("smiles", 19000, seats=9),
            disponibilidade("american", 7500, seats=0, data="2027-02-10",
                            origem="SSA", destino="CNF"),
            disponibilidade("smiles", 19000, seats=9, data="2027-02-10",
                            origem="SSA", destino="CNF"),
        ]
        combo = self._rodar(linhas)
        # A mais barata (7.500) não é reservável; tem que cair para a de 19.000.
        self.assertEqual(combo.milhas_ida.source, "smiles")
        self.assertEqual(combo.milhas_total, 38000)

    def test_sem_filtro_a_mais_barata_seria_a_inutil(self):
        linhas = [
            disponibilidade("american", 7500, seats=0),
            disponibilidade("smiles", 19000, seats=9),
            disponibilidade("american", 7500, seats=0, data="2027-02-10",
                            origem="SSA", destino="CNF"),
            disponibilidade("smiles", 19000, seats=9, data="2027-02-10",
                            origem="SSA", destino="CNF"),
        ]
        combo = self._rodar(linhas, min_assentos=0)
        self.assertEqual(combo.milhas_ida.source, "american")

    def test_assento_desconhecido_e_mantido(self):
        linha = disponibilidade("smiles", 19000, seats=None)
        linha["YRemainingSeats"] = None
        volta = disponibilidade("smiles", 19000, seats=None, data="2027-02-10",
                                origem="SSA", destino="CNF")
        volta["YRemainingSeats"] = None
        combo = self._rodar([linha, volta])
        self.assertIsNotNone(combo.milhas_ida)

    def test_min_assentos_maior(self):
        linhas = [
            disponibilidade("smiles", 19000, seats=2),
            disponibilidade("smiles", 19000, seats=2, data="2027-02-10",
                            origem="SSA", destino="CNF"),
        ]
        self.assertIsNone(self._rodar(linhas, min_assentos=4).milhas_ida)

    def test_assentos_reporta_a_perna_mais_apertada(self):
        c = Combo(ida="2027-02-03", volta="2027-02-10", origem="CNF", destino="SSA")
        c.milhas_ida = oferta(10000, seats=9)
        c.milhas_volta = oferta(10000, seats=2, data="2027-02-10")
        self.assertEqual(c.assentos, 2)

    def test_programas_de_pernas_diferentes(self):
        c = Combo(ida="2027-02-03", volta="2027-02-10", origem="CNF", destino="SSA")
        c.milhas_ida = oferta(10000, source="smiles")
        c.milhas_volta = oferta(10000, source="aeroplan", data="2027-02-10")
        self.assertEqual(c.programas, "smiles/aeroplan")

    def test_programa_unico_nao_repete(self):
        c = Combo(ida="2027-02-03", volta="2027-02-10", origem="CNF", destino="SSA")
        c.milhas_ida = oferta(10000, source="smiles")
        c.milhas_volta = oferta(10000, source="smiles", data="2027-02-10")
        self.assertEqual(c.programas, "smiles")


class TestTaxaFixa(unittest.TestCase):
    """Azul Pelo Mundo: pontos derivados da tarifa, sem assento-prêmio."""

    def test_pontos_a_partir_do_preco(self):
        from milhas.comparar import TaxaFixa

        self.assertEqual(TaxaFixa(40).pontos(1161), 46440)

    def test_cpm_e_o_inverso_da_razao(self):
        from milhas.comparar import TaxaFixa

        self.assertAlmostEqual(TaxaFixa(40).cpm, 25.0)
        self.assertAlmostEqual(TaxaFixa(50).cpm, 20.0)

    def test_derivar_de_cotacao_observada(self):
        from milhas.comparar import TaxaFixa

        t = TaxaFixa.de_cotacao(46400, 1161)
        self.assertAlmostEqual(t.pontos_por_real, 46400 / 1161)
        self.assertEqual(t.pontos(1161), 46400)

    def test_razao_precisa_ser_positiva(self):
        from milhas.comparar import TaxaFixa

        with self.assertRaises(ValueError):
            TaxaFixa(0)
        with self.assertRaises(ValueError):
            TaxaFixa(-5)

    def test_cotacao_com_reais_zero_levanta(self):
        from milhas.comparar import TaxaFixa

        with self.assertRaises(ValueError):
            TaxaFixa.de_cotacao(1000, 0)

    def test_combo_calcula_pontos_da_tarifa(self):
        from milhas.comparar import TaxaFixa

        c = Combo(ida="2027-01-06", volta=None, origem="PNT", destino="SCL")
        c.cash = CashFare(price=1161, currency="BRL")
        c.taxa_fixa = TaxaFixa(40)
        self.assertEqual(c.pontos_taxa_fixa, 46440)

    def test_sem_tarifa_nao_calcula_pontos(self):
        from milhas.comparar import TaxaFixa

        c = Combo(ida="2027-01-06", volta=None, origem="PNT", destino="SCL")
        c.taxa_fixa = TaxaFixa(40)
        self.assertIsNone(c.pontos_taxa_fixa)

    def test_sem_taxa_fixa_nao_calcula_pontos(self):
        c = Combo(ida="2027-01-06", volta=None, origem="PNT", destino="SCL")
        c.cash = CashFare(price=1161, currency="BRL")
        self.assertIsNone(c.pontos_taxa_fixa)

    def test_render_mostra_coluna_e_nota(self):
        from milhas.comparar import TaxaFixa

        c = Combo(ida="2027-01-06", volta=None, origem="PNT", destino="SCL")
        c.cash = CashFare(price=1161, currency="BRL", depart="09:05", arrive="12:14")
        c.taxa_fixa = TaxaFixa(40)
        saida = render([c])
        self.assertIn("Azul Pelo Mundo", saida)
        self.assertIn("46.440", saida)
        self.assertIn("assento-prêmio", saida)

    def test_render_sem_taxa_fixa_nao_mostra_coluna(self):
        c = Combo(ida="2027-01-06", volta=None, origem="PNT", destino="SCL")
        c.cash = CashFare(price=1161, currency="BRL")
        self.assertNotIn("Azul Pelo Mundo", render([c]))


class TestParseTaxaFixa(unittest.TestCase):
    def test_razao_direta(self):
        from milhas.cli import parse_taxa_fixa

        self.assertAlmostEqual(parse_taxa_fixa("40").pontos_por_real, 40.0)

    def test_cotacao_observada(self):
        from milhas.cli import parse_taxa_fixa

        self.assertAlmostEqual(parse_taxa_fixa("46400@1161").pontos_por_real, 46400 / 1161)

    def test_texto_invalido_levanta(self):
        from milhas.cli import parse_taxa_fixa

        for ruim in ("abc", "40@", "@1161", "x@y", "0"):
            with self.assertRaises(ValueError, msg=ruim):
                parse_taxa_fixa(ruim)


class TestParseCotacao(unittest.TestCase):
    def test_le_pares(self):
        from milhas.cli import parse_cotacao

        self.assertEqual(parse_cotacao("USD=5.40,CAD=3.95"), {"USD": 5.40, "CAD": 3.95})

    def test_normaliza_caixa_e_espaco(self):
        from milhas.cli import parse_cotacao

        self.assertEqual(parse_cotacao(" usd = 5.4 "), {"USD": 5.4})

    def test_valor_faltando_levanta(self):
        from milhas.cli import parse_cotacao

        with self.assertRaises(ValueError):
            parse_cotacao("USD")

    def test_valor_invalido_levanta(self):
        from milhas.cli import parse_cotacao

        with self.assertRaises(ValueError):
            parse_cotacao("USD=abc")


class TestHistorico(unittest.TestCase):
    def _snap(self, hora_br, precos, dia=3):
        # hora_br → UTC (BRT é UTC-3)
        ts = datetime(2026, 8, dia, (hora_br + 3) % 24, 0, tzinfo=timezone.utc)
        if hora_br + 3 >= 24:
            ts += timedelta(days=1)
        return Snapshot(
            ts=ts.isoformat(), origem="CNF", destino="SSA", ida="2027-02-03",
            volta="2027-02-10", cabine="Y",
            menor_preco=min(precos) if precos else None,
            precos=sorted(precos), assinatura=assinar(precos),
        )

    def test_assinatura_ignora_ordem(self):
        self.assertEqual(assinar([3, 1, 2]), assinar([1, 2, 3]))

    def test_assinatura_muda_com_preco(self):
        self.assertNotEqual(assinar([1, 2, 3]), assinar([1, 2, 4]))

    def test_detecta_mudanca(self):
        a, b = self._snap(9, [1000, 2000]), self._snap(10, [1100, 2000])
        self.assertEqual(len(detectar_mudancas([a, b])), 1)

    def test_preco_igual_nao_conta_mudanca(self):
        a, b = self._snap(9, [1000, 2000]), self._snap(10, [1000, 2000])
        self.assertEqual(detectar_mudancas([a, b]), [])

    def test_menor_preco_igual_mas_grade_diferente_conta(self):
        # O menor preço não mudou, mas o resto da grade sim.
        a, b = self._snap(9, [1000, 2000]), self._snap(10, [1000, 2500])
        self.assertEqual(len(detectar_mudancas([a, b])), 1)

    def test_buscas_diferentes_nao_se_misturam(self):
        a = self._snap(9, [1000])
        b = self._snap(10, [9999])
        b.ida = "2027-02-05"  # outra busca
        self.assertEqual(detectar_mudancas([a, b]), [])

    def test_snapshot_com_erro_e_ignorado(self):
        ruim = self._snap(9, [1000])
        ruim.erro = "timeout"
        self.assertEqual(detectar_mudancas([ruim, self._snap(10, [2000])]), [])

    def test_hora_br_converte_de_utc(self):
        self.assertEqual(self._snap(9, [1000]).hora_br, 9)
        self.assertEqual(self._snap(23, [1000]).hora_br, 23)

    def test_histograma_e_cobertura(self):
        snaps = [self._snap(9, [1000]), self._snap(10, [1100]), self._snap(11, [1100])]
        mud = detectar_mudancas(snaps)
        self.assertEqual(histograma_por_hora(mud)[10], 1)
        self.assertEqual(cobertura_por_hora(snaps)[9], 1)

    def test_melhor_horario_espera_amostra_suficiente(self):
        hora, msg = melhor_horario([self._snap(9, [1000]), self._snap(10, [1100])])
        self.assertIsNone(hora)
        self.assertIn("amostras", msg)

    def test_melhor_horario_com_historico_vazio(self):
        hora, msg = melhor_horario([])
        self.assertIsNone(hora)
        self.assertIn("vazio", msg)

    def test_melhor_horario_sugere_hora_seguinte_ao_pico(self):
        # 7 dias, amostrando de 3 em 3 horas; o preço só muda às 10h BRT.
        snaps = []
        for dia in range(1, 8):
            for h in (1, 4, 7, 10, 13, 16, 19, 22):
                precos = [1000 + (dia * 10 if h >= 10 else 0)]
                snaps.append(self._snap(h, precos, dia=dia))
        hora, msg = melhor_horario(snaps)
        self.assertEqual(hora, 11, msg)  # pico às 10h → rodar às 11h

    def test_grava_e_le_jsonl(self):
        with tempfile.TemporaryDirectory() as tmp:
            caminho = Path(tmp) / "sub" / "precos.jsonl"
            gravar(self._snap(9, [1000]), caminho)
            gravar(self._snap(10, [1100]), caminho)
            lidos = ler(caminho)
        self.assertEqual(len(lidos), 2)
        self.assertEqual(lidos[0].menor_preco, 1000)

    def test_le_arquivo_inexistente(self):
        self.assertEqual(ler(Path("/tmp/nao-existe-milhas.jsonl")), [])

    def test_linha_corrompida_nao_derruba_leitura(self):
        with tempfile.TemporaryDirectory() as tmp:
            caminho = Path(tmp) / "precos.jsonl"
            gravar(self._snap(9, [1000]), caminho)
            with caminho.open("a") as fh:
                fh.write("{lixo nao json}\n")
            gravar(self._snap(10, [1100]), caminho)
            self.assertEqual(len(ler(caminho)), 2)


if __name__ == "__main__":
    unittest.main()
