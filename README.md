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

Saída real de uma consulta em 2026-08-04:

```
Data        Rota     Cabine     Milhas   Taxas      Assentos  Cias  Voo      Programa
----------  -------  ---------  -------  ---------  --------  ----  -------  ----------
2026-09-15  GRU→LIS  Executiva  69.000   USD 27,70  9         UX    conexão  flyingblue
2026-09-16  GRU→LIS  Executiva  142.400  CAD 23,50  2         AC    conexão  aeroplan
2026-09-05  GRU→LIS  Executiva  180.000  USD 0,00   1         QR    conexão  qatar

Melhor preço — Executiva: 69.000 (2026-09-15, flyingblue)

32 datas retornadas, 12 ofertas após filtros.
```

As taxas saem na moeda que o programa cobra (`TaxesCurrency`), não convertidas.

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

Milhas x pagante — quanto vale o milheiro num resgate (não usa rede nem chave):

```bash
python3 -m milhas cpm --milhas 70000 --taxas 87.87 --dinheiro 1850
```

```
Economia real ......... R$ 1.762,13  (tarifa menos as taxas do resgate)
Valor do milheiro ..... R$ 25,17 por 1.000 milhas
Sua régua ............. R$ 20,00 por 1.000 milhas

Usar milhas VALE A PENA: cada milheiro rende R$ 25,17, acima dos R$ 20,00
que você paga por ele. Vantagem de R$ 362,13.
```

Ajuste a régua com `--custo-milheiro` para o que você realmente paga ao comprar
milhas. A tarifa em dinheiro você levanta na mão (Google Flights, site da cia);
o seats.aero não traz preço pagante.

```bash
python3 -m milhas routes smiles                    # rotas cobertas por um programa
python3 -m milhas get <ID>                         # uma disponibilidade pelo ID
python3 -m milhas --help
```

Varrer um programa inteiro sem fixar par origem/destino (`/availability`), útil
para garimpar promoção:

```bash
python3 -m milhas bulk smiles --cabine business \
  --inicio 2026-09-01 --fim 2026-09-30 \
  --regiao-origem "South America" --regiao-destino Europe --max-paginas 2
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

## O que foi verificado contra a API real

Consultas feitas em 2026-08-04 com uma chave `pro_`, contra `/search`,
`/availability`, `/routes` e `/trips`:

- **Taxas em centavos** — confirmado. `YTotalTaxes: 3250` com `TaxesCurrency:
  "USD"` é US$ 32,50.
- **Sem `TaxesCurrencySymbol`** — a resposta traz só `TaxesCurrency` (`USD`,
  `CAD`, `BRL`). A tabela imprime o código antes do valor: `USD 27,70`.
- **Campos `*Raw`** — existem em paralelo aos consolidados e são mais
  permissivos (`JAvailableRaw: true` com `JAvailable: false`). O código usa os
  consolidados de propósito; os `Raw` incluem disponibilidade que o programa não
  confirma na busca normal.
- **`*DirectMileageCost` vem 0** quando não há voo direto — por isso o custo
  direto só substitui o padrão se for diferente de zero.
- **Não existe endpoint `/cached`** — retorna 404 em HTML. O equivalente em
  lote é `/availability?source=...`, exposto no subcomando `bulk`.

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

Depende da política de egress do ambiente. Num ambiente com saída liberada as
consultas funcionam normalmente — foi assim que a validação acima foi feita. Se
a política bloquear, o erro aparece como 403/407 no CONNECT, antes do TLS subir,
e o cliente reporta isso como bloqueio de rede, não como chave inválida. Para
liberar, ajuste a política de rede do ambiente —
[docs](https://code.claude.com/docs/en/claude-code-on-the-web). Guarde a chave
como variável de ambiente do ambiente, não no chat.
