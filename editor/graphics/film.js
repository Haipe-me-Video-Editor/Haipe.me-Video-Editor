// The timeline of a motion film (editor/graphics/film.py writes the page and FILM). Everything is a pure function of
// time on one paused GSAP timeline, so frames can be rendered in any order.
function buildFilm(tl) {
  const root = document.getElementById("root"), W = FILM.size[0], H = FILM.size[1], u = Math.min(W, H) / 1080;
  const q = (s, r) => [...(r || document).querySelectorAll(s)];
  const scenes = q(".sc");

  // text is as big as its box allows: down from the largest size until no line is wider and the block no taller
  for (const el of q("[data-fit]")) {
    const [max, min, tall, line] = el.dataset.fit.split(",").map(Number);
    let px = max * u;
    const fits = () => el.scrollWidth <= el.clientWidth + 1 && el.offsetHeight <= tall * H;
    el.style.fontSize = px + "px";
    if (line) {  // rows stay on one line while they can be this big
      el.style.whiteSpace = "nowrap";
      while (px > line * u && !fits()) { px *= 0.96; el.style.fontSize = px + "px"; }
      if (!fits()) { el.style.whiteSpace = ""; px = max * u; el.style.fontSize = px + "px"; }
    }
    while (px > min * u && !fits()) { px *= 0.96; el.style.fontSize = px + "px"; }
    if (!fits()) throw new Error("does not fit, shorten it: " + el.textContent.trim().slice(0, 80));
  }
  // and a scene's parts together fit its height
  for (const box of q(".sc:not(.compare) .safe")) {
    const parts = q("[data-fit]", box);
    const tall = () => {
      const r = [...box.children].map(c => c.getBoundingClientRect());
      return Math.max(...r.map(x => x.bottom)) - Math.min(...r.map(x => x.top));
    };
    let turns = 0;
    while (tall() > box.getBoundingClientRect().height + 1) {
      if (++turns > 25) throw new Error("too much on one scene, split it: " + box.textContent.trim().slice(0, 80));
      for (const el of parts) el.style.fontSize = parseFloat(el.style.fontSize) * 0.96 + "px";
    }
  }
  for (const c of q(".cnt.down")) c.classList.add("flow");
  const origin = root.getBoundingClientRect();
  const slots = scenes.map(s => {
    const r = s.querySelector(".slot").getBoundingClientRect(), k = W / origin.width;
    return {x: (r.left - origin.left) * k, y: (r.top - origin.top) * k, w: r.width * k, h: r.height * k};
  });
  // the scene's slow camera push, and where the slot is once it has moved
  const ZOOM = FILM.zoom;
  const at = (i, p) => {
    const z = 1 + ZOOM * p, s = slots[i];
    return {x: W / 2 + (s.x - W / 2) * z, y: H / 2 + (s.y - H / 2) * z, width: s.w * z, height: s.h * z};
  };
  const thread = document.getElementById("thread");

  scenes.forEach((s, i) => {
    const d = FILM.scenes[i], t0 = d.at, T = d.tr, id = "#s" + i, next = FILM.scenes[i + 1];
    const end = next ? next.at + next.tr : FILM.dur, life = end - t0, prev = i ? "#s" + (i - 1) : null;
    const on = (sel, from, to, preset, t) => springIn(tl, q(id + " " + sel), from, to, preset, t);

    // ---- how the scene arrives
    if (i) tl.set(id, {visibility: "hidden"}, 0);
    if (d.transition !== "wipe") tl.set(id, {visibility: "visible"}, t0);
    const go = {duration: T, ease: "power3.inOut"};
    if (d.transition === "push") {
      tl.fromTo(id, {yPercent: 100}, {yPercent: 0, ...go}, t0);
      tl.fromTo(prev, {yPercent: 0}, {yPercent: -35, immediateRender: false, ...go}, t0);
    } else if (d.transition === "slide") {
      const side = d.rtl ? -1 : 1;
      tl.fromTo(id, {xPercent: 100 * side}, {xPercent: 0, ...go}, t0);
      tl.fromTo(prev, {xPercent: 0}, {xPercent: -35 * side, immediateRender: false, ...go}, t0);
    } else if (d.transition === "iris") {  // opens out of the travelling shape
      const c = at(i - 1, 1), x = ((c.x + c.width / 2) / W * 100).toFixed(1), y = ((c.y + c.height / 2) / H * 100).toFixed(1);
      tl.fromTo(id, {clipPath: `circle(0% at ${x}% ${y}%)`}, {clipPath: `circle(150% at ${x}% ${y}%)`, duration: T, ease: "power2.inOut"}, t0);
    } else if (d.transition === "wipe") {  // two panels cross the frame; the scenes swap behind them
      q(".pn" + i).forEach((p, k) => {
        tl.set(p, {visibility: "visible"}, t0 + k * 0.07);
        tl.fromTo(p, {yPercent: 101}, {yPercent: 0, duration: T / 2, ease: "power2.in"}, t0 + k * 0.07);
        tl.to(p, {yPercent: -101, duration: T / 2, ease: "power2.out"}, t0 + T / 2 + 0.07 + (1 - k) * 0.07);
        tl.set(p, {visibility: "hidden"}, t0 + T + 0.2);
      });
      tl.set(id, {visibility: "visible"}, t0 + T / 2 + 0.07);
    } else if (d.transition === "zoom") {
      // a window opens in the middle while the last scene rushes forward
      tl.fromTo(id, {clipPath: "inset(50% 50% 50% 50%)"}, {clipPath: "inset(0% 0% 0% 0%)", ...go}, t0);
      tl.fromTo(id + " .safe", {scale: 0.8}, {scale: 1, ...go}, t0);
      tl.fromTo(prev, {scale: 1}, {scale: 1.5, immediateRender: false, ...go}, t0);
    }
    if (next) tl.set(id, {visibility: "hidden"}, next.transition === "cut" ? next.at : next.at + next.tr + 0.02);

    // ---- nothing stands still: a slow push on the words, and the decoration keeps moving
    tl.fromTo(id + " .cam", {scale: 1}, {scale: 1 + ZOOM, duration: life, ease: "none"}, t0);
    q(id + " [data-go]").forEach(e => {
      const [x, y, r, z] = e.dataset.go.split(",").map(Number);
      tl.fromTo(e, {x: -x * u * life / 2, y: -y * u * life / 2, rotation: -r * life / 2, scale: 1},
                {x: x * u * life / 2, y: y * u * life / 2, rotation: r * life / 2, scale: z || 1, duration: life, ease: "none"}, t0);
    });

    // ---- the shape that travels from scene to scene
    const shape = {borderRadius: d.radius * u, backgroundColor: d.accent};
    const arrive = i ? T + 0.12 : 0.5, here = t0 + arrive;
    if (i) {  // it draws in to a dot, travels, and opens into its new shape: a line turning into a bar would cover words
      const a = at(i - 1, 1), b = at(i, arrive / life), dot = 30 * u, mid = p => p.y + p.height / 2;
      const from = {x: d.rtl ? a.x + a.width - dot : a.x, y: mid(a) - dot / 2}, to = {x: d.rtl ? b.x + b.width - dot : b.x, y: b.height > b.width ? b.y : mid(b) - dot / 2};
      const c = {width: dot, height: dot}, step = arrive / 3;
      tl.to(thread, {...from, ...c, borderRadius: dot / 2, duration: step, ease: "power2.in"}, t0);
      tl.to(thread, {...to, ...c, backgroundColor: d.accent, duration: step, ease: "none"}, t0 + step);
      tl.to(thread, {...b, borderRadius: d.radius * u, duration: step, ease: "power3.out"}, t0 + 2 * step);
    }
    else tl.fromTo(thread, {...at(0, 0), width: 0, ...shape}, {...at(0, arrive / life), duration: arrive, ease: "power3.out"}, 0.05);
    const leave = next ? next.at : FILM.dur;
    if (leave - here > 0.1) tl.to(thread, {...at(i, (leave - t0) / life), duration: leave - here - (i ? 0 : 0.05), ease: "none"}, here + (i ? 0 : 0.05));

    // ---- footage: a photo drifts in slowly (a clip moves by itself), and the words get solid bars or a card to stand on
    q(id + " .foot img").forEach(m => tl.fromTo(m, {scale: 1.01}, {scale: 1.1, duration: life, ease: "none"}, t0));
    if (s.classList.contains("over")) {
      const shut = d.rtl ? "inset(0% 0% 0% 100%)" : "inset(0% 100% 0% 0%)", open = {clipPath: "inset(0% 0% 0% 0%)", duration: 0.35, ease: "power3.out"};
      q(id + " .bare .w").forEach((w, k, all) => {
        const when = d.type === "words" ? t0 + d.times[k] : t0 + (i ? T * 0.55 : 0.08) + k * Math.min(0.09, 0.9 / all.length);
        tl.fromTo(w, {clipPath: shut}, open, Math.max(t0, when - 0.06));
      });
      if (q(id + " .card").length) on(".card", {y: 160 * u, opacity: 0}, {y: 0, opacity: 1, duration: 0.5}, "gentle", t0 + (i ? T * 0.35 : 0.05));
    }

    // ---- what is on it
    const t = t0 + (i ? T * 0.55 : 0.08), y = 60 * u;
    if (q(id + " .w > b").length) {
      const n = q(id + " .w > b").length, step = Math.min(0.09, 0.9 / n);
      if (d.type === "words") q(id + " .w > b").forEach((b, k) => springIn(tl, b, {yPercent: 125}, {yPercent: 0, duration: 0.5}, d.spring, t0 + d.times[k]));
      else on(".w > b", {yPercent: 125}, {yPercent: 0, duration: 0.6, stagger: step}, d.spring, t);
    }
    if (q(id + " .up").length) on(".up", {y, opacity: 0}, {y: 0, opacity: 1, duration: 0.5, stagger: 0.12}, "gentle", t + 0.3);
    if (d.type === "number") {
      const n = {v: d.from}, el = document.querySelector(id + " .num");
      const show = () => { el.textContent = n.v.toLocaleString("en-US", {minimumFractionDigits: d.decimals, maximumFractionDigits: d.decimals}); };
      tl.to(n, {v: d.value, duration: d.count, ease: "power3.out", onUpdate: show}, t);
      show();
      on(".big", {scale: 0.7, opacity: 0}, {scale: 1, opacity: 1, duration: 0.6}, d.spring, t);
    }
    if (d.type === "list") q(id + " .row").forEach((r, k) => {
      springIn(tl, r, {x: (d.rtl ? 1 : -1) * 90 * u, opacity: 0}, {x: 0, opacity: 1, duration: 0.5}, d.spring, t0 + d.times[k]);
      if (k) tl.to(q(id + " .row")[k - 1], {opacity: 0.5, duration: 0.3}, t0 + d.times[k]);
    });
    if (d.type === "list") tl.to(q(id + " .row"), {opacity: 1, duration: 0.3}, t0 + d.times[d.times.length - 1] + 0.9);
    if (d.type === "chart") {
      if (q(id + " .bar").length) tl.fromTo(q(id + " .bar"), {scaleY: 0}, {scaleY: 1, duration: 0.8, stagger: 0.1, ease: "power3.out"}, t + 0.2);
      if (q(id + " .path").length) {
        const cut = side => `inset(-20% ${d.rtl ? -10 : side}% -20% ${d.rtl ? side : -10}%)`;
        tl.fromTo(q(id + " .lines svg"), {clipPath: cut(100)}, {clipPath: cut(-10), duration: 1.3, ease: "power1.inOut"}, t + 0.1);
        tl.fromTo(q(id + " .area"), {opacity: 0}, {opacity: 0.18, duration: 0.6, ease: "power1.out"}, t + 1.1);
      }
      on(".val", {y: 24 * u, opacity: 0}, {y: 0, opacity: 1, duration: 0.4, stagger: 0.1}, "snappy", t + 0.6);
    }
    if (d.type === "compare") q(id + " .half").forEach((h, k) => {
      const kids = [...h.querySelectorAll(".lab,.txt")], side = (k ? 1 : -1) * (d.rtl ? -1 : 1);
      springIn(tl, kids, {x: side * 160 * u, opacity: 0}, {x: 0, opacity: 1, duration: 0.6, stagger: 0.1}, d.spring, t0 + d.times[k]);
    });
    if (d.type === "image") on(".pic", {y: 200 * u, scale: 0.85, opacity: 0}, {y: 0, scale: 1, opacity: 1, duration: 0.7}, "gentle", t);
    if (d.type === "image") tl.fromTo(id + " .pic img", {scale: 1.02}, {scale: 1.14, duration: life, ease: "none"}, t0);
    if (q(id + " .logo").length) on(".logo", {scale: 0.5, opacity: 0}, {scale: 1, opacity: 1, duration: 0.6}, d.spring, t);
  });
}
