// The site's data rules: database rows into characters, and the character of the week's scoring.
// Kept apart from app.js so tests/test_site_data.mjs can run them in Node.
(function (root) {
  const localKey = t => { const d = new Date(t * 1000); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`; };

  // Database rows into the site's sources: own uploads, friends' relay copies, observations and Blizzard API rows.
  function mergeRows(rows) {
  const src = { chars: {}, days: {}, obs: {}, players: {}, api: {}, crests: {}, journal: null };
  const relays = {};
  let updated = 0;
  for (const r of rows) {
    const data = r.data && typeof r.data === "object" ? r.data : {};
    const id = "c-" + r.char_key;
    if (r.kind === "char") {
      const { days, ...rest } = data;
      src.chars[id] = { ...rest, key: r.char_key, deaths: Array.isArray(rest.deaths) ? rest.deaths : [], notable: Array.isArray(rest.notable) ? rest.notable : [] };
      src.days[id] = { char: id, days: days && typeof days === "object" ? days : {} };
    } else if (r.kind === "relay") {
      // a copy of someone's stats, received in game by another player. Copies are merged below, newest on top.
      // A copy can't be newer than its upload, so a made-up lastSeen far in the future doesn't win.
      const seen = Math.min(Number(data.lastSeen) || 0, (Date.parse(r.updated_at) || 0) / 1000);
      (relays[r.char_key] ||= []).push({ data, seen });
    } else if (r.kind === "obs") {
      src.obs[r.id] = { ...data, char: id, key: r.char_key, deaths: Array.isArray(data.deaths) ? data.deaths : [] };
    } else if (r.kind === "api" && !data.missing) {
      // level, gear and guild from Blizzard's API; plus guild crests and the dungeon journal (art and boss portraits)
      if (String(r.id).startsWith("g:")) src.crests[`${data.realm}|${data.guild}`.toLowerCase()] = data;
      else if (r.id === "j:journal") src.journal = data;
      else src.api[id] = data;
    }
    updated = Math.max(updated, Date.parse(r.updated_at) || 0);
  }
  // Copies only fill in characters that haven't uploaded their own stats. Each friend's copy may hold only the
  // days they happened to receive (a fresh install starts at today), so all copies are merged: the newest
  // copy's profile and days win, older copies fill the days it lacks, and deaths and notables are combined.
  for (const [key, list] of Object.entries(relays)) {
    const id = "c-" + key;
    if (src.chars[id]) { fillFromCopies(src.chars[id], src.days[id].days, list); continue; }
    list.sort((a, b) => a.seen - b.seen || Object.keys(a.data.days || {}).length - Object.keys(b.data.days || {}).length);
    const { days, ...rest } = list[list.length - 1].data;
    const all = f => { const seen = new Set(); return list.flatMap(c => Array.isArray(c.data[f]) ? c.data[f] : [])
      .filter(e => { const k = e && `${e.t}|${e.by || e.item || e.cause || e.boss || e.inst || ""}`; return k && !seen.has(k) && seen.add(k); })
      .sort((a, b) => (a.t || 0) - (b.t || 0)); };
    src.chars[id] = { ...rest, key, relay: true, deaths: all("deaths"), notable: all("notable") };
    src.days[id] = { char: id, days: Object.assign({}, ...list.map(c => c.data.days && typeof c.data.days === "object" ? c.data.days : {})) };
  }
    return { src, updated };
  }

  // A character who uploaded before, then logged off without uploading tonight (PC shut down right away): friends
  // who were in the group carry fresher copies. Those fill in only what came after the character's own upload: days
  // from its last day on, where the copy has played longer, and runs, fights, deaths and drops newer than the upload.
  // The character's next own upload replaces all of it, so a copy can never rewrite older history.
  function fillFromCopies(ch, days, list) {
    const own = Number(ch.lastSeen) || 0, fresh = list.filter(c => c.seen > own);
    if (!fresh.length) return;
    const last = Object.keys(days).sort().pop() || "";
    for (const c of fresh.sort((a, b) => a.seen - b.seen)) {
      for (const [k, d] of Object.entries(c.data.days && typeof c.data.days === "object" ? c.data.days : {}))
        if (k >= last && d && typeof d === "object" && (+d.played || 0) > (+(days[k] && days[k].played) || 0)) days[k] = d;
      for (const f of ["runs", "fights", "deaths", "notable"]) {
        const mine = Array.isArray(ch[f]) ? ch[f] : Object.values(ch[f] || {});
        const id = e => `${e.t}|${e.inst || e.boss || e.by || e.item || e.cause || ""}`, have = new Map(mine.map((e, i) => [e && id(e), i]));
        for (const e of Array.isArray(c.data[f]) ? c.data[f] : Object.values(c.data[f] || {})) {
          if (!e || !(e.t > own - 3600)) continue; // an hour of overlap: a run started before the upload can finish after it
          if (have.has(id(e))) mine[have.get(id(e))] = e; else { have.set(id(e), mine.length); mine.push(e); }
        }
        ch[f] = mine.sort((a, b) => ((a && a.t) || 0) - ((b && b.t) || 0));
      }
      // the run that was still open at the upload has come in finished
      if (ch.run && ch.runs.some(r => r && r.t === ch.run.t && r.inst === ch.run.inst)) delete ch.run;
      ch.relayFill = true;
    }
  }

  // FunStats 1.13.6 folded the "Name-" copies (Forever's empty realm, 2026-11-20) into the real character but kept the
  // copy's /played counter, which had started at 0, so /played at each later ding restarts near 0. The day tallies were
  // added up right, so they tell how much was lost: the lost part is everything played minus the counter, but no more
  // than the ding before the drop plus what was played from that ding's day until the split.
  function fixPlayed(ch) {
    const P = ch.levelPlayed, L = ch.levels || {};
    if (!P || typeof P !== "object") return;
    const ks = Object.keys(P).sort((a, b) => a - b);
    const i = ks.findIndex((k, j) => j > 0 && P[k] < P[ks[j - 1]]);
    if (i < 0) return;
    const pre = P[ks[i - 1]], total = +ch.playedTotal || P[ks[ks.length - 1]];
    const played = from => Object.entries(ch.days).reduce((s, [k, d]) => s + (k >= from && d && +d.played || 0), 0);
    const preDay = L[ks[i - 1]] ? localKey(L[ks[i - 1]]) : "";
    const offset = pre + Math.max(0, Math.min(played("") - total - pre, played(preDay) - total));
    ch.levelPlayed = { ...P };
    for (const k of ks.slice(i)) ch.levelPlayed[k] = P[k] + offset;
    if (ch.playedTotal) ch.playedTotal = total + offset;
  }

  // Combine char docs, month docs and other players' observations into one object per character.
  // A character's own upload always wins; observations only fill days the character's own addon didn't record,
  // and several observers of the same day are combined with max (not sum) so nothing is counted twice.
  function characters(src) {
    const out = {};
    for (const [id, c] of Object.entries(src.chars || {})) {
      // the highest level reached counts even if the upload's level lags behind it (older FunStats on Mists of Pandaria)
      const dinged = Math.max(0, ...Object.keys(c.levels && typeof c.levels === "object" ? c.levels : {}).map(Number).filter(n => n > 0 && n < 200));
      out[id] = { ...c, id, level: Math.max(+c.level || 0, dinged) || c.level, days: {}, deaths: (c.deaths || []).filter(Boolean), self: true };
    }
    for (const d of Object.values(src.days || {})) {
      const ch = out[d.char];
      if (ch && d.days) Object.assign(ch.days, d.days);
    }
    for (const ch of Object.values(out)) fixPlayed(ch);
    const obsBy = {};
    for (const o of Object.values(src.obs || {})) {
      if (!o || !o.char) continue;
      let ch = out[o.char];
      if (!ch) ch = out[o.char] = { id: o.char, key: o.key, name: o.name, realm: o.realm, class: o.class, race: o.race, level: o.level, lastSeen: o.lastSeen, game: o.game, guild: o.guild, days: {}, deaths: [], self: false };
      else if (!ch.self && (o.lastSeen || 0) > (ch.lastSeen || 0)) { ch.level = o.level || ch.level; ch.lastSeen = o.lastSeen; }
      if (!ch.self) { ch.class ||= o.class; ch.race ||= o.race; }
      (obsBy[o.char] ||= []).push(o);
    }
    for (const [cid, list] of Object.entries(obsBy)) {
      const ch = out[cid];
      const selfDays = new Set(Object.keys(ch.days));
      const merged = {};
      for (const o of list) for (const [k, d] of Object.entries(o.days || {})) {
        if (selfDays.has(k)) continue;
        const t = merged[k] ||= { observed: true };
        for (const [f, v] of Object.entries(d)) if (typeof v === "number") t[f] = Math.max(t[f] || 0, v);
      }
      Object.assign(ch.days, merged);
      const extra = [];
      for (const o of list) for (const d of o.deaths || []) {
        if (!d || !d.t || selfDays.has(localKey(d.t))) continue;
        if (extra.some(x => Math.abs(x.t - d.t) < 10)) continue;
        extra.push({ ...d, observed: true });
      }
      ch.deaths = ch.deaths.concat(extra);
    }
    for (const [cid, a] of Object.entries(src.api || {})) {
      const ch = out[cid];
      if (!ch) continue;
      if (a.avatar) ch.avatar = a.avatar; // Blizzard's face render, addon users included
      if (a.render) ch.render = a.render; // and the full-body one
      if (a.look && a.look.race) ch.look = a.look; // race, gender and customizations for the 3D model
      if (ch.self || a.faceOnly) continue;
      if (a.gear && Object.keys(a.gear).length && !(ch.gear && Object.keys(ch.gear).length)) { ch.gear = a.gear; ch.armory = true; ch.ilvl = a.ilvl; }
      ch.class ||= a.class;
      ch.race ||= a.race;
      if ((a.lastLogin || 0) >= (ch.lastSeen || 0)) {
        if (a.level) ch.level = a.level;
        if (a.guild !== undefined) ch.guild = a.guild || ch.guild;
        if (a.lastLogin) ch.lastSeen = a.lastLogin;
      }
    }
    return Object.values(out).sort((a, b) => String(a.name).localeCompare(String(b.name)));
  }

  // A character's numbers summed over the days from..to (day keys, inclusive). Gold and the biggest hit aren't sums.
  function weekTotals(days, from, to) {
    const s = {};
    for (const [k, d] of Object.entries(days || {})) if (k >= from && k <= to) for (const [f, v] of Object.entries(d)) if (typeof v === "number" && f !== "gold" && f !== "maxHit") s[f] = (s[f] || 0) + v;
    return s;
  }
  // The week's winner from [{ s: totals }]: each field scores its share of the week's top value, so leading many
  // things beats topping one. Half of each share is the total (square-rooted, so twice the hours isn't twice the
  // score) and half is the rate per hour played (at least POTW_HOURS, so a short lucky session can't win on rate).
  // Nothing when fewer than two played or nobody did anything.
  const POTW_HOURS = 10;
  function scorePotw(rows, fields) {
    const rate = (r, f) => (r.s[f] || 0) / Math.max(POTW_HOURS, (r.s.played || 0) / 3600);
    const max = fn => Object.fromEntries(fields.map(f => [f, Math.max(0, ...rows.map(r => fn(r, f)))]));
    const top = max((r, f) => r.s[f] || 0), topRate = max(rate);
    const share = (r, f) => top[f] ? (Math.sqrt((r.s[f] || 0) / top[f]) + rate(r, f) / topRate[f]) / 2 : 0;
    rows.forEach(r => r.score = fields.reduce((a, f) => a + share(r, f), 0));
    const best = rows.slice().sort((a, b) => b.score - a.score)[0];
    // at least two who did something that week: a guild of ten where one played has no contest
    return best && rows.filter(r => r.score).length > 1 ? { best, top, share } : null;
  }

  // Most Wanted: real nemeses only. An enemy player is wanted after killing our heroes 3 times across at least two of
  // them, or 5 times in all, within the 14 days before `now` (unix seconds). Two lucky kills on one hero isn't a feud,
  // and two weeks keeps the board steady. Most heroes first, then most kills. `all` is [{ p, d }] (a hero and one of their deaths).
  const WANTED_DAYS = 14, WANTED_KILLS = 3, WANTED_ALONE = 5;
  function mostWanted(all, now) {
    const since = now - WANTED_DAYS * 86400, killers = {};
    all.forEach(({ p, d }) => {
      if (!d || d.cause !== "player" || !d.by || !(d.t >= since)) return;
      const k = killers[d.by] ||= { n: 0, victims: new Set(), last: d, who: {} };
      k.n++; k.victims.add(p.name); if (d.t > k.last.t) k.last = d;
      // class, race and level as last seen (addon 1.13+ records them)
      for (const f of ["byClass", "byRace", "byLvl"]) if (d[f] && !(k.who[f] && k.who[f].t > d.t)) k.who[f] = { v: d[f], t: d.t };
    });
    return Object.entries(killers).filter(([, k]) => k.n >= WANTED_KILLS && (k.victims.size > 1 || k.n >= WANTED_ALONE))
      .sort((a, b) => b[1].victims.size - a[1].victims.size || b[1].n - a[1].n).slice(0, 8);
  }

  // The loot card's showcase from [{ p, n, worn }] (worn: the hero has the item equipped now): the newest `max` epics
  // or better, BoE drops and worn drops (looted, not quest rewards). Else the single newest drop. An item "received" after another hero looted it
  // was mailed or traded over (FunStats 1.13.1 and older saved those as quest rewards), so only the looter shows.
  function showcaseDrops(list, max = 3) {
    const mailed = x => x.n.quest && list.some(o => o.p !== x.p && o.n.id === x.n.id && !o.n.quest && o.n.t <= x.n.t);
    const newest = list.filter(x => !mailed(x)).sort((a, b) => b.n.t - a.n.t);
    const top = newest.filter(x => x.n.q >= 4 || x.n.boe || (x.worn && !x.n.quest)).slice(0, max);
    return top.length ? top : newest.slice(0, 1);
  }

  const api = { localKey, mergeRows, characters, weekTotals, scorePotw, mostWanted, showcaseDrops };
  if (typeof module === "object" && module.exports) module.exports = api;
  else root.LedgerData = api;
})(this);
