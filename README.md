# MilhasAreas

Busca de passagens com milhas usando a [Partner API do seats.aero](https://seats.aero).

CLI em Python puro — **sem dependências**, só a biblioteca padrão. Precisa de Python 3.10+.

## Configuração

```bash
git clone https://github.com/rod455/MilhasAreas.git
cd MilhasAreas
cp .env.example .env
# edite o .env e cole sua chave (pro_...)
```

Ou exporte direto na sessão:

```bash
export SEATS_AERO_API_KEY=pro_sua_chave_aqui
```

A chave **nunca** vai para o repositório — `.env` está no `.gitignore`.

## Uso

Executiva de Guarulhos para Lisboa em setembro:

```bash
python3 -m milhas search --de GRU --para LIS \
  --inicio 2026-09-01 --fim 2026-09-30 --cabine business
```

```
Data        Rota      Cabine     Milhas   Taxas      Assentos  Cias   Voo      Programa
----------  --------  ---------  -------  ---------  --------  -----  -------  ---------
2026-09-14  GRU→LIS   Executiva  60.000   R$ 312,40  2         TP     direto   smiles
2026-09-22  GRU→LIS   Executiva  72.500   R$ 298,10  4         LH,LX  conexão  lifemiles

Melhor preço — Executiva: 60.000 (2026-09-14, smiles)
```

Vários aeroportos de uma vez, só voos diretos, teto de milhas:

```bash
python3 -m milhas search --de GRU,VCP --para LIS,OPO,MAD \
  --inicio 2026-09-01 --fim 2026-10-15 \
  --cabine business,first --direto --max-milhas 90000 --min-assentos 2
```

Restringir aos programas que você tem:

```bash
python3 -m milhas search --de GRU --para LIS \
  --inicio 2026-09-01 --fim 2026-09-30 --programas smiles,lifemiles,aeroplan
```

Ver os voos concretos (números, horários, conexões) de uma disponibilidade:

```bash
python3 -m milhas search --de GRU --para LIS --inicio 2026-09-01 --fim 2026-09-30 --raw \
  | python3 -c "import json,sys; print(json.load(sys.stdin)[0]['ID'])"

python3 -m milhas trips <ID>
```

Outros comandos:

```bash
python3 -m milhas cached --de GRU --para LIS      # cache: mais leve no rate limit
python3 -m milhas routes smiles                    # rotas cobertas por um programa
python3 -m milhas --help
```

### Flags do `search`

| Flag | O que faz |
|---|---|
| `--de` / `--para` | Códigos IATA, vírgula para vários (`GRU,VCP`) |
| `--inicio` / `--fim` | Janela de datas `YYYY-MM-DD` |
| `--cabine` | `economy`, `premium`, `business`, `first` — combináveis |
| `--programas` | Fontes, ex.: `smiles,lifemiles,aeroplan,flyingblue` |
| `--cias` | Filtra companhias, ex.: `LH,LX,TP` |
| `--direto` | Só voos sem conexão |
| `--max-milhas` | Descarta ofertas acima do teto |
| `--min-assentos` | Mínimo de assentos restantes |
| `--ordenar` | `miles` (padrão) ou `date` |
| `--limite` | Máximo de linhas exibidas (padrão 40) |
| `--raw` | JSON cru da API, sem formatação |

O rate limit restante é impresso no `stderr` depois de cada consulta.

## Validar na primeira execução

O formatador foi escrito contra o schema documentado da Partner API, mas ainda
não foi exercitado contra uma resposta real. Na primeira consulta, rode também
com `--raw` e confira dois pontos:

- **Taxas** — o código assume que `*TotalTaxes` vem em centavos e divide por 100.
  Se o valor exibido estiver 100× errado, ajuste `to_offers` em `milhas/format.py`.
- **Nomes dos campos** — `to_offers` usa `.get()` em tudo, então campo faltando
  vira `—` em vez de quebrar. Colunas todas vazias indicam nome diferente.

## Estrutura

```
milhas/
  api.py      cliente HTTP, autenticação, retry, rate limit, paginação
  format.py   normalização das disponibilidades e renderização em tabela
  cli.py      argparse, carregamento do .env, subcomandos
tests/
  test_format.py   testes do parsing sem tocar na rede
```

## Rodando no Claude Code na web

O ambiente remoto padrão bloqueia `seats.aero` na política de egress (403 no
CONNECT), então as consultas só funcionam localmente. Para liberar, mude a
política de rede do ambiente para permitir `seats.aero` —
[docs](https://code.claude.com/docs/en/claude-code-on-the-web). Guarde a chave
como variável de ambiente do ambiente, não no chat.
