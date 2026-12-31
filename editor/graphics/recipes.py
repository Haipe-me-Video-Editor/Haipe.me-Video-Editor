"""Ready-made motion films: the details of an offer, an event or a flat in, `film.json` out.

A recipe only arranges what it is given. A detail it needs and does not have is an error that names it; an optional one
that is missing leaves its scene out. It never writes a claim, a number or a date of its own: the only words it adds
are the small labels in WORDS, in the language of the details.
"""
import json
import re
from pathlib import Path

from .film import _strings, validate

# recipe: (what it is for, the look it suggests, needed details, optional details)
RECIPES = {
    "offer": ("a discount or a price", "bold", ("offer",),
              ("business", "percent", "price", "old_price", "currency", "includes", "until", "action", "contact")),
    "hours": ("new opening hours", "clean", ("hours",), ("business", "title", "note", "action", "contact")),
    "review": ("a customer's words", "elegant", ("quote", "by"),
               ("business", "rating", "out_of", "reviews", "more", "action", "contact")),
    "event": ("an invitation", "playful", ("event", "date"),
              ("business", "time", "place", "highlights", "price", "currency", "action", "contact")),
    "property": ("a home for sale or rent", "elegant", ("title", "price"),
                 ("business", "currency", "place", "area", "area_unit", "bedrooms", "bathrooms", "features", "action", "contact")),
    "launch": ("a new product or service", "bold", ("product",),
               ("business", "what", "points", "price", "currency", "from", "action", "contact")),
    "tips": ("useful advice", "clean", ("title", "tips"), ("business", "why", "action", "contact")),
    "hiring": ("a job", "clean", ("role",), ("business", "place", "offers", "needs", "until", "action", "contact")),
}
COMMON = ("clips", "logo", "look")  # every recipe takes these
WORDS = {"off": ("off", "خصم"), "was": ("instead of {}", "بدلاً من {}"), "until": ("Until {}", "حتى {}"),
         "includes": ("What you get", "ماذا يشمل"), "hours": ("Opening hours", "ساعات العمل"),
         "reviews": ("from {} reviews", "من {} تقييم"), "rating": ("Rating", "التقييم"), "when": ("When and where", "الموعد والمكان"),
         "highlights": ("On the programme", "في البرنامج"), "price": ("Price", "السعر"), "home": ("The home", "المواصفات"),
         "beds": ("{} bedrooms", "غرف النوم: {}"), "bed": ("1 bedroom", "غرفة نوم واحدة"),
         "baths": ("{} bathrooms", "الحمامات: {}"), "bath": ("1 bathroom", "حمام واحد"),
         "features": ("Good to know", "المزايا"), "new": ("New", "جديد"), "from": ("From {}", "ابتداءً من {}"),
         "hiring": ("We are hiring", "نوظّف الآن"), "offers": ("We offer", "نقدّم لك"), "needs": ("You bring", "نبحث عن"),
         "area": ("m²", "م²")}
LISTS = ("includes", "hours", "more", "highlights", "features", "points", "tips", "offers", "needs", "clips")
NUMBERS = ("percent", "price", "old_price", "rating", "out_of", "reviews", "area", "bedrooms", "bathrooms")


def check(name: str, d) -> list:
    if name not in RECIPES:
        return [f"recipe must be one of {tuple(RECIPES)}"]
    if not isinstance(d, dict):
        return ["the details are a JSON object"]
    _, _, need, may = RECIPES[name]
    errs = [f"{name} needs '{k}'" for k in need if d.get(k) in (None, "", [])]
    errs += [f"{name} does not use '{k}' (it takes {', '.join((*need, *may, *COMMON))})" for k in d if k not in (*need, *may, *COMMON)]
    for k, v in d.items():
        if v is None:
            continue
        if k in LISTS:
            what = "file names, or {'src', 'in', 'focus'}" if k == "clips" else "short lines"
            if not (isinstance(v, list) and all(isinstance(x, str) or k == "clips" and isinstance(x, dict) and x.get("src") for x in v)):
                errs.append(f"'{k}' is a list of {what}")
        elif k in NUMBERS:
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                errs.append(f"'{k}' is a number, without its sign or unit")
        elif not isinstance(v, str):
            errs.append(f"'{k}' is text")
    if not errs and name == "offer" and d.get("percent") is None and d.get("price") is None:
        errs.append("offer needs 'percent' or 'price'")
    if d.get("rating") is None and (d.get("reviews") is not None or d.get("out_of") is not None):
        errs.append("'reviews' and 'out_of' go with a 'rating'")
    if d.get("logo") and not any(d.get(k) for k in ("action", "business", "contact")):
        errs.append("the logo closes the film, beside an 'action', the 'business' or a 'contact'")
    if not errs and d.get("old_price") is not None and (d.get("price") is None or d["old_price"] <= d["price"]):
        errs.append("'old_price' goes with a lower 'price'")
    return errs


def _money(d: dict) -> dict:
    """A currency sign goes before the number, a code or a word after it."""
    cur = d.get("currency") or ""
    return {"prefix": cur} if len(cur) == 1 else {"suffix": f" {cur}"} if cur else {}


def _cents(x) -> int:
    return 0 if x == int(x) else 2  # $9.50, not $9.5


def _arabic(d: dict) -> bool:
    """The language of the labels: the one most of the details are in (a business name can be in either)."""
    text = " ".join(_strings({k: v for k, v in d.items() if k not in ("business", "clips", "logo", "look", "contact", "currency")}))
    ar = len(re.findall(r"[\u0600-\u06ff]", text))
    return ar > len(re.findall(r"[A-Za-z]", text))


def _said(d: dict) -> str:
    m = _money(d)
    return f'{m.get("prefix", "")}{d["price"]:,.{_cents(d["price"])}f}{m.get("suffix", "")}'


def _pages(title: str, items, kind="list") -> list:
    """A list of any length as scenes of at most four lines; a last page is never a single line when it can be two."""
    items, out, k = list(items or []), [], 1
    while items:
        n = 4 if len(items) != 5 else 3
        out.append({"type": kind, "title": title, "items": items[:n], **({"start": k} if k > 1 else {})})
        items, k = items[n:], k + n
    return out


def build(name: str, d: dict) -> dict:
    errs = check(name, d)
    if errs:
        raise ValueError("; ".join(errs))
    ar = _arabic(d)
    def w(key, *a):
        return WORDS[key][ar].format(*a)
    biz, g = d.get("business"), d.get
    def title(text, kicker=biz, sub=None):
        return {"type": "title", "text": text, **({"kicker": kicker} if kicker else {}), **({"sub": sub} if sub else {})}
    def words(text):
        return [{"type": "words", "text": text}] if text else []
    def price(label=None):
        if g("price") is None:
            return []
        old = {"from": d["old_price"], "label": w("was", _said({**d, "price": d["old_price"]}))} if g("old_price") else {"label": label or w("price")}
        return [{"type": "number", "value": d["price"], "decimals": max(_cents(d["price"]), _cents(g("old_price") or 0)), **_money(d), **old}]
    if name == "offer":
        s = [title(d["offer"])]
        s += [{"type": "number", "value": d["percent"], "suffix": "%", "label": w("off")}] if g("percent") is not None else []
        s += price() + _pages(w("includes"), g("includes")) + words(g("until") and w("until", d["until"]))
    elif name == "hours":
        s = [title(g("title") or w("hours"))] + _pages(w("hours") if g("title") else biz or w("hours"), d["hours"]) + words(g("note"))
    elif name == "review":
        s = [{"type": "quote", "text": d["quote"], "by": d["by"]}]
        if g("rating") is not None:
            s.append({"type": "number", "value": d["rating"], "suffix": f'/{g("out_of") or 5}',
                      "label": w("reviews", f'{d["reviews"]:,}') if g("reviews") else w("rating")})
        s += [{"type": "quote", "text": q} for q in g("more") or []]
    elif name == "event":
        s = [title(d["event"]), *_pages(w("when"), [x for x in (d["date"], g("time"), g("place")) if x])]
        s += _pages(w("highlights"), g("highlights")) + price()
    elif name == "property":
        beds, baths = g("bedrooms"), g("bathrooms")
        rooms = [x for x in ((w("bed") if beds == 1 else w("beds", beds)) if beds else "", (w("bath") if baths == 1 else w("baths", baths)) if baths else "",
                             f'{d["area"]:,} {g("area_unit") or w("area")}' if g("area") else "") if x]
        s = [title(d["title"], sub=g("place"))] + _pages(w("home"), rooms) + _pages(w("features"), g("features")) + price()
    elif name == "launch":
        s = [title(d["product"], kicker=biz or w("new"), sub=g("from") and w("from", d["from"]))] + words(g("what"))
        s += _pages(d["product"], g("points")) + price()
    elif name == "tips":
        s = [title(d["title"]), *words(g("why"))] + _pages(d["title"], d["tips"])
    else:
        s = [title(d["role"], kicker=biz or w("hiring"), sub=g("place"))] + _pages(w("offers"), g("offers")) + _pages(w("needs"), g("needs"))
        s += words(g("until") and w("until", d["until"]))
    last = g("action") or biz
    if last or g("contact"):
        sub = g("contact") if last else None
        if name == "review" and biz and last != biz:  # its first scene is the customer's: the business signs the end
            sub = f"{biz}, {sub}" if sub and not ar else f"{biz}، {sub}" if sub else biz
        s.append({"type": "end", "text": last or d["contact"], **({"sub": sub} if sub else {}), **({"logo": d["logo"]} if g("logo") else {})})
    return {"look": g("look") or RECIPES[name][1], "scenes": _with_clips(s, g("clips") or [])}


def _with_clips(scenes: list, clips: list) -> list:
    """One clip or photo behind each scene, in order and never twice; what is left over gets shots of its own between
    the scenes, so all the material is seen. The end keeps its plain ground unless there is a clip for it."""
    clips = [{"src": c} if isinstance(c, str) else c for c in clips]
    extra, out = clips[len(scenes):], []
    for i, s in enumerate(scenes):
        if i < len(clips):
            c = clips[i]
            s = {**s, "bg": c["src"], **{k: c[k] for k in ("in", "focus") if k in c}}
        out.append(s)
        if extra and i < len(scenes) - 1:
            left = max(len(scenes) - 1 - i, 1)
            for c in extra[:-(-len(extra) // left)]:
                out.append({"type": "shot", "bg": c["src"], **{k: c[k] for k in ("in", "focus") if k in c}})
            extra = extra[-(-len(extra) // left):]
    return out + [{"type": "shot", "bg": c["src"], **{k: c[k] for k in ("in", "focus") if k in c}} for c in extra]


def cmd(a) -> None:
    if not a.name:
        for name, (what, look, need, may) in RECIPES.items():
            print(f"{name:9s} {what} (look: {look})\n          needs: {', '.join(need)}\n          can take: {', '.join(may)}")
        print(f"every recipe can take: {', '.join(COMMON)}")
        return
    if a.name not in RECIPES or not a.details:
        raise SystemExit(f"recipe <name> <details.json>; name is one of {', '.join(RECIPES)}")
    src = Path(a.details)
    try:
        d = json.loads(src.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise SystemExit(f"recipe: cannot read {src}: {e}")
    try:
        film = build(a.name, d)
    except ValueError as e:
        raise SystemExit(f"recipe: {e}")
    out = Path(a.out) if a.out else src.with_name("film.json")
    errs = validate(film, out.parent)
    if errs:
        raise SystemExit("recipe:\n  " + "\n  ".join(errs))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(film, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"{out}: {len(film['scenes'])} scenes, look {film['look']}; next: motion <project> --scenes {out} --stills")
