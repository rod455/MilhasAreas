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

## Dinheiro × milhas

Milha só vale a pena comparada com o preço em dinheiro. O comando `comparar`
busca os dois lados e calcula o **cpm** — quantos reais cada 1.000 milhas
economizam:

```
cpm = (preço em dinheiro − taxas do resgate) / milhas × 1000
```

O lado dinheiro vem do Google Flights e **não precisa de chave**. O lado
milhas vem do seats.aero. Sem `SEATS_AERO_API_KEY`, o comando ainda roda e
mostra só o dinheiro.

```bash
python3 -m milhas comparar --de CNF --para SSA --carnaval 2027
```

Os preços em dinheiro abaixo são de uma execução real; as colunas de milhas
são ilustrativas (dependem da sua conta no seats.aero):

```
Carnaval 2027 — sábado 06/02, terça 09/02, cinzas 10/02

Ida         Volta        N    Dinheiro  Cia     Voo         Milhas    Taxas  R$/1k mi  Veredito
2027-02-06  2027-02-12   6      R$ 994  Gol     1 parada         —        —         —  sem comparação
2027-02-03  2027-02-12   9    R$ 1.612  Gol     direto           —        —         —  sem comparação
2027-02-03  2027-02-10   7    R$ 1.853  Azul    direto           —        —         —  sem comparação
```

`--carnaval ANO` calcula as datas sozinho (Páscoa por Meeus/Butcher, menos 47
dias): ida da quarta anterior ao sábado de Carnaval, volta da quarta de Cinzas
ao sábado seguinte. Para outras viagens, use as janelas explícitas:

```bash
python3 -m milhas comparar --de CNF --para SSA \
  --ida-de 2027-02-03 --ida-ate 2027-02-06 \
  --volta-de 2027-02-10 --volta-ate 2027-02-13 \
  --cabine business --min-noites 4 --direto
```

## Quando o preço muda

Rota reprecifica em horários que ninguém publica. Em vez de chutar, o projeto
mede: `monitorar` tira um retrato e anexa ao histórico, `horarios` olha quando
o preço mudou de um retrato para o outro.

```bash
python3 -m milhas monitorar --de CNF --para SSA --carnaval 2027 --so-primeiro
python3 -m milhas horarios
```

Exemplo do formato do relatório depois de uma semana coletando (números
ilustrativos — o horário real de pico só sai do seu próprio histórico):

```
Retratos: 168   Mudanças: 22   Erros: 0
Janela:   05/08 07:40 → 12/08 07:40 BRT (7d 0h)

Hora BRT   Retratos  Mudanças    Taxa
07h               7         0     0%
10h               7         5    71%  ##############
11h               7         1    14%  ###

Pico de reprecificação às 10h BRT (71% dos retratos daquela hora vieram
diferentes). Sugestão: rodar às 11h, logo depois do preço assentar.

Cron sugerido (UTC): 0 14 * * *
```

A taxa é *mudanças ÷ retratos daquela hora*, não contagem crua — senão a hora
mais amostrada ganharia só por ter sido observada mais vezes. Enquanto não
houver amostra suficiente (6+ horas do dia com 3+ retratos), o comando diz que
falta coletar em vez de cravar um horário.

O histórico é JSONL commitado no repositório de propósito: a rotina agendada
roda em container efêmero, então o arquivo só sobrevive se estiver no git.

## Estrutura

```
milhas/
  api.py         cliente HTTP do seats.aero: auth, retry, rate limit, paginação
  dinheiro.py    Google Flights: monta o protobuf tfs e parseia o HTML
  comparar.py    cruza os dois lados, calcula cpm, datas de Carnaval
  historico.py   retratos em JSONL e detecção do horário de reprecificação
  format.py      normalização das disponibilidades e renderização em tabela
  cli.py         argparse, carregamento do .env, subcomandos
tests/
  test_format.py    parsing do seats.aero
  test_dinheiro.py  protobuf tfs e parser do Google Flights
  test_comparar.py  cpm, datas de Carnaval, análise de histórico
```

Nenhum teste toca a rede — o lado Google Flights usa um recorte de HTML real
em `tests/fixtures/`.

## Rodando no Claude Code na web

`seats.aero` e `google.com` passam na política de egress padrão. A chave do
seats.aero precisa estar como **variável de ambiente do ambiente remoto**
(`SEATS_AERO_API_KEY`), não no chat e não no repositório — cada sessão sobe
num container novo, então um `.env` local não sobrevive.

Fontes de tarifa em dinheiro que **não** funcionam neste ambiente, testadas:
Skyscanner e Azul caem em anti-bot (PerimeterX e Akamai). Kayak, Momondo,
Decolar, Kiwi, Amadeus, Duffel, LATAM e Gol são recusadas na política de rede —
essas voltam a ser opção se você liberar os domínios nas configurações do
ambiente ([docs](https://code.claude.com/docs/en/claude-code-on-the-web)).
