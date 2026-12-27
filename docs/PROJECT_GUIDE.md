# Game Promo Ranker · manutenção

[← README](../README.md)

## Fluxo de mudança

1. Identifique o componente na tabela de arquitetura do README.
2. Confirme o contrato nos arquivos de entrada e manifests; documentação não substitui o código.
3. Faça a alteração em um branch, preservando dados locais e arquivos de origem.
4. Execute as verificações relacionadas ao fluxo e revise `git diff --check`.
5. Descreva evidências e limites; publicar documentação não equivale a publicar uma aplicação.

## Contrato de dados

Snapshots e histórico vivem em `data/`. Agende `refresh_daily.py` no ambiente de execução; abrir a página não executa todo o catálogo. Uma primeira observação local não comprova a mínima histórica. Wishlist pública pode ser consultada sem chave; biblioteca possuída usa chave Steam opcional, que não deve ser salva em URLs compartilhadas.

## Execução e distribuição

Abra http://127.0.0.1:8000 em desenvolvimento. No Windows, `station.py serve --data data` usa Waitress em loopback na porta 8177. A coleta acessa serviços externos e pode demorar ou falhar parcialmente.

O início rápido descreve desenvolvimento local. Antes de expor o serviço, revise a configuração de hospedagem específica do repositório, permissões, persistência e procedimento de atualização. Segredos e dados de usuários não pertencem aos exemplos nem ao Git.

## Diagnóstico inicial

| Sintoma | Primeiro ponto a conferir |
| --- | --- |
| Promoção vencida ainda aparece | Confira generated_at, data/refresh_status.json e a janela de validade; uma falha preserva o último snapshot. |
| Histórico não mostra recorde | Uma única observação não comprova mínima histórica. Confira região BRL, edição e fonte da comparação. |
| Uma fonte falhou | refresh_daily.py registra resultados independentes; investigue a fonte sem apagar os demais snapshots. |

## Limites de interpretação

Fontes podem restringir consultas ou publicar dados incompletos. O ranking não mede qualidade absoluta. Compare apenas a mesma edição, região e moeda; assinaturas são acesso temporário, não compra. O guia técnico detalha as janelas de validade e a diferença entre preços observados e históricos.

## Registro da interface de promoções

A recuperação de setembro de 2026 preservou a composição existente e restaurou a semântica visual: roxo identifica preço na baixa histórica e amarelo identifica preço até 10% acima dela. O primeiro preenchimento útil dos resultados usa Anime.js 4.5.0; a animação é cancelável, não se repete em atualizações de fundo e vira feedback imediato quando `prefers-reduced-motion` está ativo. A produção foi conferida em 1440 px e 390 px, sem rolagem horizontal, com filtros, cards e tabela preservados.

### Uso da edição clássica

O celular reserva a primeira tela para comparar ofertas. As sete abas ficam em uma faixa horizontal. A busca fica ao lado de **Filtros**, que abre os critérios avançados na parte inferior. Na tela larga, a coluna de filtros permite ajustar a seleção enquanto a grade continua visível. A mesma oferta usa capa ao lado do título no celular e acima dele no desktop. O preço promocional recebe o maior peso e o anterior fica riscado.

A busca, os filtros e a ordenação percorrem o catálogo completo antes de exibir o próximo lote de 60 jogos. A troca de visualização preserva a ordem. Confira com um nome fora do primeiro lote e combine favoritos, tags e orçamento. Na Epic, confira a contagem depois de filtrar por preço relativo à Steam, inclusive para um resultado e para a seleção vazia.

A interface usa a cópia local do Anime.js para a entrada dos resultados e a abertura de painéis. A busca atualiza a seleção sem exigir confirmação. Teste trocas rápidas, retorno do foco e a opção de movimento reduzido. A página deve caber na largura disponível a 390 px, com rolagem lateral restrita a controles e tabelas largos.

## Base desta documentação

A apresentação foi confrontada com os seguintes arquivos e diretórios do checkout. Essa revisão foi estática; não executou o produto, coletores, instalações ou deploys.

- [app.py](../app.py) — Rotas Flask e leitura dos snapshots.
- [refresh_daily.py](../refresh_daily.py) — Orquestra coletores e registra a situação de cada fonte.
- [steam_sale_ranker.py](../steam_sale_ranker.py) — Coleta e pontuação das promoções Steam.
- [price_history_store.py](../price_history_store.py) — Persistência do histórico de preços.
- [static/index.html](../static/index.html) — Interface realmente servida; complementada pelos demais arquivos em `static/`.
- [deploy/ship.ps1](../deploy/ship.ps1) — Entrega orquestrada; não necessária para leitura local.
- [CONTINUITY.md](CONTINUITY.md) — Clone reproduzível, separação código/dados e transporte privado do volume.
