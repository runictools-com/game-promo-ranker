export const defaultPrefs = () => ({
  saved: [],
  owned: [],
  hidden: [],
  targets: {},
  budget: 10000,
  gamepass: false,
});
export function validate(raw) {
  if (Array.isArray(raw)) raw = { saved: raw.map((x) => `steam:${x}`) };
  if (!raw || typeof raw !== "object")
    throw Error("O arquivo precisa conter um perfil JSON.");
  if (raw.ssr_favs || raw.appids) {
    let arr = raw.ssr_favs ?? raw.appids;
    if (typeof arr === "string") arr = JSON.parse(arr);
    if (!Array.isArray(arr)) throw Error("Lista de favoritos inválida.");
    raw = { ...raw, saved: arr.map((x) => `steam:${x}`) };
  }
  const out = defaultPrefs(),
    sku = /^[a-z0-9_-]+:[a-zA-Z0-9_.:-]{1,160}$/;
  for (const k of ["saved", "owned", "hidden"]) {
    if (raw[k] !== undefined) {
      if (
        !Array.isArray(raw[k]) ||
        raw[k].length > (k === "owned" ? 30000 : 10000) ||
        raw[k].some((x) => typeof x !== "string" || !sku.test(x))
      )
        throw Error(`A lista ${k} contém identificadores inválidos.`);
      out[k] = [...new Set(raw[k])];
    }
  }
  if (raw.targets !== undefined) {
    if (
      !raw.targets ||
      Array.isArray(raw.targets) ||
      typeof raw.targets !== "object" ||
      Object.keys(raw.targets).length > 5000
    )
      throw Error("Metas de preço inválidas.");
    for (const [id, n] of Object.entries(raw.targets)) {
      if (!sku.test(id) || !Number.isInteger(n) || n < 0 || n > 100000000)
        throw Error("Uma meta de preço é inválida.");
      out.targets[id] = n;
    }
  }
  if (raw.budget !== undefined) {
    if (
      !Number.isInteger(raw.budget) ||
      raw.budget < 0 ||
      raw.budget > 100000000
    )
      throw Error("Orçamento inválido.");
    out.budget = raw.budget;
  }
  if (raw.gamepass !== undefined) {
    if (typeof raw.gamepass !== "boolean")
      throw Error("Preferência de Game Pass inválida.");
    out.gamepass = raw.gamepass;
  }
  return out;
}

export function mergeProfile(current, raw) {
  const imported = validate(raw);
  const input =
    !Array.isArray(raw) && raw && typeof raw === "object" ? raw : {};
  return validate({
    ...current,
    saved: [...new Set([...current.saved, ...imported.saved])],
    owned: [...new Set([...current.owned, ...imported.owned])],
    hidden: [...new Set([...current.hidden, ...imported.hidden])],
    targets: { ...current.targets, ...imported.targets },
    budget: Object.hasOwn(input, "budget") ? imported.budget : current.budget,
    gamepass: Object.hasOwn(input, "gamepass")
      ? imported.gamepass
      : current.gamepass,
  });
}
export function filterItems(items, f = {}, view = "radar", basket = {}) {
  const normal = (s) =>
    String(s || "")
      .normalize("NFD")
      .replace(/\p{Diacritic}/gu, "")
      .toLowerCase();
  const q = normal(f.search);
  let rows =
    view === "basket"
      ? items.filter((x) => basket.ids?.includes(x.id))
      : items.filter(
          (x) =>
            (!q || normal(x.title).includes(q)) &&
            (!f.store || x.store === f.store) &&
            (!f.max ||
              ["subscription", "upcoming"].includes(x.kind) ||
              x.price == null ||
              x.price <= Number(f.max)) &&
            (!f.kind || x.kind === f.kind) &&
            (f.owned || !x.owned) &&
            (f.hidden || !x.hidden) &&
            (!f.tag || x.tags?.includes(f.tag)) &&
            (!Number(f.discount) || (x.discount ?? 0) >= Number(f.discount)) &&
            (!f.gems ||
              (x.reviews >= 100 && x.reviews <= 4999 && x.wilson >= 85)) &&
            (!f.near || x.near_low),
        );
  if (view === "saved") rows = rows.filter((x) => x.saved);
  return rows.sort((a, b) =>
    f.sort === "price"
      ? (a.price ?? Infinity) - (b.price ?? Infinity)
      : f.sort === "discount"
        ? (b.discount ?? 0) - (a.discount ?? 0)
        : f.sort === "title"
          ? a.title.localeCompare(b.title, "pt-BR")
          : a.rank - b.rank,
  );
}
export function visibleSelection(current, rows) {
  return rows.some((x) => x.id === current) ? current : (rows[0]?.id ?? null);
}
export function agendaDates(item, now = Date.now()) {
  const valid = (s) => s && Number.isFinite(Date.parse(s));
  const start = valid(item.starts_at) ? item.starts_at : null,
    end = valid(item.ends_at) ? item.ends_at : null;
  const launch = valid(item.release_at)
    ? item.release_at
    : item.kind === "release"
      ? start
      : null;
  const finish = end
    ? {
        label:
          item.kind === "free" || item.kind === "upcoming"
            ? "Resgate até"
            : item.kind === "campaign"
              ? "Campanha até"
              : "Termina",
        at: end,
      }
    : null;
  const begin = launch
    ? { label: "Lançamento", at: launch }
    : start
      ? { label: Date.parse(start) <= now ? "Começou" : "Começa", at: start }
      : null;
  return (
    finish && (!start || Date.parse(start) <= now) && Date.parse(end) > now
      ? [finish, begin]
      : [begin, finish]
  ).filter(Boolean);
}
export function agendaItems(items, now = Date.now()) {
  const priority = (x) => {
    const start = Date.parse(x.release_at || x.starts_at),
      end = Date.parse(x.ends_at);
    if (
      Number.isFinite(end) &&
      end > now &&
      (!Number.isFinite(start) || start <= now)
    )
      return [0, end];
    if (Number.isFinite(start) && start > now) return [1, start];
    if (Number.isFinite(end)) return [2, -end];
    return [3, -start];
  };
  return items
    .filter((x) => !x.hidden && agendaDates(x, now).length)
    .sort((a, b) => {
      const x = priority(a),
        y = priority(b);
      return (
        x[0] - y[0] || x[1] - y[1] || a.title.localeCompare(b.title, "pt-BR")
      );
    });
}
export function catalogState(data) {
  if (data.items.length) return "ready";
  return Object.values(data.feeds || {}).some((f) => f.error || f.stale)
    ? "failed"
    : "empty";
}

// Daily legacy readings represent a UTC calendar date, not an instant with a known hour.
export function historyDate(point, { axis = false, timeZone } = {}) {
  const daily = /^\d{4}-\d{2}-\d{2}$/.test(point.at);
  const options = axis
    ? { day: "2-digit", month: "2-digit", year: "2-digit" }
    : { dateStyle: "short", ...(!daily ? { timeStyle: "short" } : {}) };
  if (daily) options.timeZone = "UTC";
  else if (timeZone) options.timeZone = timeZone;
  return new Date(point.at).toLocaleString("pt-BR", options);
}
export function historySegments(points, gapDays = 30) {
  const ordered = points
    .filter(
      (p) => Number.isFinite(p.price) && Number.isFinite(Date.parse(p.at)),
    )
    .sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
  const segments = [];
  for (const p of ordered) {
    const previous = segments.at(-1)?.at(-1);
    if (
      !previous ||
      Date.parse(p.at) - Date.parse(previous.at) > gapDays * 86400000
    )
      segments.push([]);
    segments.at(-1).push(p);
  }
  return segments;
}
