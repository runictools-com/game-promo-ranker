import test from "node:test";
import assert from "node:assert/strict";
import {
  defaultPrefs,
  validate,
  mergeProfile,
  filterItems,
  visibleSelection,
  agendaDates,
  agendaItems,
  catalogState,
} from "./web/logic.mjs";
const now = Date.parse("2026-12-27T12:00:00Z");
const items = [
  {
    id: "steam:1",
    title: "Ação um",
    price: 15000,
    rank: 1,
    tags: ["Ação"],
    reviews: 200,
    wilson: 90,
    discount: 75,
    near_low: true,
  },
  {
    id: "gamepass:2",
    title: "Jogo dois",
    kind: "subscription",
    price: null,
    rank: 2,
    tags: [],
    reviews: 10000,
    wilson: 98,
  },
  {
    id: "steam:3",
    title: "Jogo três",
    price: 5000,
    rank: 3,
    tags: ["Ação"],
    reviews: 400,
    wilson: 84,
    discount: 50,
    near_low: false,
  },
];
test("perfil valida centavos, deduplica e descarta campos externos", () =>
  assert.deepEqual(
    validate({
      saved: ["steam:1", "steam:1"],
      cookies: "não importar",
      targets: { "steam:1": 1999 },
    }),
    { ...defaultPrefs(), saved: ["steam:1"], targets: { "steam:1": 1999 } },
  ));
test("perfil rejeita tipos, limites e identificadores inválidos", () => {
  for (const input of [
    { saved: ["<script>"] },
    { saved: "steam:1" },
    { targets: [] },
    { targets: { "steam:1": -1 } },
    { budget: 1.1 },
    { budget: 100000001 },
    { gamepass: "true" },
  ])
    assert.throws(() => validate(input));
});
test("favoritos antigos e ssr_favs são reconhecidos", () => {
  assert.deepEqual(validate([1145360]).saved, ["steam:1145360"]);
  assert.deepEqual(validate({ ssr_favs: "[367520]" }).saved, ["steam:367520"]);
});
test("importar apenas favoritos preserva orçamento e assinatura", () => {
  const current = {
    ...defaultPrefs(),
    saved: ["steam:2"],
    budget: 3333,
    gamepass: true,
  };
  for (const input of [
    [1],
    { saved: ["steam:1"] },
    { appids: [1] },
    { ssr_favs: "[1]" },
  ]) {
    const next = mergeProfile(current, input);
    assert.equal(next.budget, 3333);
    assert.equal(next.gamepass, true);
    assert.deepEqual(next.saved, ["steam:2", "steam:1"]);
  }
});
test("importação permite alterar preferências explicitamente fornecidas", () => {
  const next = mergeProfile(
    { ...defaultPrefs(), gamepass: true, budget: 3333 },
    { gamepass: false, budget: 5000 },
  );
  assert.equal(next.gamepass, false);
  assert.equal(next.budget, 5000);
});
test("falha de importação não modifica o perfil original", () => {
  const current = { ...defaultPrefs(), saved: ["steam:2"] },
    before = structuredClone(current);
  assert.throws(() => mergeProfile(current, { targets: { "steam:2": -2 } }));
  assert.deepEqual(current, before);
});
test("preço máximo mantém assinatura e oferta futura", () => {
  const future = {
    id: "epic:1:upcoming",
    title: "Brinde futuro",
    kind: "upcoming",
    price: null,
    rank: 4,
  };
  assert.deepEqual(
    filterItems([...items, future], { max: "10000" }).map((x) => x.id),
    ["gamepass:2", "steam:3", "epic:1:upcoming"],
  );
});
test("cesta não herda busca, preço, tag, posse ou filtros do radar", () =>
  assert.deepEqual(
    filterItems(
      items,
      { search: "inexistente", max: "1", tag: "outra", gems: true },
      "basket",
      { ids: ["steam:1"] },
    ).map((x) => x.id),
    ["steam:1"],
  ));
test("pérolas, tag, desconto e proximidade usam critérios reais", () => {
  assert.deepEqual(
    filterItems(items, { gems: true }).map((x) => x.id),
    ["steam:1"],
  );
  assert.equal(filterItems(items, { tag: "Ação" }).length, 2);
  assert.equal(filterItems(items, { discount: "75" }).length, 1);
  assert.equal(filterItems(items, { near: true }).length, 1);
  assert.deepEqual(
    filterItems(items, { search: "acao" }).map((x) => x.id),
    ["steam:1"],
  );
});
test("seleção segue as ofertas visíveis e limpa quando não há resultado", () => {
  assert.equal(visibleSelection("steam:1", [items[2]]), "steam:3");
  assert.equal(visibleSelection("steam:3", [items[2], items[0]]), "steam:3");
  assert.equal(visibleSelection("steam:1", []), null);
});
test("brinde ativo mostra prazo antes do início, sem apagar nenhuma data", () => {
  const rows = agendaDates(
    {
      kind: "free",
      starts_at: "2026-12-20T12:00:00Z",
      ends_at: "2026-12-28T12:00:00Z",
    },
    now,
  );
  assert.deepEqual(
    rows.map((x) => x.label),
    ["Resgate até", "Começou"],
  );
  assert.equal(rows.length, 2);
});
test("campanha ativa prioriza término e evento futuro mostra início e fim", () => {
  assert.deepEqual(
    agendaDates(
      {
        kind: "campaign",
        starts_at: "2026-12-20T12:00:00Z",
        ends_at: "2026-12-28T12:00:00Z",
      },
      now,
    ).map((x) => x.label),
    ["Campanha até", "Começou"],
  );
  assert.deepEqual(
    agendaDates(
      {
        kind: "upcoming",
        starts_at: "2026-12-29T12:00:00Z",
        ends_at: "2027-01-02T12:00:00Z",
      },
      now,
    ).map((x) => x.label),
    ["Começa", "Resgate até"],
  );
});
test("lançamento recebe rótulo próprio", () =>
  assert.deepEqual(
    agendaDates({ kind: "release", starts_at: "2027-01-01T12:00:00Z" }, now),
    [{ label: "Lançamento", at: "2027-01-01T12:00:00Z" }],
  ));
test("agenda ordena prazo ativo mais próximo antes de futuro e encerrado", () => {
  const rows = [
    { id: "old", title: "Antigo", ends_at: "2026-12-01T00:00:00Z" },
    { id: "future", title: "Futuro", starts_at: "2026-12-29T00:00:00Z" },
    { id: "later", title: "Prazo distante", ends_at: "2026-12-30T00:00:00Z" },
    { id: "soon", title: "Prazo próximo", ends_at: "2026-12-28T00:00:00Z" },
    {
      id: "hidden",
      title: "Oculto",
      hidden: true,
      ends_at: "2026-12-27T13:00:00Z",
    },
  ];
  assert.deepEqual(
    agendaItems(rows, now).map((x) => x.id),
    ["soon", "later", "future", "old"],
  );
});
test("diagnóstico distingue base vazia, falha e catálogo disponível", () => {
  assert.equal(catalogState({ items: [], feeds: {} }), "empty");
  assert.equal(
    catalogState({ items: [], feeds: { steam: { error: "falhou" } } }),
    "failed",
  );
  assert.equal(
    catalogState({ items: [], feeds: { steam: { stale: true } } }),
    "failed",
  );
  assert.equal(
    catalogState({ items, feeds: { steam: { error: "falhou" } } }),
    "ready",
  );
});
