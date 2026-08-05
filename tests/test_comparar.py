"""Testes do cruzamento dinheiro × milhas e da análise de histórico."""

import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from milhas.comparar import (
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


def oferta(miles, taxes=100.0, data="2027-02-03"):
    return Offer(
        availability_id="x", date=data, origin="CNF", destination="SSA",
        cabin="Y", miles=miles, taxes=taxes, currency="BRL", seats=2,
        airlines="G3", direct=True, source="smiles",
    )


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
