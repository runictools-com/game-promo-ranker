<div align="center">

<img src="assets/gamepromoranker.png" width="550" alt="GamePromoRanker, um capitão de barba de tentáculos com controle e etiqueta de desconto">

# GamePromoRanker 2.0

**Quais jogos da sua lista valem o preço de hoje?**

Radar de ofertas em reais, com histórico por loja, metas de preço e uma cesta que cabe no orçamento.

[Começar](#começar) · [Como decidir](#como-decidir) · [Fontes](#fontes) · [Operação e migração](OPERACAO.md) · [API](#api)

</div>

## Como decidir

1. **Explore o Radar.** Compare a oferta com preços anteriores, confira a data da coleta e abra os motivos da recomendação. A nota vai de 0 a 100.
2. **Salve o que interessa.** Crie um preço-alvo por oferta, marque os jogos da sua biblioteca e indique se assina Game Pass. O radar sinaliza metas atingidas e resgates acompanhados enquanto está aberto.
3. **Monte a cesta.** Informe o teto em reais. O otimizador procura a combinação de maior pontuação entre as compras recomendadas da sua lista. Pode sobrar dinheiro. A compra é sempre feita na loja.
4. **Confira a agenda.** Use os prazos disponíveis para acompanhar resgates, campanhas e lançamentos. Confirme horário, edição, DRM e valor final na loja.

Exemplo fictício com R$ 25 disponíveis e dois jogos salvos. Um custa R$ 22,49 e o outro custa R$ 9,24. A soma ultrapassa o teto. A cesta prioriza a maior nota elegível e mostra o saldo. Você pode reduzir uma meta para esperar uma oferta melhor.

## Começar

Use Python 3.12 ou mais recente com suporte a SQLite. A instalação das dependências e as consultas às lojas precisam de internet. Para começar no Windows, abra o PowerShell na pasta do projeto.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\START.ps1 -Demo
```

No Linux ou macOS, execute na raiz do projeto.

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python app.py serve --demo
```

Abra [o radar local](http://127.0.0.1:8177/). **A demonstração usa preços fictícios** de [sample.py](sample.py). Encerre com Ctrl+C. Para dados reais, execute `.\START.ps1` no Windows ou `.venv/bin/python app.py serve --every 6` no Linux. O primeiro ciclo começa junto com o serviço. As fontes aparecem conforme as coletas terminam.

O endereço padrão só atende no próprio computador. O [guia de operação](OPERACAO.md) explica como disponibilizar o serviço em um único PC da rede doméstica, importar a v1 e restaurar o banco.

## Fontes

| Origem | O que o radar consulta | Limite importante |
| --- | --- | --- |
| Steam Brasil | Promoções, avaliações, lançamentos e AppIDs acompanhados | O percentual de avaliações é arredondado pela loja. |
| Epic Games Store | Ofertas pagas e janelas de resgate atuais e futuras | Gratuidade exige preço e período confirmados. |
| GOG | Jogos em promoção com preço regional em reais | A loja pode não fornecer BRL para todos os títulos. |
| PC Game Pass | Catálogo brasileiro de assinatura | Acesso temporário. A disponibilidade depende do plano. |
| Catarse | Campanhas de jogos de tabuleiro com meta alcançada e pelo menos 100 apoiadores | Verifique frete, riscos e previsão de entrega. |

A cobertura depende dos resultados públicos, da paginação e da disponibilidade das fontes. Não há garantia de consultar todas as lojas, todos os jogos ou o menor preço futuro. Dados com mais de 36 horas perdem a indicação de compra. A economia exibida usa o preço de tabela divulgado pela loja, que pode superar o preço habitual.

### Como funciona a nota

O [motor de decisão](decision.py) usa até 35 pontos para aprovação conservadora de Wilson a 95% e volume, 38 para desconto, 17 para histórico e 10 para a meta pessoal. Quando a Epic anuncia resgate gratuito de uma edição correspondente nos próximos 14 dias, o radar recomenda esperar. Penaliza quedas repetidas e aplica regras de cautela para avaliações fracas, alternativas mais baratas, preços acima da meta ou distantes do piso. A confiança resume a quantidade de evidência disponível.

Cada loja mantém sua série em BRL. A referência recente usa a menor leitura paga de cada dia UTC em até 365 dias. São necessárias duas datas para comparar o piso observado. A mediana considera dias anteriores nos últimos 90 dias. O menor valor de toda a série e a mínima externa importada da Steam Brasil ficam separados. Ausência de preço nunca significa R$ 0.

A comparação cruza nome, plataforma e edição normalizados, sem aproximação textual. Um mesmo nome em duas lojas ainda pode ocultar diferenças de conteúdo ou licença. A cesta escolhe no máximo uma oferta por grupo. Em listas grandes pode usar aproximação, indicada por `basket.exact = false`.

## API

Abra o [Swagger interativo local](http://127.0.0.1:8177/docs) ou consulte o [OpenAPI](http://127.0.0.1:8177/openapi.json). A documentação é servida com o aplicativo.

| Operação | Uso |
| --- | --- |
| `GET /healthz` | Estado geral, última tentativa, sucesso e validade por fonte. |
| `GET /api/radar` | Ranking sem preferências. |
| `POST /api/radar` | Personalizar ofertas, alertas e cesta sem gravar o perfil. |
| `GET /api/history/steam:1145360` | Série por produto e loja. Retorna 404 quando não há histórico. |

Exemplo de corpo do POST, com R$ 60 de orçamento e uma meta de R$ 22,50. A API recebe e devolve valores em centavos.

```json
{"saved":["steam:1145360","steam:504230"],"targets":{"steam:1145360":2250},"owned":[],"hidden":[],"budget":6000,"gamepass":false}
```

A resposta inclui `items`, `feeds`, `alerts`, `missing`, `aliases` e `basket`. Um perfil inválido produz HTTP 422. Ferramentas de IA podem consultar o radar sem credencial na rede privada. Não há operações de compra, administração remota ou gravação de perfil pela API.

## Verificação

Com o ambiente virtual ativo, rode `python -m unittest discover`. Os testes usam bancos temporários e respostas controladas. Para testar a lógica da interface, use Node.js 24 com `node --test test_web.mjs` e verifique a sintaxe com `node --check web/app.js`. Veja a [matriz de verificação](OPERACAO.md#verificação-antes-da-troca) antes de migrar.

O banner e a marca do capitão são ilustrações originais geradas com IA. As capas são solicitadas às fontes externas. Anime.js, DM Sans, Manrope e Swagger UI acompanham suas [licenças](assets/).
