"""Testes da paginação — sem rede, com um fetch falso no lugar do HTTP."""

import unittest

from milhas.api import SeatsAeroClient


def cliente() -> SeatsAeroClient:
    return SeatsAeroClient("pro_fake")


class FakeAPI:
    """Imita o /search: pagina por ``skip`` e repete o mesmo ``cursor``.

    O cursor da API real é um timestamp Unix, igual em todas as páginas — quem
    paginar por ele fica preso na primeira página para sempre.
    """

    def __init__(self, total: int, page_size: int = 100):
        self.rows = [{"ID": f"id{i}"} for i in range(total)]
        self.page_size = page_size
        self.chamadas: list[int | None] = []

    def __call__(self, *, skip=None, cursor=None, **kwargs):
        self.chamadas.append(skip)
        start = skip or 0
        page = self.rows[start : start + self.page_size]
        return {
            "data": page,
            "count": len(page),
            "hasMore": start + len(page) < len(self.rows),
            "cursor": 1785920775,  # constante, como na resposta real
        }


class TestPaginacao(unittest.TestCase):
    def test_percorre_todas_as_paginas_sem_repetir(self):
        api = FakeAPI(total=250)
        rows = list(cliente()._paginate(api, max_pages=10, kwargs={}))
        self.assertEqual(len(rows), 250)
        self.assertEqual(len({r["ID"] for r in rows}), 250)

    def test_avanca_por_skip_e_nao_pelo_cursor(self):
        api = FakeAPI(total=250)
        list(cliente()._paginate(api, max_pages=10, kwargs={}))
        self.assertEqual(api.chamadas, [None, 100, 200])

    def test_marca_truncado_ao_bater_no_teto_de_paginas(self):
        client = cliente()
        rows = list(client._paginate(FakeAPI(total=1000), max_pages=3, kwargs={}))
        self.assertEqual(len(rows), 300)
        self.assertTrue(client.truncated)

    def test_nao_marca_truncado_quando_chega_ao_fim(self):
        client = cliente()
        list(client._paginate(FakeAPI(total=250), max_pages=10, kwargs={}))
        self.assertFalse(client.truncated)

    def test_pagina_unica(self):
        client = cliente()
        rows = list(client._paginate(FakeAPI(total=40), max_pages=10, kwargs={}))
        self.assertEqual(len(rows), 40)
        self.assertFalse(client.truncated)

    def test_resposta_vazia_encerra(self):
        rows = list(cliente()._paginate(FakeAPI(total=0), max_pages=10, kwargs={}))
        self.assertEqual(rows, [])


if __name__ == "__main__":
    unittest.main()
