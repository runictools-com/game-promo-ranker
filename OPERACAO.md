# Operação doméstica e migração

[Voltar ao README](README.md)

## Uma única instalação

No computador que hospedará o serviço, extraia o pacote em um diretório dedicado e siga a instalação do README. Use o IP privado daquela máquina quando precisar abrir o painel em outros dispositivos da rede doméstica. O exemplo abaixo usa um **endereço ilustrativo**. Substitua-o pelo endereço local confirmado no host.

```powershell
.\START.ps1 -BindAddress 192.168.1.20 -Hours 6 -Pages 5
```

Com o ambiente virtual ativo, o comando equivalente é `python app.py serve --host 192.168.1.20 --every 6 --pages 5`. Acesse a porta 8177 no IP escolhido. Para uso no próprio computador omita o endereço. O programa só aceita loopback e IPv4 privado RFC 1918. Ele não cria túneis, entradas DNS, exceções no firewall nem regras de roteamento.

O painel atende por HTTP sem login. Use apenas uma rede doméstica confiável, sem encaminhamento de porta, proxy público ou acesso de convidados. O endereço privado por si só não impede que outra máquina publique o serviço. Não transmita segredos. O aplicativo não altera a inicialização do sistema. Para execução contínua, cadastre o comando acima no gerenciador de serviços do host com a conta que terá acesso à pasta de dados. Não execute uma segunda instância coletora.

## Coleta e validade

Com o ambiente virtual ativo, `python app.py refresh` faz uma coleta avulsa. O padrão consulta cinco páginas por lista paginada. As duas listas de lançamentos Steam ficam limitadas a cinco páginas cada para preservar a capacidade de consulta das promoções. Com `--pages 0`, a busca de promoções Steam tenta percorrer todo o resultado anunciado, até 1.200 páginas de 100 itens, e falha se atingir o teto sem concluir. Outras listas paginadas mantêm cinco páginas nesse modo. A coleta automática aguarda o fim do ciclo antes de contar o intervalo de 1 a 24 horas. O parâmetro `--every` é opcional no Python e vale 6 horas no inicializador PowerShell.

- Selecione fontes com `python app.py refresh --only steam gog epic epic_free steam_releases gamepass catarse`. Para `steam_tracked`, passe também `--profile` com AppIDs Steam salvos.
- Consulte `/healthz`. O campo `status` distingue `empty`, `degraded` e `ok`. Em cada fonte, `success` registra a coleta válida, `attempt` a tentativa e `size` o total publicado. A existência de HTTP 200 não assegura dados frescos.
- O [coletor](sources.py) rejeita preços não confirmados em reais. Cada fonte publica em uma transação independente no [SQLite](storage.py). Se falhar, a operação avulsa termina com erro e preserva a versão anterior daquela fonte. Um calendário de brindes válido pode estar vazio.
- A Steam aplica intervalos entre requisições. Listas muito grandes podem levar horas. Evite vários processos coletando em paralelo. Mudanças de formato ou restrições das lojas podem exigir atualização dos conectores.

## Histórico e perfil da v1

O SQLite reúne snapshots, série temporal e pisos por SKU para atualizar uma fonte sem perder o histórico de outras. O formato de leitura mudou. Clientes antigos de `/api/games` e das rotas por loja devem passar a usar `/api/radar` com filtros no cliente e `/api/history/{sku}` para a série. Os dados privados não fazem parte do pacote.

1. No ambiente antigo, preserve o volume `steam_data` e a revisão em uso. Com os escritores pausados, faça uma cópia privada íntegra do volume e confira a restauração em diretório separado. Preserve o JSON original da v1.
2. Na v2, pare a coleta. Se já existir `data/ranker.sqlite3`, copie o diretório de dados com o serviço parado para um local privado. Teste a importação em um diretório novo com `python app.py --data data/ensaio import-v1 caminho/steam_price_history.json`.
3. Confira contagens, moeda, datas e amostras dos dois pisos. A importação exige esquema 1 e BR/BRL. O histórico externo exige loja 61. Só entram na série pontos com preço e instante conhecidos. Para importar também os pontos diários, acrescente `--series caminho/price_series_br_app_v2.json`. Na API esses pontos têm `precision` igual a `day` e data UTC sem horário. O comando não inventa dias intermediários nem transforma cotações antigas em ofertas vigentes.
4. Rode `python app.py import-v1 caminho/steam_price_history.json --series caminho/price_series_br_app_v2.json` e inicie a coleta real. Para reverter, pare a v2, guarde o banco novo à parte e restaure a cópia privada anterior. O banco da demonstração é separado em `data/demo.sqlite3`.

As preferências pertencem à origem do navegador. Mudanças de domínio, IP ou porta exigem exportação e importação. Leve os favoritos antigos em um arquivo JSON com a lista de AppIDs da chave `ssr_favs`. Temas e filtros antigos não são importados. Use a opção de importação no painel ou monte um arquivo com uma ou mais destas fontes.

```powershell
python steam_lists.py --favorites favoritos-v1.json --output listas.json
python steam_lists.py --wishlist "https://steamcommunity.com/id/NOME_PUBLICO/" --output desejos.json
python steam_lists.py --steamapps "D:\SteamLibrary\steamapps" --output instalados.json
```

O [importador](steam_lists.py) permite combinar os parâmetros em uma execução. Ele não sobrescreve o destino. Os manifestos representam instalações, inclusive compartilhadas, e não a biblioteca completa da conta. Uma wishlist privada pode falhar. Não há necessidade de fornecer uma chave Steam. Exporte o perfil antes de importar outro.

O navegador mantém as preferências localmente e envia as seleções ao servidor para cada cálculo. Para reconsultar na Steam os jogos salvos mesmo quando saírem da lista de promoções, forneça uma exportação privada ao iniciar com `--profile listas.json` ou `-ProfileFile listas.json`. Atualize esse arquivo e reinicie quando a seleção mudar. Os AppIDs reconsultados passam a fazer parte do catálogo visível na rede. O arquivo não sincroniza automaticamente com o navegador.

Uma automação local pode ler `python app.py report --profile listas.json` e consultar o campo `alerts`. O aplicativo não envia mensagens nem compra jogos em segundo plano. Os alertas do painel dependem da página aberta.

## Verificação antes da troca

- Execute os testes e confirme a versão em `/healthz`. Valide o endereço privado de outro dispositivo e confira que o serviço não está publicado na internet.
- Confira preços reais, edição e moeda em uma amostra por loja. Simule uma falha de coleta e confira que a data de sucesso e o histórico foram preservados.
- No desktop e a 390 px, percorra filtros, detalhes, gráfico e tabela, salvar, meta, posse, assinatura, agenda, orçamento e exportação. Recarregue, teste foco e movimento reduzido. Confirme que os valores de exemplo não aparecem na base real.
- Após validar a migração, retire a entrada do índice público, a rota e o agendamento da instância antiga no ambiente responsável. Preserve o volume de dados e os demais serviços. Verifique de fora da rede que o domínio antigo não abre o painel.
- Antes de trocar o histórico Git, guarde um espelho completo e valide o backup. Confira branches, tags, alterações simultâneas e automações de implantação. Uma troca da raiz da branch não apaga cópias de terceiros, caches ou referências mantidas pelo provedor. Preserve o nome e as configurações do repositório existente.
