/* Approved classic refinement: keep the original controls and handlers as the source of state. */
(() => {
  const $=(selector,root=document)=>root.querySelector(selector);
  const $$=(selector,root=document)=>[...root.querySelectorAll(selector)];
  const desktop=matchMedia('(min-width:1100px)');
  const panes=new Map();
  let activeSheet=null,lastSheetTrigger=null,detailId=null,detailTrigger=null;
  const build=(tag,className,text)=>{const node=document.createElement(tag);if(className)node.className=className;if(text)node.textContent=text;return node;};
  const button=(text,className='secondary')=>{const node=build('button',className,text);node.type='button';return node;};
  const safeURL=value=>{try{const url=new URL(value);return url.protocol==='https:'?url.href:'#';}catch{return '#';}};
  let filterDialog,profileDialog,infoDialog,gameDialog;
  function makeDialog(label,className=''){
    const dialog=build('dialog','refine-dialog '+className),head=build('div','dialog-heading'),title=build('h2','',label),close=button('×','dialog-dismiss');
    title.id='dialog-title-'+label.toLowerCase().replace(/[^a-z0-9]/g,'');dialog.setAttribute('aria-labelledby',title.id);close.setAttribute('aria-label','Fechar '+label);close.onclick=()=>dialog.close();head.append(title,close);dialog.append(head);document.body.append(dialog);
    dialog.addEventListener('click',event=>{if(event.target!==dialog)return;const r=dialog.getBoundingClientRect();if(event.clientX<r.left||event.clientX>r.right||event.clientY<r.top||event.clientY>r.bottom)dialog.close();});
    return dialog;
  }
  function openDialog(dialog,trigger){dialog._trigger=trigger||document.activeElement;if(!dialog.open)dialog.showModal();window.GamePromoMotion?.revealPanel(dialog);$('.dialog-dismiss',dialog)?.focus();}
  function closeFocus(dialog){const trigger=dialog._trigger;if(trigger?.isConnected)trigger.focus({preventScroll:true});}
  function initializeHeader(){
    const header=$('.topbar'),actions=$('.topbar-actions'),nav=$('nav.tabs');
    header.insertBefore(nav,actions);header.classList.add('refine-header');nav.setAttribute('aria-label','Seções de jogos');
    const labels={deals:'Steam',epic:'Epic',free:'Grátis',gamepass:'Game Pass',crowd:'Indies',events:'Eventos',releases:'Lançamentos'};
    $$('.tab-btn',nav).forEach(tab=>{tab.setAttribute('aria-label',tab.textContent.trim());tab.textContent=labels[tab.dataset.tab]||tab.textContent;});
    const navWrap=build('div','tabs-viewport'),next=button('›','tabs-next');nav.before(navWrap);navWrap.append(nav,next);next.setAttribute('aria-label','Ver próximas abas');next.onclick=()=>nav.scrollBy({left:220,behavior:matchMedia('(prefers-reduced-motion: reduce)').matches?'instant':'smooth'});
    const updateArrow=()=>{next.hidden=nav.scrollWidth<=nav.clientWidth+3;next.disabled=nav.scrollLeft+nav.clientWidth>=nav.scrollWidth-3;};nav.addEventListener('scroll',updateArrow,{passive:true});window.addEventListener('resize',updateArrow);requestAnimationFrame(updateArrow);
    nav.addEventListener('click',event=>{const tab=event.target.closest('.tab-btn');tab?.scrollIntoView({block:'nearest',inline:'nearest',behavior:'instant'});});
    profileDialog=makeDialog('Perfil Steam');const comparison=$('.profile-comparison');comparison.open=true;profileDialog.append(comparison);const profile=button('Perfil Steam','header-profile');profile.onclick=()=>openDialog(profileDialog,profile);actions.append(profile);
    infoDialog=makeDialog('Sobre o ranking');const hero=$('.hero');infoDialog.append(hero);const formula=$('.formula');if(formula)infoDialog.append(formula);
    const github=$('a[aria-label="GitHub"]',actions);if(github){github.className='refine-text-link';github.textContent='Código no GitHub ↗';infoDialog.append(github);}
    const info=button('☰','icon-btn header-menu');info.setAttribute('aria-label','Menu e informações');info.onclick=()=>openDialog(infoDialog,info);actions.append(info);
    const profileMenu=button('Comparar perfil Steam');profileMenu.onclick=()=>{const returnTarget=infoDialog._trigger;infoDialog.close();openDialog(profileDialog,returnTarget);};infoDialog.append(profileMenu);
    for(const dialog of [infoDialog,profileDialog])dialog.addEventListener('close',()=>closeFocus(dialog));
  }
  function advancedCount(pane){
    if(pane.name==='deals'){
      const f=filterState();return Number(!!f.genre)+Number(!!f.category)+Number(f.includeTags.length>0)+Number(f.excludeTags.length>0)+Number(f.budget>0)+Number(f.gems)+Number(f.nearLow)+Number(f.minDisc>0)+Number(f.minPct>0)+Number(f.tagNew)+Number(f.tagWish);
    }
    return $$('input,select',pane.controls).filter(control=>control.type==='checkbox'?control.checked:control.multiple?[...control.selectedOptions].length>0:control.value!==''&&control.value!=='0').length+Number(pane.name==='epic'&&EPIC_ONLY_CHEAPER);
  }
  function updatePane(name,total){
    const pane=panes.get(name);if(!pane)return;
    const count=advancedCount(pane);pane.trigger.textContent='☷ Filtros'+(count?' ('+count+')':'');pane.trigger.classList.toggle('has-filters',!!count);
    if(Number.isFinite(total))pane.total=total;
    pane.count.textContent=pane.total.toLocaleString('pt-BR')+' '+(name==='free'?'grátis agora':name==='events'?(pane.total===1?'evento':'eventos'):name==='crowd'?(pane.total===1?'resultado':'resultados'):(pane.total===1?'jogo':'jogos'));
    if(name==='deals'){const near=filterState().nearLow;pane.near?.setAttribute('aria-pressed',String(near));pane.near?.classList.toggle('active',near);}
    if(activeSheet===pane)$('.sheet-results',filterDialog).textContent='Ver '+pane.total.toLocaleString('pt-BR')+' resultados';
  }
  function refreshCounts(){for(const name of panes.keys())updatePane(name);}
  function closeSheet(){
    if(activeSheet){if(activeSheet.name==='deals'){const clear=el('f-clear');$('.filter-heading',activeSheet.panel).insertBefore(clear,$('.collapse-sidebar',activeSheet.panel));}activeSheet.side.append(activeSheet.panel);activeSheet.trigger.setAttribute('aria-expanded','false');activeSheet=null;}
    lastSheetTrigger?.focus({preventScroll:true});
  }
  function toggleFilters(pane){
    if(desktop.matches){const closed=pane.shell.classList.toggle('filters-collapsed');pane.trigger.setAttribute('aria-expanded',String(!closed));window.GamePromoMotion?.revealPanel(pane.content);return;}
    activeSheet=pane;lastSheetTrigger=pane.trigger;$('.sheet-content',filterDialog).append(pane.panel);if(pane.name==='deals')$('.sheet-footer',filterDialog).prepend(el('f-clear'));pane.trigger.setAttribute('aria-expanded','true');$('.sheet-results',filterDialog).textContent='Ver '+pane.total.toLocaleString('pt-BR')+' resultados';openDialog(filterDialog,pane.trigger);filterDialog.scrollTop=0;$('.sheet-content',filterDialog).scrollTop=0;requestAnimationFrame(()=>{filterDialog.scrollTop=0;});
  }
  function buildPane(name){
    const section=el('tab-'+name);if(!section)return;
    const originalFilters=name==='deals'?$('.toolbar .filters',section):$('.filters',section);
    const search=name==='gamepass'?el('gp-search'):originalFilters?.querySelector('input[type="search"]');
    const sort=name==='deals'?el('f-sort'):name==='epic'?el('epic-sort'):null;
    const shell=build('div','refine-shell'),side=build('aside','filters-side'),panel=build('div','filter-panel'),panelHead=build('div','filter-heading'),controls=originalFilters||build('div');
    const heading=build('h2','','Filtros'),trigger=button('☷ Filtros','filters-trigger');trigger.setAttribute('aria-expanded',String(desktop.matches));trigger.setAttribute('aria-controls','filter-panel-'+name);panel.id='filter-panel-'+name;
    const content=build('div','refine-content'),query=build('div','query-header'),count=build('h2','results-count'),quick=build('div','quick-filters legend');
    if(search){search.classList.add('query-search');query.append(search);}
    else if(name==='free'){
      const freeSearch=build('input','query-search');freeSearch.type='search';freeSearch.placeholder='Buscar por nome';freeSearch.setAttribute('aria-label','Buscar jogo grátis');freeSearch.addEventListener('input',()=>{window.GamePromoRefine.freeQuery=freeSearch.value;renderFree();});query.append(freeSearch);
    }
    if(sort){sort.classList.add('query-sort');query.append(sort);}
    if(name==='deals'){
      const view=el('view-toggle');view.classList.add('query-view');query.append(view);$$('button',view).forEach((b,i)=>{b.setAttribute('aria-label',i?'Modo tabela':'Modo cards');b.title=i?'Tabela':'Cards';b.textContent=i?'☷':'▦';});
      const legend=$('.legend',section);for(const tag of ['fav','hist']){const b=legend?.querySelector('[data-tag="'+tag+'"]');if(b){b.innerHTML=tag==='fav'?'<span class="quick-symbol" aria-hidden="true">☆</span><b>Favoritos</b>':'<span class="quick-symbol historical-symbol" aria-hidden="true">↘</span><b>Baixa histórica</b>';quick.append(b);}}
      const near=button('','legend-item near-shortcut');near.innerHTML='<span class="quick-symbol near-symbol" aria-hidden="true">●</span><b>Até 10%</b>';near.setAttribute('aria-label','Filtrar até 10% da mínima conhecida');near.addEventListener('click',()=>{el('f-near-low').checked=!el('f-near-low').checked;el('f-near-low').dispatchEvent(new Event('change',{bubbles:true}));});quick.append(near);
      if(legend){legend.classList.add('advanced-shortcuts');controls.append(legend);}
      const clear=el('f-clear');panelHead.append(heading,clear);
    }else panelHead.append(heading);
    controls.classList.remove('filters');controls.classList.add('filter-controls');panel.append(panelHead,controls);side.append(panel);shell.append(side,content);query.append(trigger,count,quick);content.append(query);
    const sourceChildren=[...section.children];for(const child of sourceChildren){if(child.classList.contains('toolbar'))continue;content.append(child);}
    section.append(shell);$('.toolbar',section)?.remove();section.classList.add('refine-pane');
    if(!search&&name!=='free')query.classList.add('no-search');
    const pane={name,section,shell,side,panel,controls,content,query,count,quick,trigger,total:0,near:$('.near-shortcut',quick)};panes.set(name,pane);trigger.onclick=()=>toggleFilters(pane);
    if(!$$('input,select,button,details',controls).length){side.hidden=true;trigger.hidden=true;shell.classList.add('no-sidebar');}
    if(name==='deals'){
      const subtitle=el('subtitle');subtitle.classList.add('compact-source-status');query.after(subtitle);query.classList.add('steam-query');
      const labels=[['f-genre','Gênero'],['f-category','Recursos'],['f-budget','Preço máximo R$'],['f-discount','Desconto mínimo'],['f-review','Avaliação mínima']];
      for(const [id,text] of labels){const node=el(id);if(!node)continue;const label=build('label','filter-field'),caption=build('span','',text);node.before(label);label.append(caption,node);}
      const closeSide=button('Recolher','collapse-sidebar');closeSide.onclick=()=>toggleFilters(pane);panelHead.append(closeSide);
    }
    if(name==='gamepass'){const explanation=el('gp-subscription');if(explanation){const details=build('details','source-explanation'),summary=build('summary','','Mensalidade, comparação e validade');explanation.before(details);details.append(summary,explanation);}}
    for(const intro of $$('.free-intro',content)){if(intro.parentElement!==content||intro.querySelector('details'))continue;const disclosure=build('details','source-explanation'),summary=build('summary','','Critérios e informações');intro.before(disclosure);disclosure.append(summary,intro);}
    return pane;
  }
  function detailHTML(g){
    return `<h2>${escapeHtml(g.name)}</h2>${g.is_new?'<p class="detail-status">Novo no catálogo coletado</p>':''}${COMPARE_ACTIVE&&WISHLIST.has(Number(g.appid))?'<p class="detail-status">Na sua wishlist</p>':''}<img class="detail-cover" src="${escapeHtml(headerImg(g))}" alt=""><div class="detail-prices"><strong>${escapeHtml(g.sale_price||'Sem preço confirmado')}</strong>${g.orig_price?`<s>${escapeHtml(g.orig_price)}</s>`:''}<span>−${Number(g.discount)||0}%</span></div>${qsealHtml(g)}<div class="detail-provenance">${priceLowHtml(g)}${sparkline(g.price_history)}</div><p>${escapeHtml(g.pct_positive??'—')}% positivas · ${escapeHtml(g.reviews_human??g.total_reviews??'—')} avaliações</p><p>${escapeHtml(scoreDetails(g))}</p>${g.score_rationale?`<p>${escapeHtml(g.score_rationale)}</p>`:''}<div class="tag-row">${(g.tags||g.genres||[]).map(tag=>`<span class="tag">${escapeHtml(tag)}</span>`).join('')}${deckPill(g,false)}</div><div class="detail-score">${gaugeHtml(g.score)}</div>${storeBestHtml(g)}<p class="detail-history-note">Menor observado considera apenas as datas coletadas. Baixa histórica verificada usa a fonte e a edição informadas acima; não são a mesma cobertura.</p><div class="detail-actions"><a class="btn-primary" href="${escapeHtml(safeURL(g.url))}" target="_blank" rel="noopener noreferrer">Ver na Steam ↗</a><button class="secondary ${FAVS.has(String(g.appid))?'on':''}" data-fav="${escapeHtml(g.appid)}" data-fav-label="true" data-fav-name="${escapeHtml(g.name)}" aria-label="${FAVS.has(String(g.appid))?'Remover dos favoritos':'Favoritar'} ${escapeHtml(g.name)}" aria-pressed="${FAVS.has(String(g.appid))}">${FAVS.has(String(g.appid))?'★':'☆'} Favorito</button></div>`;
  }
  function showDetails(id,trigger){const found=allGames().find(({g})=>String(g.appid)===String(id));if(!found)return;detailId=String(id);detailTrigger=trigger;$('.game-dialog-content',gameDialog).innerHTML=detailHTML(found.g);openDialog(gameDialog,trigger);}
  document.addEventListener('DOMContentLoaded',()=>{
    document.body.classList.add('refined-classic');
    initializeHeader();
    filterDialog=makeDialog('Filtros','filter-sheet');filterDialog.append(build('div','sheet-content'));const footer=build('div','sheet-footer'),results=button('Ver resultados','btn-primary sheet-results');results.onclick=()=>filterDialog.close();footer.append(results);filterDialog.append(footer);filterDialog.addEventListener('close',closeSheet);
    for(const name of ['deals','epic','free','gamepass','crowd','events','releases'])buildPane(name);
    gameDialog=makeDialog('Detalhes do jogo','game-dialog');gameDialog.append(build('div','game-dialog-content'));gameDialog.addEventListener('close',()=>{if(detailTrigger?.isConnected)detailTrigger.focus({preventScroll:true});else $('[data-game-details="'+CSS.escape(detailId||'')+'"]')?.focus({preventScroll:true});});
    document.addEventListener('click',event=>{
      if(event.defaultPrevented)return;
      const selection=window.getSelection();
      if(selection&&!selection.isCollapsed&&selection.toString().trim())return;
      let trigger=event.target.closest('[data-game-details]');
      if(!trigger){
        const card=event.target.closest('.decision-card');
        if(!card||event.target.closest('button,a,input,select,textarea,summary,details,[contenteditable="true"]'))return;
        trigger=card.querySelector('.inspect-title[data-game-details]');
      }
      if(trigger){event.preventDefault();showDetails(trigger.dataset.gameDetails,trigger);}
    });
    desktop.addEventListener('change',()=>{if(filterDialog.open)filterDialog.close();for(const pane of panes.values())pane.trigger.setAttribute('aria-expanded',String(desktop.matches&&!pane.shell.classList.contains('filters-collapsed')&&!pane.trigger.hidden));});
    const narrow=matchMedia('(max-width:600px)');
    function sortLabels(){for(const id of ['f-sort','epic-sort'])for(const option of el(id)?.options||[]){option.dataset.fullLabel ||= option.textContent;option.textContent=narrow.matches?option.dataset.fullLabel.replace(/^Ordenar:\s*/,''):option.dataset.fullLabel;}}
    narrow.addEventListener('change',sortLabels);sortLabels();
    refreshCounts();
  });
  window.GamePromoRefine={freeQuery:'',resultsChanged({total}){updatePane('deals',total);},paneUpdated:updatePane};
})();
