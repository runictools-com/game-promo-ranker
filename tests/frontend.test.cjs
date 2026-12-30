const test=require('node:test');
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
const source=fs.readFileSync(path.join(__dirname,'../static/app.js'),'utf8');
function setup(initial={}){
 const store=new Map(Object.entries(initial)),nodes=new Map();
 function node(id){if(!nodes.has(id))nodes.set(id,{id,value:'',textContent:'',innerHTML:'',disabled:false,dataset:{},classList:{add(){},remove(){},toggle(){}},setAttribute(){},addEventListener(){},querySelectorAll(){return[];},contains(){return false;}});return nodes.get(id);}
 const context=vm.createContext({console,Date,Intl,URL,CSS:{escape:String},Set,Map,localStorage:{getItem:k=>store.has(k)?store.get(k):null,setItem:(k,v)=>store.set(k,v)},document:{getElementById:node,addEventListener(){},querySelectorAll(){return[];},querySelector(){return null;},activeElement:null},window:{},requestAnimationFrame(){},queueMicrotask(){}});
 vm.runInContext(source,context);
 return {context,store,node,run:code=>vm.runInContext(code,context)};
}
const baseFilter="({q:'',genre:'',includeTags:[],excludeTags:[],category:'',budget:0,gems:false,nearLow:false,minDisc:0,minPct:0,tagFav:false,tagNew:false,tagHist:false,tagWish:false})";
test('busca ignora acentos e aplica orçamento BRL',()=>{const s=setup();assert.equal(s.run(`passesFilter({name:'Ação',sale_price:'R$ 1.299,90'},{...${baseFilter},q:'acao',budget:1300})`),true);assert.equal(s.run(`passesFilter({name:'Ação',sale_price:'R$ 1.299,90'},{...${baseFilter},budget:100})`),false);});
test('filtros mínimos rejeitam avaliação e desconto ausentes',()=>{const s=setup();assert.equal(s.run(`passesFilter({name:'x'},{...${baseFilter},minDisc:50})`),false);assert.equal(s.run(`passesFilter({name:'x'},{...${baseFilter},minPct:80})`),false);});
test('proximidade exige evidência, frescor e limite de 10%',()=>{const s=setup();s.run(`PAYLOAD={generated_at:new Date().toISOString()};`);for(const [sale,days,expected] of [['R$ 10,99',2,true],['R$ 11,01',2,false],['R$ 10,00',1,false]])assert.equal(s.run(`passesFilter({sale_price:'${sale}',price_low:{price_cents:1000,historical:false,observation_days:${days}},low_src:'obs'},{...${baseFilter},nearLow:true})`),expected);s.run(`PAYLOAD.generated_at='2020-01-01T00:00:00Z';`);assert.equal(s.run(`passesFilter({sale_price:'R$ 10,00',price_low:{price_cents:1000,historical:true}},{...${baseFilter},nearLow:true})`),false);});
test('ordenação por preço mantém números regionais corretos',()=>{const s=setup();assert.equal(s.run(`(()=>{const rows=[{g:{sale_price:'R$ 100,00'}},{g:{sale_price:'R$ 9,99'}}];sortGames(rows,'price');return rows[0].g.sale_price;})()`),'R$ 9,99');});
test('migração v2 inclui só favoritos/metas Steam e preserva origem',()=>{const v2=JSON.stringify({saved:['steam:1','gog:2'],targets:{'steam:3':1000}}),s=setup({'gpr.profile.v2':v2});s.run('loadFavs();');assert.deepEqual(JSON.parse(s.store.get('ssr_favs')),['1','3']);assert.equal(s.store.get('gpr.profile.v2'),v2);});
test('favoritos v1 existentes, inclusive vazios, não são sobrescritos',()=>{for(const current of ['[]','["99"]']){const s=setup({'ssr_favs':current,'gpr.profile.v2':'{"saved":["steam:1"]}'});s.run('loadFavs();');assert.equal(s.store.get('ssr_favs'),current);}});
test('erro de consulta preserva snapshot e atualização posterior limpa falha',async()=>{const s=setup();let status=503;s.context.fetch=async()=>({ok:status===200,status,json:async()=>({blocks:[],generated_at:new Date().toISOString()})});s.run('renderSubtitle=()=>{};renderStats=()=>{};populateGenres=()=>{};renderGames=()=>{};PAYLOAD={blocks:[],marker:"preservado"};');await s.run('loadGames()');assert.equal(s.run('PAYLOAD.marker'),'preservado');assert.match(s.node('error-box').innerHTML,/Tentar novamente/);status=200;await s.run('loadGames()');assert.equal(s.run('gamesLoading'),false);assert.equal(s.node('deals-refresh').disabled,false);assert.equal(s.node('games-root').innerHTML,'');});
test('resposta inválida não substitui catálogo anterior',async()=>{const s=setup();s.context.fetch=async()=>({ok:true,json:async()=>({blocks:[{}]})});s.run('PAYLOAD={blocks:[],marker:"preservado"};');await s.run('loadGames()');assert.equal(s.run('PAYLOAD.marker'),'preservado');});
test('cobertura distingue parcial e completa sem ocultar resultados',()=>{const s=setup();s.run('PAYLOAD={generated_at:new Date().toISOString(),total_collected:12,coverage:{complete_catalog:false,pages_scanned:1}};renderSubtitle();');assert.match(s.node('subtitle').textContent,/Cobertura parcial · 1 páginas consultadas/);s.run('PAYLOAD.coverage.complete_catalog=true;renderSubtitle();');assert.match(s.node('subtitle').textContent,/coleta completa da consulta Steam/);assert.doesNotMatch(s.node('subtitle').textContent,/amostra|COBERTURA PARCIAL/);});
test('chave Steam usa POST no corpo, consulta sem chave mantém GET',async()=>{const s=setup();const requests=[];s.context.fetch=async(url,options)=>{requests.push({url,options});return{json:async()=>({ok:true,wishlist:[],owned:[]})};};s.run('renderGames=()=>{};syncTagUI=()=>{};');s.node('profile-input').value='https://steamcommunity.com/id/exemplo';s.node('apikey-input').value='test-key';await s.run('compareProfile()');assert.equal(requests[0].url,'/api/steam-user');assert.equal(requests[0].options.method,'POST');assert.equal(JSON.parse(requests[0].options.body).key,'test-key');s.node('apikey-input').value='';await s.run('compareProfile()');assert.match(requests[1].url,/^\/api\/steam-user\?profile=/);assert.equal(requests[1].options.method,undefined);assert.equal(requests[1].url.includes('key='),false);});
test('remoção no filtro de favoritos envia foco ao próximo item',()=>{const s=setup();let rendered=false,focused='';const old={dataset:{fav:'1'}},next={dataset:{fav:'2'},focus(){focused='2';}};const root=s.node('games-root');root.dataset.motionReady='true';Object.defineProperty(root,'innerHTML',{set(){rendered=true;},get(){return'';}});root.contains=()=>true;root.querySelector=()=>null;root.querySelectorAll=()=>rendered?[next]:[old,next];root.focus=()=>focused='root';s.context.document.activeElement=old;s.run(`PAYLOAD={blocks:[{games:[{appid:2,name:'Outro',sale_price:'R$ 10,00',score:8}]}]};filterState=()=>${baseFilter};flatContainer=()=>'<div>resultado</div>';wireDynamic=()=>{};renderGames();`);assert.equal(focused,'2');});
test('renderização de resultados não move o foco da busca',()=>{const s=setup();const search=s.node('f-search'),root=s.node('games-root');root.dataset.motionReady='true';root.contains=()=>false;root.focus=()=>assert.fail('Foco da busca foi roubado');s.context.document.activeElement=search;s.run(`PAYLOAD={blocks:[]};filterState=()=>${baseFilter};wireDynamic=()=>{};renderGames();`);assert.equal(s.context.document.activeElement,search);});
test('Anime.js cancela reversões e respeita reduced motion e BFCache',()=>{const listeners={},preferenceListeners={};let calls=0,reverts=0;const media={matches:false,addEventListener:(k,f)=>preferenceListeners[k]=f,removeEventListener(){}};const window={matchMedia:()=>media,anime:{animate(){calls++;return {then(){},revert(){reverts++;},cancel(){}};},set(){},stagger(){return 0;}},addEventListener:(k,f)=>listeners[k]=f};vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../static/motion.js'),'utf8'),{window});const target={};window.GamePromoMotion.pulse(target);window.GamePromoMotion.pulse(target);assert.equal(calls,2);assert.equal(reverts,1);media.matches=true;preferenceListeners.change();assert.equal(reverts,2);window.GamePromoMotion.updateResults(target);assert.equal(calls,2);listeners.pagehide({persisted:true});assert.ok(window.GamePromoMotion);listeners.pagehide({persisted:false});assert.equal(window.GamePromoMotion,undefined);});

test('Steam renderiza 60 e depois 120 entre 10 mil, em ordem global nos dois modos',()=>{
 for(const view of ['cards','table']){
  const s=setup();s.context.fixture=Array.from({length:10000},(_,i)=>({appid:i+1,name:'Jogo '+(i+1),score:i+1,sale_price:'R$ 10,00'}));
  s.node('games-root').dataset.motionReady='true';
  s.run(`PAYLOAD={blocks:[{games:fixture}]};VIEW='${view}';wireDynamic=()=>{};filterState=()=>${baseFilter};itemCard=itemRow=(game,rank)=>'<i data-game="'+game.appid+'" data-rank="'+rank+'"></i>';renderGames();`);
  let html=s.node('games-root').innerHTML;assert.equal((html.match(/data-game=/g)||[]).length,60);assert.match(html,/data-game="10000" data-rank="1"/);assert.match(html,/60 de 10000/);
  s.run('steamVisible+=STEAM_BATCH_SIZE;renderGames();');html=s.node('games-root').innerHTML;assert.equal((html.match(/data-game=/g)||[]).length,120);assert.match(html,/data-game="9881" data-rank="120"/);
 }
});
test('busca encontra jogo fora do primeiro lote do catálogo completo',()=>{const s=setup();s.context.fixture=Array.from({length:10000},(_,i)=>({appid:i+1,name:i===0?'Achado fora do lote':'Outro '+i,score:i,sale_price:'R$ 10,00'}));s.node('games-root').dataset.motionReady='true';s.run(`PAYLOAD={blocks:[{games:fixture}]};wireDynamic=()=>{};filterState=()=>({...${baseFilter},q:'achado'});itemCard=(game)=>'<i data-game="'+game.appid+'"></i>';renderGames();`);assert.match(s.node('games-root').innerHTML,/data-game="1"/);assert.equal((s.node('games-root').innerHTML.match(/data-game=/g)||[]).length,1);});
test('grátis expira no instante correto e preserva próximos e históricos',()=>{const s=setup();s.context.fixture={current:[{title:'Vencido',url:'https://example.org/1',free_until:'2026-12-27T12:00:00Z'},{title:'Ativo',url:'https://example.org/2',free_until:'2026-12-27T18:00:00Z'}],upcoming:[{title:'Começou',url:'https://example.org/3',free_from:'2026-12-27T10:00:00Z',free_until:'2026-12-28T12:00:00Z'},{title:'Futuro',url:'https://example.org/4',free_from:'2026-12-28T12:00:00Z'}],history:[]};const result=JSON.parse(s.run(`JSON.stringify(freeAvailability(fixture,Date.parse('2026-12-27T12:00:00Z')))`));assert.deepEqual(result.current.map(x=>x.title),['Ativo','Começou']);assert.deepEqual(result.upcoming.map(x=>x.title),['Futuro']);assert.deepEqual(result.history.map(x=>x.title),['Vencido']);});
test('grátis exibe hora local, omite vendedor de teste e não inventa hora diária',()=>{const s=setup();const html=s.run(`freeCard({title:'Jogo',seller:'Epic Dev Test Account',free_until:'2026-12-27T17:00:00Z',url:'https://example.org'},'current')`);assert.doesNotMatch(html,/Epic Dev Test Account/);assert.match(html,/\d{2}:\d{2}/);assert.match(s.run(`fmtDate('2026-12-27')`),/horário não informado/);assert.doesNotMatch(s.run(`freeCard({title:'Antigo',url:'https://example.org'},'history')`),/Resgatar grátis/);});
test('estatística usa favorito no singular',()=>{const s=setup();s.run(`PAYLOAD={blocks:[]};FAVS=new Set(['1']);renderStats();`);assert.match(s.node('stat-strip').innerHTML,/favorito salvo/);assert.doesNotMatch(s.node('stat-strip').innerHTML,/favoritos salvos/);});

test('Epic conta a seleção exibida e aceita busca sem resultados', () => {
  const s = setup();
  s.context.epicFixture = {
    total: 2,
    games: [
      { title: 'Norte', sale_brl: 5, discount: 80, cheaper_than_steam: true },
      { title: 'Sul', sale_brl: 9, discount: 50, cheaper_than_steam: false },
    ],
  };
  const render = () => {
    s.run('renderEpic()');
    return s.node('epic-root').innerHTML;
  };
  s.run('EPIC_PAYLOAD = epicFixture; EPIC_ONLY_CHEAPER = false;');
  assert.match(render(), /\b2 jogos\b/);
  s.run('EPIC_ONLY_CHEAPER = true');
  const filtered = render();
  assert.match(filtered, /\b1 jogo\b/);
  assert.match(filtered, /Norte/);
  assert.doesNotMatch(filtered, /Sul/);
  s.node('epic-search').value = 'sul';
  assert.match(render(), /Nenhuma promoção/);
});

test('atalhos e modos distinguem mínima verificada, preço próximo e menor observado', () => {
  const s = setup();
  s.run('PAYLOAD = {generated_at: new Date().toISOString()}');
  const game = {
    name: 'Nome <especial>', appid: 100, discount: 50, score: 8, pct_positive: 95,
    orig_price: 'R$ 20,00', sale_price: 'R$ 10,00', low_src: 'obs',
    price_low: {price_cents: 1000, observation_days: 3, historical: true},
  };
  s.context.offer = game;
  function verify(state, historic, nearby) {
    assert.equal(s.run('historicalPriceState(offer)'), state);
    assert.equal(s.run(`passesFilter(offer, {...${baseFilter}, tagHist:true})`), historic);
    assert.equal(s.run(`passesFilter(offer, {...${baseFilter}, nearLow:true})`), nearby);
    for (const mode of ['itemCard', 'itemRow']) {
      const html = s.run(`${mode}(offer, 1, false)`);
      assert.match(html, /Nome &lt;especial&gt;/);
      assert.match(html, /data-fav="100"/);
      if (state) assert.ok(html.includes(state), mode);
      else assert.doesNotMatch(html, /historical-(low|near)/);
    }
  }
  verify('historical-low', true, true);
  game.sale_price = 'R$ 11,00';
  verify('historical-near', false, true);
  game.sale_price = 'R$ 11,01';
  verify(null, false, false);
  game.sale_price = 'R$ 10,00';
  game.price_low.historical = false;
  verify(null, false, true);
  game.price_low.observation_days = 1;
  verify(null, false, false);
  game.price_low.historical = true;
  s.run("PAYLOAD.generated_at = '2020-01-01T00:00:00Z'");
  verify(null, false, false);
});

test('mínima local mostra origem, data e cobertura sem atribuir confirmação externa', () => {
  const s = setup();
  s.context.offer = {
    sale_price: 'R$ 8,00', low_src: 'obs',
    price_low: {price_cents: 800, historical: false, source: 'GamePromo', source_url: null,
      low_at: '2026-12-28T15:00:00Z', first_seen: '2026-12-20T15:00:00Z', observation_days: 3},
  };
  s.run('PAYLOAD = {generated_at: new Date().toISOString()}');
  const html = s.run('priceLowHtml(offer)');
  assert.match(html, /Menor observado Steam/);
  assert.match(html, /GamePromo · 3 datas coletadas/);
  assert.match(html, /Em 28\/12\/2026/);
  assert.match(html, /desde 20\/12\/2026/);
  assert.match(html, /este preço não está confirmado pelo histórico externo/);
  assert.doesNotMatch(html, /IsThereAnyDeal|aguardando|indisponível|href=/i);
  assert.equal(s.run('historicalPriceState(offer)'), null);
  assert.equal(s.run(`passesFilter(offer, {...${baseFilter}, tagHist:true})`), false);
  s.context.offer.price_low.observation_days = 1;
  assert.match(s.run('priceLowHtml(offer)'), /GamePromo · 1 data coletada/);
  assert.doesNotMatch(s.run('priceLowHtml(offer)'), /1 datas/);
});

test('mínima externa preserva atribuição e link verificados', () => {
  const s = setup();
  const html = s.run(`priceLowHtml({price_low:{price_cents:1000,historical:true,
    source:'IsThereAnyDeal',source_url:'https://isthereanydeal.com/game/exemplo/history/',
    low_at:'2026-12-20T15:00:00Z'}})`);
  assert.match(html, /Baixa histórica Steam/);
  assert.match(html, /href="https:\/\/isthereanydeal.com\/game\/exemplo\/history\/"/);
  assert.match(html, /Em 20\/12\/2026/);
  assert.doesNotMatch(html, /GamePromo|aguardando/i);
});

test('combinação de tags, orçamento e favoritos restringe a mesma seleção', () => {
  const s = setup();
  s.run(`FAVS = new Set(['1', '2', '3', '4']);
    const combined = {...${baseFilter}, tagFav:true, budget:20,
      includeTags:['RPG', 'Ação'], excludeTags:['Terror', 'VR']};`);
  s.context.candidates = [
    ['1', '20,00', ['RPG', 'Ação']],
    ['2', '20,01', ['RPG', 'Ação']],
    ['3', '17,00', ['RPG']],
    ['4', '12,00', ['RPG', 'Ação', 'VR']],
    ['5', '10,00', ['RPG', 'Ação']],
  ].map(([appid, price, tags]) => ({appid, sale_price: 'R$ ' + price, tags}));
  assert.deepEqual(Array.from(s.run('candidates.filter(g => passesFilter(g, combined)).map(g => g.appid)')), ['1']);
});
test('card compacto identifica a origem da mínima e não recomenda oferta vencida', () => {
  const s = setup();
  const offer = {
    appid: 42, name: 'Jogo "A"', sale_price: 'R$ 12,00', orig_price: 'R$ 24,00',
    discount: 50, low_src: 'obs', price_low: {price_cents: 1200, observation_days: 1},
  };
  s.context.offer = offer;
  s.run('PAYLOAD = {generated_at: new Date().toISOString()}');
  const card = () => s.run('itemCard(offer, 1, false)');
  assert.match(card(), /Primeiro registro/i);
  assert.match(card(), /data-game-details="42"/);
  assert.match(card(), /aria-label="[^"]*Jogo &quot;A&quot;"/);
  offer.price_low.observation_days = 2;
  assert.match(card(), /Menor observado/i);
  offer.price_low.historical = true;
  assert.match(card(), /Baixa histórica/i);
  s.run("PAYLOAD.generated_at = '2020-01-01T00:00:00Z'");
  assert.doesNotMatch(card(), /Baixa histórica|Menor observado/i);
  assert.match(card(), /Confira na loja/i);
});
test('o contador de grátis inclui apenas resgates válidos que batem com a busca', () => {
  const s = setup();
  let shown;
  s.context.window.GamePromoRefine = {
    freeQuery: '',
    paneUpdated(name, total) {
      assert.equal(name, 'free');
      shown = total;
    },
  };
  s.context.freeFixture = {
    current: [{title:'Oferta disponível', url:'https://example.org/now', free_until:'2099-01-01T00:00:00Z'}],
    history: [{title:'Oferta encerrada', url:'https://example.org/before', free_until:'2020-01-01T00:00:00Z'}],
    upcoming: [{title:'Jogo futuro', url:'https://example.org/later', free_from:'2098-01-01T00:00:00Z'}],
  };
  s.run('FREE_PAYLOAD = freeFixture; renderFree()');
  assert.equal(shown, 1);
  s.context.window.GamePromoRefine.freeQuery = 'encerrada';
  s.run('renderFree()');
  assert.equal(shown, 0);
  assert.match(s.node('free-root').innerHTML, /Oferta encerrada/);
  assert.doesNotMatch(s.node('free-root').innerHTML, /Resgatar grátis/);
});
