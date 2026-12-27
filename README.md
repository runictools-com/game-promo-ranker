<div align="center">

<img src="docs/assets/banner.png" width="540" alt="Game Promo Ranker, capitão de barba de tentáculos com controle e etiqueta de desconto">

# Game Promo Ranker

### Promoções com contexto. Escolhas com evidência.

Descubra jogos em promoção, acompanhe preços e consulte lançamentos, financiamento coletivo e eventos em um radar alimentado por coletores independentes.

[![CI](https://github.com/runictools-com/game-promo-ranker/actions/workflows/ci.yml/badge.svg)](https://github.com/runictools-com/game-promo-ranker/actions/workflows/ci.yml)
[![Python 3.12](https://img.shields.io/badge/Python-3.12-3776AB?style=flat-square&logo=python&logoColor=white)](.python-version)
[![Flask](https://img.shields.io/badge/Flask-3.1-9775d7?style=flat-square&logo=flask&logoColor=white)](requirements.txt)

[Começar](#comece-aqui) · [Recursos](#o-que-você-encontra) · [Arquitetura](#como-o-projeto-se-organiza) · [Documentação](#documentação)

</div>

> A edição clássica preserva os cards, a tabela e os filtros do projeto original. As ilustrações do capitão e do banner foram geradas com IA.

## Do objetivo ao resultado

| Descubra | Compare | Decida |
| --- | --- | --- |
| Promoções, lançamentos e novas campanhas. | Preço em BRL, avaliações e histórico com origem. | Seu orçamento e seus filtros, sem confundir popularidade com qualidade. |

```mermaid
flowchart LR
  A["Fontes públicas"] --> B["Coleta e snapshots"]
  B --> C["Ranking e histórico"]
  C --> D["Filtros e favoritos"]
```

## O que você encontra

- Ranking Steam que combina Wilson95, volume de avaliações, desconto e histórico regional.
- Preço observado em BRL separado de mínima histórica importada; cobertura e validade visíveis.
- Filtros, favoritos no navegador, catálogo Game Pass, ofertas Epic, jogos grátis e agenda.

## Comece aqui

Requisitos: Git, Python 3.12 e Node.js 24. No Windows/PowerShell:

```powershell
git clone https://github.com/runictools-com/game-promo-ranker.git
cd game-promo-ranker
./scripts/bootstrap.ps1
./scripts/check.ps1
./.venv/Scripts/python.exe app.py
```

Linux/macOS:

```sh
git clone https://github.com/runictools-com/game-promo-ranker.git
cd game-promo-ranker
./scripts/bootstrap.sh
./scripts/check.sh
.venv/bin/python app.py
```

Abra http://127.0.0.1:8000. Um clone novo começa sem dados. Em outro terminal, rode `.venv/Scripts/python.exe refresh_daily.py --quick-start --data-dir data` no Windows ou `.venv/bin/python refresh_daily.py --quick-start --data-dir data` no Linux/macOS. Com o ambiente virtual ativo, também é possível usar `python steam_sale_ranker.py --preview-pages 10 --json data/games_preview.json` para uma primeira consulta curta.

A prévia recebe o aviso de cobertura parcial. O catálogo completo tem prioridade enquanto estiver atualizado. O botão de atualização relê os dados do servidor. A coleta completa pode levar horas durante grandes promoções.

Para uso local contínuo no Windows, rode `.venv/Scripts/python.exe station.py serve --data data` e abra http://127.0.0.1:8177. Agende `.venv/Scripts/python.exe station.py refresh --data data` diariamente na mesma pasta. O servidor usa Waitress e aceita conexões locais. Não exponha o painel diretamente à internet.

## Como o projeto se organiza

| Caminho | Responsabilidade |
| --- | --- |
| [app.py](app.py) | Rotas Flask e leitura dos snapshots. |
| [refresh_daily.py](refresh_daily.py) | Orquestra coletores e registra a situação de cada fonte. |
| [steam_sale_ranker.py](steam_sale_ranker.py) | Coleta e pontuação das promoções Steam. |
| [price_history_store.py](price_history_store.py) | Persistência do histórico de preços. |
| [static/index.html](static/index.html) | Interface realmente servida, complementada pelos scripts e estilos em `static/`. |
| [deploy/ship.ps1](deploy/ship.ps1) | Entrega orquestrada; não necessária para leitura local. |
| [docker-compose.prod.yml](docker-compose.prod.yml) | Topologia sanitizada da aplicação, rede e volume externos. |

## Configuração e dados

Snapshots e histórico ficam no diretório de dados escolhido. Preserve uma cópia privada, conforme o [guia de continuidade](docs/CONTINUITY.md). Uma primeira observação local não comprova a mínima histórica. A lista de desejos pública funciona sem chave. A biblioteca requer uma chave Steam opcional, enviada ao servidor local no corpo da consulta.

O filtro **Até 10% da mínima conhecida** usa a referência disponível para cada jogo, com origem indicada no resultado. Os favoritos ficam no navegador. No primeiro acesso sem favoritos clássicos gravados, os identificadores Steam da lista e das metas da versão anterior no mesmo endereço são importados como favoritos. O perfil anterior permanece intacto.

## Verificação

```sh
./scripts/check.ps1 # Windows
./scripts/check.sh  # Linux/macOS
# Gate completo de pré-publicação, sem publicar:
./deploy/ship.ps1 -NoDeploy
```

Os comandos acima são os pontos de verificação do projeto, não uma declaração de execução nesta revisão documental. Consulte os requisitos de cada ferramenta antes de rodá-los.

## Limitações e cuidados

Fontes podem restringir consultas ou publicar dados incompletos. O ranking não mede qualidade absoluta. Compare apenas a mesma edição, região e moeda; assinaturas são acesso temporário, não compra. O guia técnico detalha as janelas de validade e a diferença entre preços observados e históricos.

## Documentação

- [Guia de manutenção e operação](docs/PROJECT_GUIDE.md)
- [Guia técnico detalhado](GUIDE.md)
- [Continuidade em outro computador e transporte de dados](docs/CONTINUITY.md)
- [Instruções obrigatórias para pessoas e IAs](AGENTS.md)
- [Como contribuir](CONTRIBUTING.md)

O banner é uma ilustração original de identidade criada com IA. Objetos, telas e valores ilustrados não são capturas da aplicação, resultados medidos nem marcas oficiais de terceiros.
