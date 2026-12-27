import {
  defaultPrefs,
  validate,
  mergeProfile,
  filterItems,
  visibleSelection,
  agendaDates,
  agendaItems,
  catalogState,
  historyDate,
  historySegments,
} from "./logic.mjs";
import { animate } from "/assets/anime.esm.js";
const $ = (s, root = document) => root.querySelector(s);
const $$ = (s, root = document) => [...root.querySelectorAll(s)];
const esc = (s) =>
  String(s ?? "").replace(
    /[&<>"']/g,
    (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[
        c
      ],
  );
const money = (n) =>
  n === null || n === undefined
    ? "Preço não confirmado"
    : new Intl.NumberFormat("pt-BR", {
        style: "currency",
        currency: "BRL",
      }).format(n / 100);
const date = (s) =>
  s
    ? new Date(s).toLocaleString("pt-BR", {
        dateStyle: "short",
        timeStyle: "short",
      })
    : "Não informado";
const KEY = "gpr.profile.v2",
  motion = matchMedia("(prefers-reduced-motion: reduce)"),
  animations = new Map(),
  targetDrafts = new Map(),
  mobileLayout = matchMedia("(max-width:760px)");
let prefs = defaultPrefs(),
  data = { items: [], feeds: {}, alerts: [], missing: [], basket: {} },
  view = "radar",
  selected = null,
  request = 0,
  aborter,
  historyRequest = 0,
  toastTimer,
  renderLimit = 120,
  filtersOpen = false;
try {
  const raw = localStorage.getItem(KEY);
  if (raw) prefs = validate(JSON.parse(raw));
} catch {
  /* A corrupted profile does not prevent browsing. */
}
function focusSnapshot(root = document) {
  const el = document.activeElement;
  if (!el || !root.contains(el)) return null;
  return {
    id: el.id,
    name: el.name,
    action: el.dataset.save
      ? "save"
      : el.dataset.owned
        ? "owned"
        : el.dataset.hide
          ? "hide"
          : el.dataset.removeTarget
            ? "removeTarget"
            : null,
    value: el.value,
    start: el.selectionStart,
    end: el.selectionEnd,
  };
}
function restoreFocus(snapshot, root = document) {
  if (!snapshot) return;
  let el = snapshot.id
    ? document.getElementById(snapshot.id)
    : snapshot.name
      ? root.querySelector(`[name="${snapshot.name}"]`)
      : snapshot.action
        ? root.querySelector(
            `[data-${snapshot.action.replace(/[A-Z]/g, (c) => "-" + c.toLowerCase())}]`,
          )
        : null;
  if (el) {
    if (snapshot.name === "target") {
      el.value = snapshot.value;
    }
    el.focus({ preventScroll: true });
    if (
      snapshot.start !== null &&
      snapshot.start !== undefined &&
      el.type !== "number"
    )
      el.setSelectionRange?.(snapshot.start, snapshot.end);
  }
}
function persist() {
  try {
    localStorage.setItem(KEY, JSON.stringify(prefs));
  } catch {
    toast(
      "Não foi possível salvar neste navegador. Exporte suas listas para guardá-las.",
    );
  }
}
function move(el, kind = "enter") {
  if (!el) return;
  animations.get(el)?.revert();
  animations.delete(el);
  if (motion.matches) return;
  const a = animate(
    el,
    kind === "pulse"
      ? { scale: [1, 0.97, 1], duration: 220, ease: "outQuad" }
      : {
          opacity: [0.65, 1],
          translateY: [kind === "detail" ? 9 : 5, 0],
          duration: 240,
          ease: "outCubic",
        },
  );
  animations.set(el, a);
  a.then(() => {
    if (animations.get(el) === a) animations.delete(el);
  });
}
function cleanupMotion() {
  for (const a of animations.values()) a.revert();
  animations.clear();
}
motion.addEventListener("change", cleanupMotion);
window.addEventListener("pagehide", () => {
  cleanupMotion();
  aborter?.abort();
  clearInterval(poller);
});
function toast(message) {
  clearTimeout(toastTimer);
  const el = $("#toast");
  el.textContent = message;
  el.hidden = false;
  move(el);
  toastTimer = setTimeout(() => (el.hidden = true), 4500);
}
function safeURL(url) {
  try {
    const u = new URL(url);
    return u.protocol === "https:" ? u.href : null;
  } catch {
    return null;
  }
}
function cover(x, hero = false) {
  const url = safeURL(x.image);
  return `<div class="cover-wrap ${hero ? "hero-wrap" : ""}"><span class="cover-fallback">${esc(x.title)}</span>${url ? `<img class="cover ${hero ? "detail-hero" : ""}" src="${esc(url)}" alt="${hero ? esc(x.title) : ""}" loading="${hero ? "eager" : "lazy"}">` : `<span class="cover failed ${hero ? "detail-hero" : ""}"></span>`}</div>`;
}
function wireImages(root) {
  $$("img.cover", root).forEach((img) => {
    img.addEventListener("error", () => img.classList.add("failed"), {
      once: true,
    });
    if (img.complete && !img.naturalWidth) img.classList.add("failed");
  });
}
function storeHTML(x) {
  return `${esc(x.store || x.source)}${x.owned ? " · Na biblioteca" : ""}`;
}
function prices(x) {
  return `<span class="price">${x.price === 0 && x.kind === "free" ? "Grátis" : money(x.price)}</span>${x.regular > x.price && x.price !== null ? `<s class="old-price">${money(x.regular)}</s>` : ""}${x.discount ? `<span class="discount">-${x.discount}%</span>` : ""}`;
}
function verdictText(x) {
  return (
    {
      buy: "Comprar",
      wait: "Esperar",
      watch: "Acompanhar",
      claim: "Resgatar",
      included: "Já incluído",
      expired: "Encerrada",
      unknown: "Conferir",
    }[x.verdict] || x.label
  );
}
function row(x) {
  return `<article class="game-row ${x.id === selected ? "selected" : ""}" data-id="${esc(x.id)}">${cover(x)}<div class="game-info"><button class="game-name" data-inspect="${esc(x.id)}" aria-label="Ver detalhes de ${esc(x.title)}">${esc(x.title)}</button><div class="game-store">${storeHTML(x)}</div><div class="row-money">${prices(x)}</div></div><div class="row-actions"><button class="verdict ${esc(x.verdict)}" data-inspect="${esc(x.id)}">${x.verdict === "buy" ? "✓" : x.verdict === "wait" ? "◷" : "↗"} ${esc(verdictText(x))}</button></div></article>`;
}
function updateStoreLabel() {
  const all = $('#store option[value=""]');
  if (all) all.textContent = mobileLayout.matches ? "Todas" : "Todas as lojas";
}
function filtered() {
  return filterItems(
    data.items,
    {
      search: $("#search").value,
      store: $("#store").value,
      max: $("#max-price").value,
      kind: $("#kind").value,
      sort: $("#sort").value,
      owned: $("#owned-show").checked,
      hidden: $("#hidden-show").checked,
      tag: $("#tag").value,
      discount: $("#min-discount").value,
      gems: $("#gems").checked,
      near: $("#near-low").checked,
    },
    view,
    data.basket,
  );
}
function syncSelection(rows) {
  const next = visibleSelection(selected, rows.slice(0, renderLimit));
  if (next === selected) return;
  selected = next;
  if (next) showDetail(next, false);
  else {
    historyRequest++;
    $("#detail").innerHTML =
      '<p class="muted">Nenhum jogo nesta seleção. Atualize o radar ou ajuste a lista.</p>';
    $("#mobile-detail-body").innerHTML = "";
    if ($("#mobile-detail").open) $("#mobile-detail").close();
  }
}
function catalogEmptyHTML() {
  const failed = catalogState(data) === "failed";
  return `<div class="empty"><strong>${failed ? "As fontes não trouxeram um catálogo válido" : "O catálogo ainda está vazio"}</strong>${failed ? "Confira o diagnóstico das fontes e a última coleta válida." : "Execute a coleta de ofertas no serviço local e depois consulte novamente."} A atualização do radar consulta o catálogo já coletado.<div class="detail-actions"><button id="retry">Atualizar radar</button><button data-diagnosis>Ver diagnóstico das fontes</button></div></div>`;
}
function renderList(animateChange = true) {
  const xs = filtered(),
    result = $("#results"),
    focused =
      document.activeElement?.closest("[data-inspect]")?.dataset.inspect;
  if (view === "agenda") {
    renderAgenda();
    return;
  }
  syncSelection(xs);
  result.innerHTML = !data.items.length
    ? catalogEmptyHTML()
    : xs.length
      ? xs.slice(0, renderLimit).map(row).join("") +
        (xs.length > renderLimit
          ? `<button id="load-more" style="margin-top:18px;width:100%">Mostrar mais ${Math.min(120, xs.length - renderLimit)} ofertas</button>`
          : "")
      : `<div class="empty"><strong>${view === "saved" ? "Sua lista começa aqui" : view === "basket" ? "Nenhuma compra recomendada nesta cesta" : "Nenhuma oferta encontrada"}</strong>${view === "saved" ? "Abra um jogo e toque em “Salvar na lista” para acompanhar preços." : view === "basket" ? "Salve jogos no radar. A cesta considera apenas os que valem a compra e cabem no orçamento." : "Experimente outra busca ou amplie os filtros."}<br><button id="clear-filters" style="margin-top:16px">Limpar filtros</button></div>`;
  wireImages(result);
  $("#result-count").textContent =
    `${Math.min(xs.length, renderLimit)} de ${xs.length} ${xs.length === 1 ? "oferta" : "ofertas"}${data.alerts.length ? ` · ${data.alerts.length} ${data.alerts.length === 1 ? "alerta" : "alertas"} no seu perfil` : ""}`;
  if (animateChange) move(result);
  if (focused) {
    const btn = $$("[data-inspect]", result).find(
      (el) => el.dataset.inspect === focused,
    );
    btn?.focus({ preventScroll: true });
  }
}
function renderTools() {
  const titles = {
    radar: "Radar de ofertas",
    saved: "Minha lista",
    basket: "Sua cesta, bem pensada",
    agenda: "Agenda de jogos",
  };
  $("#page-title").textContent = titles[view];
  document.title = `${titles[view]} — GamePromoRanker`;
  const inactive = view === "basket" || view === "agenda";
  $(".toolbar").hidden = inactive;
  $("#filters").hidden = inactive || !filtersOpen;
  $("#filter-toggle").setAttribute(
    "aria-expanded",
    String(!inactive && filtersOpen),
  );
  const tool = $("#view-tools");
  tool.innerHTML =
    view === "basket"
      ? `<form id="budget-form" class="budget-form"><label>Seu orçamento (R$)<input name="budget" type="number" min="0" max="1000000" step="0.01" value="${(prefs.budget / 100).toFixed(2)}" required></label><button class="primary">Otimizar cesta</button></form><div class="summary"><strong>${data.basket.count || 0} ${data.basket.count === 1 ? "jogo" : "jogos"} · ${money(data.basket.total || 0)}</strong><br>Sobram ${money(data.basket.remaining ?? prefs.budget)} · economia de ${money(data.basket.savings || 0)}<p class="small muted">${data.basket.exact === false ? "Seleção aproximada para uma lista extensa." : "Melhor soma das notas dentro do orçamento."} Uma oferta por jogo, entre os itens salvos recomendados.</p></div>`
      : view === "saved" && data.missing.length
        ? `<div class="summary">${data.missing.length} ${data.missing.length === 1 ? "item da sua lista ainda sem cotação" : "itens da sua lista ainda sem cotação"}. Suas metas continuam guardadas.<details><summary>Ver identificadores sem cotação</summary>${data.missing.map((id) => `<div class="stat-line"><span>${esc(id)}</span><button class="verdict" data-save="${esc(id)}">Remover da lista</button></div>`).join("")}</details></div>`
        : "";
  $$(".saved-count").forEach(
    (el) =>
      (el.textContent = prefs.saved.length ? `(${prefs.saved.length})` : ""),
  );
  $$("[data-view]").forEach((el) => {
    el.classList.toggle("active", el.dataset.view === view);
    if (el.dataset.view === view) el.setAttribute("aria-current", "page");
    else el.removeAttribute("aria-current");
  });
}
function renderAgenda() {
  const rows = agendaItems(data.items);
  syncSelection(rows);
  $("#results").innerHTML = !data.items.length
    ? catalogEmptyHTML()
    : rows.length
      ? rows
          .slice(0, renderLimit)
          .map(
            (x) =>
              `<article class="agenda-item"><button class="game-name" data-inspect="${esc(x.id)}">${esc(x.title)}</button><p>${esc(x.store)} · ${esc(x.kind === "release" ? "Lançamento" : x.kind === "campaign" ? "Campanha" : x.kind === "free" ? "Resgate grátis" : x.kind === "upcoming" ? "Em breve" : "Oferta")}</p>${agendaDates(
                x,
              )
                .map(
                  (d) =>
                    `<div><time datetime="${esc(d.at)}">${esc(d.label)}: ${date(d.at)}</time></div>`,
                )
                .join("")}</article>`,
          )
          .join("") +
        (rows.length > renderLimit
          ? '<button id="load-more" style="margin-top:18px;width:100%">Mostrar mais eventos</button>'
          : "")
      : '<div class="empty"><strong>Sem datas confirmadas</strong>As próximas ofertas, resgates e lançamentos aparecem aqui quando a fonte informar uma data.</div>';
  $("#result-count").textContent =
    `${Math.min(rows.length, renderLimit)} de ${rows.length} eventos · datas no seu fuso local`;
}
function feeds() {
  const names = {
    steam: "Steam",
    gog: "GOG",
    epic_free: "Epic · jogos grátis",
    steam_releases: "Steam · lançamentos",
    steam_tracked: "Steam · sua lista",
    gamepass: "Game Pass",
    kickstarter: "Kickstarter",
  };
  $("#feeds").innerHTML = Object.entries(data.feeds).length
    ? Object.entries(data.feeds)
        .map(
          ([k, f]) =>
            `<div class="feed-row"><strong>${esc(names[k] || k)}<span class="${f.stale || f.error ? "status-warn" : "status-ok"}">${f.error ? "Falha na coleta" : f.stale ? "Desatualizada" : "Atualizada"}</span></strong><span class="muted">Última coleta válida: ${date(f.success)}${f.error ? " · catálogo anterior preservado" : ""}</span></div>`,
        )
        .join("")
    : '<p class="muted">Ainda não há fontes coletadas. Execute a atualização do catálogo e tente novamente.</p>';
}
async function load({ quiet = false, details = false } = {}) {
  const priorAlerts = new Set(data.alerts || []);
  const current = ++request;
  aborter?.abort();
  aborter = new AbortController();
  try {
    const res = await fetch("/api/radar", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(prefs),
      signal: aborter.signal,
    });
    if (!res.ok) throw Error(`O radar respondeu ${res.status}.`);
    const next = await res.json();
    if (current !== request) return;
    data = next;
    let migrated = false;
    for (const [oldId, newId] of Object.entries(data.aliases || {})) {
      for (const k of ["saved", "hidden", "owned"])
        if (prefs[k].includes(oldId)) {
          prefs[k] = [
            ...new Set(prefs[k].map((id) => (id === oldId ? newId : id))),
          ];
          migrated = true;
        }
      if (Object.hasOwn(prefs.targets, oldId)) {
        prefs.targets[newId] ??= prefs.targets[oldId];
        delete prefs.targets[oldId];
        migrated = true;
      }
      if (selected === oldId) selected = newId;
    }
    if (migrated) {
      persist();
      return load({ quiet, details });
    }
    const oldStore = $("#store").value;
    const oldTag = $("#tag").value;
    $("#tag").innerHTML =
      '<option value="">Todas as categorias</option>' +
      [
        ...new Set([
          ...data.items.flatMap((x) => x.tags || []),
          ...(oldTag ? [oldTag] : []),
        ]),
      ]
        .sort((a, b) => a.localeCompare(b, "pt-BR"))
        .map((t) => `<option value="${esc(t)}">${esc(t)}</option>`)
        .join("");
    $("#tag").value = oldTag;
    $("#store").innerHTML =
      '<option value="">Todas as lojas</option>' +
      [
        ...new Set([
          ...data.items.map((x) => x.store),
          ...(oldStore ? [oldStore] : []),
        ]),
      ]
        .sort()
        .map((x) => `<option value="${esc(x)}">${esc(x)}</option>`)
        .join("");
    $("#store").value = oldStore;
    updateStoreLabel();
    $("#subtitle").textContent =
      `${data.demo ? "Preços de exemplo" : "Preços em reais"} · Brasil${Object.values(data.feeds).some((x) => x.stale || x.error) ? " · Há fontes indisponíveis" : ""}`;
    $("#gamepass").checked = prefs.gamepass;
    feeds();
    renderTools();
    renderList(!quiet);
    if (details && selected) showDetail(selected, false);
    const freshAlerts = data.alerts.filter((id) => !priorAlerts.has(id));
    if (freshAlerts.length)
      toast(
        `${freshAlerts.length} ${freshAlerts.length === 1 ? "oferta da sua lista atingiu o alvo ou está grátis" : "ofertas da sua lista atingiram o alvo ou estão grátis"}. Confira em Minha lista.`,
      );
  } catch (err) {
    if (err.name === "AbortError") return;
    $("#subtitle").textContent =
      "Não foi possível atualizar · seus filtros e listas foram preservados";
    if (!data.items.length)
      $("#results").innerHTML =
        `<div class="error-box"><p>${esc(err.message)} Confira se o serviço está em execução.</p><div class="detail-actions"><button id="retry">Atualizar radar</button><button data-diagnosis>Ver diagnóstico das fontes</button></div></div>`;
    else if (!quiet)
      toast("Falha ao atualizar o radar. Exibindo a última consulta.");
  }
}
function detailHTML(x) {
  const url = safeURL(x.url),
    canBuy =
      ["buy", "claim", "wait", "watch"].includes(x.verdict) &&
      !x.stale &&
      x.price !== null &&
      x.kind !== "upcoming";
  return `${cover(x, true)}<h2>${esc(x.title)}</h2><div class="detail-meta">${storeHTML(x)}${x.tags?.length ? `<span>│</span>${x.tags.map(esc).join(" · ")}` : ""}</div><div class="detail-price">${prices(x)}</div><div class="decision"><strong>Nossa avaliação: ${esc(x.label)}.</strong> ${esc(x.reasons?.[0] || "Consulte a disponibilidade diretamente na loja.")}</div>${x.stale ? '<p class="status-warn small">Dados desatualizados. O preço e a disponibilidade precisam ser confirmados na loja.</p>' : ""}${data.demo ? '<p class="muted small">Demonstração: preços e histórico ilustrativos, sem valor de cotação.</p>' : ""}<div class="history"><h3>Histórico de preço</h3><div data-history="${esc(x.id)}"><p class="muted">Carregando as observações…</p></div></div><div class="detail-actions">${url ? `<a class="button ${canBuy ? "primary" : ""}" href="${esc(url)}" target="_blank" rel="noopener noreferrer">Ver ${x.kind === "campaign" ? "campanha" : "na " + esc(x.store)} ↗</a>` : '<span class="muted">Link da oferta indisponível</span>'}<button data-save="${esc(x.id)}" aria-pressed="${x.saved}">${x.saved ? "✓ Na sua lista" : "＋ Salvar na lista"}</button></div><form class="target-form" data-target="${esc(x.id)}"><label>Alertar até (R$)<input aria-label="Preço-alvo em reais para ${esc(x.title)}" type="number" name="target" step="0.01" min="0" max="1000000" value="${esc(targetDrafts.has(x.id) ? targetDrafts.get(x.id) : x.target === null || x.target === undefined ? "" : (x.target / 100).toFixed(2))}" placeholder="Ex.: 20,00" required></label><button>Criar alerta</button></form>${x.target !== null && x.target !== undefined ? `<div class="stat-line"><span>${x.target_met ? "✓ Meta atingida" : "Meta ativa"}: ${money(x.target)}</span><button class="verdict" data-remove-target="${esc(x.id)}">Remover alerta</button></div>` : ""}<section class="detail-more"><h3>Por que essa recomendação?</h3><div class="stat-line"><span>Nota da oportunidade</span><strong>${x.score}/100 · confiança ${esc(x.confidence?.toLowerCase())}</strong></div><ul>${(x.reasons || []).map((t) => `<li>${esc(t)}</li>`).join("")}</ul><div class="stat-line"><span>Menor pago observado · 365 dias</span><strong>${x.low === null || x.low === undefined ? "Datas insuficientes" : money(x.low)}</strong></div><div class="stat-line"><span>Menor registro da coleta completa</span><strong>${money(x.observed_low)}</strong></div><div class="stat-line"><span>Mínima histórica externa</span><strong>${x.external_low === null || x.external_low === undefined ? "Não disponível" : money(x.external_low)}</strong></div><p class="history-note">Observações locais não são o histórico completo da loja. A mínima externa, quando disponível, é uma referência separada para esta edição e região.</p>${alternativesHTML(x)}<div class="detail-actions"><button data-owned="${esc(x.id)}" aria-pressed="${x.owned}">${x.owned ? "✓ Já tenho · desfazer" : "Marcar como possuído"}</button><button data-hide="${esc(x.id)}">${x.hidden ? "Mostrar no radar" : "Ocultar oferta"}</button></div></section>`;
}
function alternativesHTML(x) {
  const alts = data.items.filter((z) => x.alternatives?.includes(z.id));
  return alts.length
    ? `<h3>Compare em outras lojas</h3><p class="history-note">Os nomes foram agrupados por título e edição informada. Confirme edição, conteúdo e DRM na loja antes de comprar.</p>${alts.map((z) => `<div class="stat-line"><button class="verdict" data-inspect="${esc(z.id)}">${esc(z.store)} ↗</button><strong>${money(z.price)}${z.stale ? " · desatualizado" : ""}</strong></div>`).join("")}`
    : "";
}
async function showDetail(id, openMobile = true) {
  const x = data.items.find((x) => x.id === id);
  if (!x) return;
  selected = id;
  const mobile = mobileLayout.matches,
    root = mobile ? $("#mobile-detail-body") : $("#detail");
  const focused = focusSnapshot(root);
  root.innerHTML = detailHTML(x);
  wireImages(root);
  restoreFocus(focused, root);
  if (mobile && openMobile && !$("#mobile-detail").open) {
    $("#mobile-detail").showModal();
    $("#mobile-detail .dialog-close").focus();
  }
  move(root, "detail");
  $$(".game-row").forEach((el) =>
    el.classList.toggle("selected", el.dataset.id === id),
  );
  const n = ++historyRequest;
  try {
    const res = await fetch("/api/history/" + encodeURIComponent(id));
    if (n !== historyRequest) return;
    if (!res.ok) throw Error();
    const h = await res.json();
    renderHistory(root, h, x);
  } catch {
    if (n === historyRequest) {
      const holder = $("[data-history]", root);
      if (holder)
        holder.innerHTML =
          '<p class="history-note">Ainda não há série de preços para esta oferta. A cotação atual continua disponível acima.</p>';
    }
  }
}
function renderHistory(root, h, x) {
  const holder = $("[data-history]", root);
  if (!holder) return;
  const segments = historySegments(h.points || []);
  const points = segments.flat();
  const gapNote =
    segments.length > 1
      ? "Há intervalos acima de 30 dias sem observações; o gráfico não conecta esses períodos."
      : "";
  if (!points.length) {
    holder.innerHTML =
      '<p class="history-note">Ainda não há observações suficientes para desenhar uma série.</p>';
    return;
  }
  holder.innerHTML = `<canvas height="205" role="img" aria-label="Histórico observado de ${esc(x.title)}, ${points.length} observações. ${esc(gapNote)} A tabela abaixo contém os valores exatos."></canvas><p class="history-note">${h.demo ? "Série de exemplo" : "Série observada completa"} · ${points.length === 1 ? "Primeira observação" : points.length + " leituras · menor valor da série exibida"}: ${money(Math.min(...points.map((p) => p.price)))}. ${points.length < 2 ? "Uma única leitura não permite inferir tendência." : ""} ${esc(gapNote)} ${points.some((p) => p.precision === "day" || /^\d{4}-\d{2}-\d{2}$/.test(p.at)) ? "Leituras diárias têm data UTC e não informam horário." : ""}</p><details><summary>Consultar valores e datas em tabela</summary><table class="history-table"><thead><tr><th>Data da observação</th><th>Preço</th></tr></thead><tbody>${points.map((p) => `<tr><td>${historyDate(p)}</td><td>${money(p.price)}</td></tr>`).join("")}</tbody></table></details>`;
  draw($("canvas", holder), points);
}
function draw(canvas, points) {
  const box = canvas.getBoundingClientRect(),
    w = Math.max(box.width, 280),
    h = 205,
    dpr = devicePixelRatio || 1;
  canvas.width = w * dpr;
  canvas.height = h * dpr;
  const c = canvas.getContext("2d");
  c.scale(dpr, dpr);
  const max = Math.max(...points.map((p) => p.price)) * 1.14 || 100,
    lo = 51,
    top = 15,
    bottom = 173,
    right = w - 15;
  const times = points.map((p) => Date.parse(p.at)),
    start = Math.min(...times),
    end = Math.max(...times),
    xx = (i) => lo + ((times[i] - start) / (end - start || 1)) * (right - lo),
    yy = (n) => bottom - (n / max) * (bottom - top);
  c.font = "11px Arial";
  c.fillStyle = "#b7bac3";
  c.strokeStyle = "#4b545c";
  c.setLineDash([2, 4]);
  for (let n = 0; n <= 4; n++) {
    const v = (max * n) / 4,
      y = yy(v);
    c.beginPath();
    c.moveTo(lo, y);
    c.lineTo(right, y);
    c.stroke();
    c.fillText(
      (v / 100).toLocaleString("pt-BR", { maximumFractionDigits: 0 }),
      5,
      y + 4,
    );
  }
  c.setLineDash([]);
  c.strokeStyle = "#8fe8cf";
  c.lineWidth = 2.5;
  const pointIndex = new Map(points.map((p, i) => [p, i]));
  for (const segment of historySegments(points)) {
    const first = pointIndex.get(segment[0]),
      last = pointIndex.get(segment.at(-1));
    c.beginPath();
    segment.forEach((p, index) => {
      const i = pointIndex.get(p);
      if (!index) c.moveTo(xx(i), yy(p.price));
      else {
        c.lineTo(xx(i), yy(segment[index - 1].price));
        c.lineTo(xx(i), yy(p.price));
      }
    });
    c.stroke();
    c.lineTo(xx(last), bottom);
    c.lineTo(xx(first), bottom);
    c.closePath();
    c.fillStyle = "#8fe8cf14";
    c.fill();
    for (const p of [
      segment[0],
      ...(segment.length > 1 ? [segment.at(-1)] : []),
    ]) {
      const i = pointIndex.get(p);
      c.beginPath();
      c.arc(xx(i), yy(p.price), 3, 0, Math.PI * 2);
      c.fillStyle = "#8fe8cf";
      c.fill();
    }
  }
  // Full short dates disambiguate year boundaries and long gaps; skip crowded ticks.
  const labelAt = (i) => historyDate(points[i], { axis: true });
  const lastLabel = labelAt(points.length - 1),
    lastLeft = right - c.measureText(lastLabel).width;
  let previousRight = -Infinity;
  points.forEach((p, i) => {
    const last = i === points.length - 1;
    if (i !== 0 && !last && i % Math.ceil(points.length / 4)) return;
    const label = labelAt(i),
      width = c.measureText(label).width,
      left = last ? Math.max(lo, lastLeft) : Math.max(lo, xx(i) - width / 2);
    if (
      (!last && points.length > 1 && left + width + 8 > lastLeft) ||
      left < previousRight + 8
    )
      return;
    c.fillStyle = "#b7bac3";
    c.fillText(label, left, 195);
    previousRight = left + width;
  });
  c.fillStyle = "#8fe8cf";
  c.beginPath();
  c.arc(xx(points.length - 1), yy(points.at(-1).price), 4, 0, Math.PI * 2);
  c.fill();
  c.fillStyle = "#b7bac3";
  c.fillText("R$", 5, 10);
}
function toggleIn(key, id) {
  prefs[key] = prefs[key].includes(id)
    ? prefs[key].filter((x) => x !== id)
    : [...prefs[key], id];
  persist();
  load({ quiet: true, details: true });
}
function openSettings() {
  feeds();
  $("#settings").showModal();
  move($("#settings"), "detail");
}
function switchView(next) {
  view = next;
  renderLimit = 120;
  renderTools();
  renderList();
  $("#mobile-detail").close();
  window.scrollTo({ top: 0, behavior: "instant" });
}
document.addEventListener("click", (e) => {
  const el = e.target.closest("button,[data-view]");
  if (!el) return;
  if (el.dataset.view) {
    e.preventDefault();
    switchView(el.dataset.view);
    return;
  }
  if (el.dataset.inspect) {
    showDetail(el.dataset.inspect);
    return;
  }
  if (el.dataset.close) {
    $("#" + el.dataset.close).close();
    return;
  }
  if (el.dataset.save) {
    const id = el.dataset.save;
    if (prefs.saved.includes(id) || Object.hasOwn(prefs.targets, id)) {
      prefs.saved = prefs.saved.filter((x) => x !== id);
      delete prefs.targets[id];
      targetDrafts.delete(id);
      toast("Jogo removido da lista e alerta desativado.");
    } else {
      prefs.saved.push(id);
      toast("Jogo salvo na sua lista.");
    }
    persist();
    load({ quiet: true, details: true });
    return;
  }
  if (el.dataset.owned) {
    toggleIn("owned", el.dataset.owned);
    toast("Biblioteca atualizada.");
    return;
  }
  if (el.dataset.hide) {
    toggleIn("hidden", el.dataset.hide);
    toast("Visibilidade da oferta atualizada.");
    return;
  }
  if (el.dataset.removeTarget) {
    delete prefs.targets[el.dataset.removeTarget];
    targetDrafts.delete(el.dataset.removeTarget);
    persist();
    load({ quiet: true, details: true });
    toast("Alerta removido.");
    return;
  }
  if (el.id === "settings-open" || el.hasAttribute("data-diagnosis"))
    openSettings();
  if (el.id === "retry" || el.id === "refresh") load({ details: true });
  if (el.id === "load-more") {
    renderLimit += 120;
    renderList(false);
    $("#load-more")?.focus({ preventScroll: true });
  }
  if (el.id === "clear-filters") {
    $("#search").value = "";
    $("#store").value = "";
    $("#max-price").value = "";
    $("#kind").value = "";
    $("#tag").value = "";
    $("#min-discount").value = "0";
    $("#gems").checked = false;
    $("#near-low").checked = false;
    renderList();
  }
  if (el.id === "filter-toggle") {
    const panel = $("#filters");
    filtersOpen = !filtersOpen;
    panel.hidden = !filtersOpen;
    el.setAttribute("aria-expanded", String(!panel.hidden));
    if (!panel.hidden) move(panel);
  }
  if (el.id === "export") {
    const blob = new Blob([JSON.stringify(prefs, null, 2)], {
        type: "application/json",
      }),
      url = URL.createObjectURL(blob),
      a = document.createElement("a");
    a.href = url;
    a.download = "gamepromoranker-listas.json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
    toast("Perfil exportado.");
  }
});
document.addEventListener("input", (e) => {
  const input = e.target;
  if (input.matches('[data-target] input[name="target"]'))
    targetDrafts.set(
      input.closest("[data-target]").dataset.target,
      input.value,
    );
});
document.addEventListener("submit", (e) => {
  const form = e.target;
  if (form.matches("[data-target]")) {
    e.preventDefault();
    const value = Math.round(Number(form.elements.target.value) * 100);
    if (!Number.isInteger(value) || value < 0 || value > 100000000) return;
    const id = form.dataset.target;
    prefs.targets[id] = value;
    targetDrafts.delete(id);
    if (!prefs.saved.includes(id)) prefs.saved.push(id);
    persist();
    load({ quiet: true, details: true });
    toast(
      `Alerta criado até ${money(value)}. Você verá os avisos ao abrir ou atualizar o radar.`,
    );
  }
  if (form.id === "budget-form") {
    e.preventDefault();
    prefs.budget = Math.round(Number(form.elements.budget.value) * 100);
    persist();
    load({ quiet: true });
    toast("Cesta recalculada com o novo orçamento.");
  }
});
$("#search").addEventListener("input", () => {
  renderLimit = 120;
  if (view === "basket" || view === "agenda") {
    view = "radar";
    renderTools();
  }
  renderList();
});
for (const id of [
  "store",
  "max-price",
  "kind",
  "sort",
  "owned-show",
  "hidden-show",
  "tag",
  "min-discount",
  "gems",
  "near-low",
])
  $("#" + id).addEventListener("change", () => {
    renderLimit = 120;
    renderList();
  });
$("#gamepass").addEventListener("change", (e) => {
  prefs.gamepass = e.target.checked;
  persist();
  load({ quiet: true, details: true });
  toast("Preferência de assinatura atualizada.");
});
$("#import").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  try {
    if (file.size > 5_000_000)
      throw Error("O arquivo excede o limite de 5 MB.");
    const raw = JSON.parse((await file.text()).replace(/^\uFEFF/, ""));
    prefs = mergeProfile(prefs, raw);
    persist();
    load({ quiet: true, details: true });
    toast("Listas importadas e combinadas com seu perfil.");
  } catch (err) {
    toast("Não foi possível importar: " + err.message);
  }
  e.target.value = "";
});
let lastFocus;
$$("dialog").forEach((d) => {
  d.addEventListener("close", () => {
    animations.get(d)?.revert();
    if (lastFocus?.isConnected) lastFocus.focus();
    else
      document
        .querySelector(".mobile-nav .active,.desktop-nav .active")
        ?.focus();
  });
  d.addEventListener("click", (e) => {
    if (e.target === d) {
      const r = d.getBoundingClientRect();
      if (
        e.clientX < r.left ||
        e.clientX > r.right ||
        e.clientY < r.top ||
        e.clientY > r.bottom
      )
        d.close();
    }
  });
});
document.addEventListener(
  "click",
  (e) => {
    if (e.target.closest("[data-inspect],#settings-open"))
      lastFocus = e.target.closest("button");
  },
  { capture: true },
);
mobileLayout.addEventListener("change", () => {
  updateStoreLabel();
  if (!mobileLayout.matches && $("#mobile-detail").open)
    $("#mobile-detail").close();
  if (selected) showDetail(selected, false);
});
const poller = setInterval(() => {
  if (
    !document.hidden &&
    !$("dialog[open]") &&
    !["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement?.tagName)
  )
    load({ quiet: true, details: true });
}, 120000);
updateStoreLabel();
load();
