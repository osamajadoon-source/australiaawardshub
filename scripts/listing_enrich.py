"""
Shared helpers that turn a bare PhD / Masters listing into a useful page.

Added in the 2026-12 SEO audit. Listing pages used to be ~175 words with no
facts, so they were kept noindex. Now each listing stores facts pulled from
the official page (closing date, stipend, supervisor, field, short excerpt),
and a page is only indexable when it has enough real detail and has not
closed. Everything here is standard library only.
"""

import datetime
import html
import json
import re
import urllib.request

SITE = "https://australiaawardshub.com"

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july",
     "august", "september", "october", "november", "december"], 1)}
MONTHS.update({k[:3]: v for k, v in list(MONTHS.items())})
MONTHS["sept"] = 9

FIELDS = [
    ("Health & Medicine", ["medical", "medicine", "health", "clinical", "disease", "cancer", "sleep", "nursing", "pharma", "neuro", "brain", "mental"]),
    ("Engineering", ["engineering", "mechanical", "civil", "electrical", "manufacturing", "turbulence", "pump", "bearing", "materials", "membrane", "composite"]),
    ("Computing & AI", ["machine learning", "deep learning", "artificial intelligence", " ai ", "llm", "computer", "data science", "software", "cyber", "computational"]),
    ("Environment & Climate", ["climate", "environment", "ecology", "marine", "water", "habitat", "biodiversity", "sustainab", "energy", "herbivore", "vegetation"]),
    ("Physical Sciences", ["physics", "chemistry", "chemical", "catalyst", "quantum", "nano", "beam", "pegmatite", "geolog", "mineral", "flotation"]),
    ("Social Sciences & Humanities", ["social", "history", "media", "journalism", "news", "education", "policy", "law", "justice", "culture", "gender", "heritage", "creative"]),
    ("Business & Economics", ["business", "economic", "finance", "management", "employee", "organisation", "organization"]),
    ("Agriculture & Food", ["agricultur", "food", "crop", "soil", "shellfish", "fisheries", "nourish"]),
]

DOMESTIC_ONLY = re.compile(
    r"(domestic (students|applicants|candidates) only|only (open|available) to (domestic|australian (citizens|and new zealand))"
    r"|must be an australian (citizen|permanent resident)|australian citizens? or permanent residents? only"
    r"|open to australian citizens and permanent residents)", re.I)
INTERNATIONAL_OK = re.compile(r"(international (students|applicants|candidates) (are )?(welcome|eligible|encouraged)|open to (both )?(domestic and )?international|international and domestic)", re.I)


def tavily_extract(urls, api_key):
    """Fetch page text for up to 20 URLs with Tavily /extract. Returns {url: text}."""
    if not urls:
        return {}
    payload = {"urls": urls[:20], "extract_depth": "basic"}
    req = urllib.request.Request(
        "https://api.tavily.com/extract",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.load(resp)
    return {r.get("url"): r.get("raw_content") or "" for r in data.get("results", [])}


def _clean(text):
    text = re.sub(r"!\[[^\]]*\]\([^)]*\)", " ", text or "")        # markdown images
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)            # markdown links -> text
    text = re.sub(r"[#*_>`|]+", " ", text)
    return re.sub(r"[ \t]+", " ", text)


def parse_date(text, today=None):
    """Find a closing date near words like 'closing', 'deadline', 'apply by'."""
    today = today or datetime.date.today()
    for m in re.finditer(r"(clos\w*|deadline|apply by|applications? due|due date|expressions? of interest by)[^.\n]{0,60}", text, re.I):
        chunk = m.group(0)
        d = re.search(r"(\d{1,2})(?:st|nd|rd|th)?\s+([A-Za-z]{3,9}),?\s+(20\d\d)", chunk) or \
            re.search(r"([A-Za-z]{3,9})\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(20\d\d)", chunk)
        if d:
            a, b, y = d.groups()
            if a.isdigit():
                day, mon = int(a), MONTHS.get(b.lower())
            else:
                day, mon = int(b), MONTHS.get(a.lower())
            if mon:
                try:
                    return datetime.date(int(y), mon, day).isoformat()
                except ValueError:
                    pass
        d = re.search(r"(\d{1,2})/(\d{1,2})/(20\d\d)", chunk)  # Australian dd/mm/yyyy
        if d:
            try:
                return datetime.date(int(d.group(3)), int(d.group(2)), int(d.group(1))).isoformat()
            except ValueError:
                pass
    return None


def parse_stipend(text):
    m = re.search(r"(?:AUD|A\$|\$)\s?(\d{2},?\d{3})(?:\s*(?:AUD))?\s*(?:per annum|p\.?\s?a\.?|per year|a year|/year|pa\b)", text, re.I)
    if m:
        val = int(m.group(1).replace(",", ""))
        if 15000 <= val <= 80000:
            return f"AUD {val:,} per year"
    return None


def parse_supervisor(text):
    m = re.search(r"(?:Principal |Primary |Lead )?Supervisors?\s*[:\-–]\s*((?:(?:Dr|Prof|Professor|A/Prof|Associate Professor|Assoc\.? Prof)\.?\s+)?[A-ZÀ-Ý][\w'\-]+(?:[ ]+[A-ZÀ-Ý][\w'\-]+){1,2})", text)
    if not m:
        m = re.search(r"\b((?:Dr|Prof|Professor|A/Prof|Associate Professor)\.?\s+[A-ZÀ-Ý][\w'\-]+(?:[ ]+[A-ZÀ-Ý][\w'\-]+)?)", text)
    if m:
        name = m.group(1).strip()
        if not re.search(r"\b(Connect|Supervisor|University|School|Research|Project)\b", name):
            return name
    return None


def guess_field(title, text):
    blob = f" {title} {text[:1500]} ".lower()
    best, score = None, 0
    for name, kws in FIELDS:
        s = sum(blob.count(k) for k in kws) + 3 * sum(k in f" {title.lower()} " for k in kws)
        if s > score:
            best, score = name, s
    return best


def excerpt(text, title, max_words=60):
    """A short excerpt of the project description (quoted, with attribution on the page)."""
    paras = [p.strip() for p in re.split(r"\n\s*\n|\n", text) if p.strip()]
    good = []
    for p in paras:
        w = p.split()
        if len(w) < 18 or p.lower().startswith(("cookie", "skip to", "menu", "search", "home ")):
            continue
        if sum(c.isalpha() for c in p) < 0.7 * len(p):
            continue
        good.append(p)
        if sum(len(g.split()) for g in good) >= max_words:
            break
    words = " ".join(good).split()
    if len(words) < 25:
        return None
    out = " ".join(words[:max_words])
    return out + ("…" if len(words) > max_words else "")


def enrich(entry, raw_text, today=None, from_page=True):
    """Add facts from the official page text to the entry (in place).
    from_page=False means only a short search snippet was available."""
    text = _clean(raw_text)
    entry["closing_date"] = parse_date(text, today) or entry.get("closing_date")
    entry["stipend"] = parse_stipend(text) or entry.get("stipend")
    sup = parse_supervisor(text)
    if sup:
        entry["supervisor"] = sup
    elif entry.get("supervisor") and re.search(r"Connect|allows you", entry["supervisor"]):
        entry["supervisor"] = None
    entry["field"] = guess_field(entry["title"], text) or entry.get("field")
    entry["excerpt"] = excerpt(text, entry["title"]) or entry.get("excerpt")
    if DOMESTIC_ONLY.search(text):
        entry["eligibility"] = "domestic"
    elif INTERNATIONAL_OK.search(text):
        entry["eligibility"] = "international"
    else:
        entry["eligibility"] = entry.get("eligibility") or "unknown"
    entry["enriched"] = (today or datetime.date.today()).isoformat()
    if from_page and len(text.split()) >= 80:
        entry["detail_source"] = "page"
    else:
        entry.setdefault("detail_source", "snippet")
    return entry


def is_closed(entry, today=None):
    today = today or datetime.date.today()
    cd = entry.get("closing_date")
    return bool(cd and cd < today.isoformat())


def is_indexable(entry, today=None):
    """Index only listings with a real description plus at least one hard fact,
    that international students can apply for, and that haven't closed."""
    if not entry.get("excerpt") or entry.get("detail_source") != "page":
        return False
    if entry.get("eligibility") == "domestic" or is_closed(entry, today):
        return False
    return bool(entry.get("closing_date") or entry.get("stipend") or entry.get("supervisor"))


def fmt_date(iso):
    try:
        d = datetime.date.fromisoformat(iso)
        return f"{d.day} {d.strftime('%B %Y')}"
    except (TypeError, ValueError):
        return None


def robots_meta(entry):
    return "index, follow" if is_indexable(entry) else "noindex, follow"


def details_rows(entry):
    E = html.escape
    rows = [("Closing date", fmt_date(entry.get("closing_date")) or "See official listing"),
            ("Stipend", entry.get("stipend") or "See official listing"),
            ("Field", entry.get("field") or "See official listing"),
            ("International students", {"international": "Eligible", "domestic": "Domestic only"}.get(entry.get("eligibility"), "Check listing"))]
    return "\n".join(
        f'      <div class="detail-row"><span class="detail-label">{E(a)}</span><span class="detail-value">{E(b)}</span></div>'
        for a, b in rows)


def article_html(entry, kind, all_entries):
    """kind: 'phd' or 'masters'."""
    E = html.escape
    label = "PhD" if kind == "phd" else "Masters by Research"
    hub = "/phd-research-positions" if kind == "phd" else "/masters-research-positions"
    uni = E(entry["university"])
    parts = []
    if entry.get("excerpt"):
        parts.append(f'<h2>Project summary</h2>\n    <blockquote class="excerpt">“{E(entry["excerpt"])}”</blockquote>\n'
                     f'    <p class="excerpt-src">Excerpt from the official {uni} listing. Read the full description on the university site.</p>')
    facts = []
    if entry.get("closing_date"):
        when = fmt_date(entry["closing_date"])
        facts.append(f"Applications {'closed' if is_closed(entry) else 'close'} on <strong>{E(when)}</strong>.")
    if entry.get("stipend"):
        facts.append(f"The listing mentions a stipend of <strong>{E(entry['stipend'])}</strong>.")
    if entry.get("supervisor"):
        facts.append(f"The listed supervisor is <strong>{E(entry['supervisor'])}</strong>.")
    if entry.get("field"):
        facts.append(f"The project is in <strong>{E(entry['field'])}</strong>.")
    if entry.get("eligibility") == "domestic":
        facts.append("The listing says it is open to <strong>domestic students only</strong>, so international applicants should look at other positions.")
    elif entry.get("eligibility") == "international":
        facts.append("The listing says <strong>international students can apply</strong>.")
    if facts:
        parts.append("<h2>Key facts</h2>\n    <p>" + " ".join(facts) + " Details can change, so confirm them on the official listing.</p>")
    if is_closed(entry):
        parts.append(f'<p class="closed-note">This position has closed. <a href="{hub}">Browse current {label} positions</a>.</p>')
    parts.append(f"""<h2>How to apply</h2>
    <p>Applications go directly to {uni}, not through Australia Awards Hub. A typical route for a {label} project in Australia is:</p>
    <ol>
      <li>Read the full project description and check you meet the entry requirements (usually an honours or master's degree with a research component).</li>
      <li>Email the supervisor with your CV, transcripts and a short note on why this project fits you.</li>
      <li>Once the supervisor supports you, submit the university's higher degree by research application and apply for a scholarship such as the <a href="/rtp-scholarship-australia">Research Training Program (RTP)</a>.</li>
      <li>International applicants also need to meet English requirements and apply for a student visa once they have an offer. See our <a href="/australia-student-visa-guide">student visa guide</a>.</li>
    </ol>""")
    same = [e for e in all_entries if e is not entry and e.get("university") == entry.get("university")][:4]
    if len(same) < 4:
        same += [e for e in all_entries if e is not entry and e not in same and e.get("field") and e.get("field") == entry.get("field")][:4 - len(same)]
    if same:
        links = "\n".join(f'      <li><a href="/{e["slug"]}">{E(e["title"])}</a> <span class="rel-uni">({E(e["university"])})</span></li>' for e in same)
        parts.append(f"<h2>Similar positions</h2>\n    <ul class=\"related\">\n{links}\n    </ul>")
    return "\n\n    ".join(parts)


EXTRA_CSS = """
    blockquote.excerpt {{ border-left: 4px solid var(--amber); background: #fff; padding: 1rem 1.25rem; border-radius: 8px; font-size: 0.97rem; color: #3a2f22; margin-bottom: 0.4rem; }}
    .excerpt-src {{ font-size: 0.8rem !important; color: var(--muted) !important; }}
    article ol, article ul.related {{ margin: 0 0 1rem 1.25rem; font-size: 0.95rem; color: #3a2f22; }}
    article li {{ margin-bottom: 0.4rem; }}
    article a {{ color: #b14a2d; }}
    .rel-uni {{ color: var(--muted); font-size: 0.85rem; }}
    .closed-note {{ background: #fdecea; padding: 0.75rem 1rem; border-radius: 8px; }}
"""


def jsonld(entry, kind):
    hub_name = "PhD & Research Positions" if kind == "phd" else "Masters Research Positions"
    hub = f"{SITE}/phd-research-positions" if kind == "phd" else f"{SITE}/masters-research-positions"
    data = {"@context": "https://schema.org", "@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": 1, "name": "Home", "item": f"{SITE}/"},
        {"@type": "ListItem", "position": 2, "name": hub_name, "item": hub},
        {"@type": "ListItem", "position": 3, "name": entry["title"], "item": f"{SITE}/{entry['slug']}"}]}
    return '<script type="application/ld+json">' + json.dumps(data, ensure_ascii=False).replace("</", "<\\/") + "</script>"


def meta_description(entry, kind):
    label = "PhD" if kind == "phd" else "Masters by Research"
    bits = [f"{label} position at {entry['university']}"]
    if entry.get("field"):
        bits.append(entry["field"].lower())
    if entry.get("closing_date") and not is_closed(entry):
        bits.append(f"closes {fmt_date(entry['closing_date'])}")
    if entry.get("stipend"):
        bits.append(f"stipend {entry['stipend']}")
    s = f"{entry['title']}: " + ", ".join(bits) + ". Summary, key facts and how to apply."
    return s[:300]


def update_sitemap(entries, kind, path="sitemap.xml"):
    """Keep indexable listing URLs in sitemap.xml between per-kind markers."""
    start, end = f"<!-- LISTINGS_{kind.upper()}_START -->", f"<!-- LISTINGS_{kind.upper()}_END -->"
    try:
        with open(path, encoding="utf-8") as f:
            xml = f.read()
    except FileNotFoundError:
        return 0
    urls = [e for e in entries if is_indexable(e)]
    body = "\n".join(
        f"  <url><loc>{SITE}/{e['slug']}</loc><lastmod>{e.get('enriched') or e['found_date']}</lastmod><changefreq>weekly</changefreq><priority>0.6</priority></url>"
        for e in urls)
    block = f"{start}\n{body}\n  {end}" if body else f"{start}\n  {end}"
    if start in xml:
        xml = re.sub(re.escape(start) + r".*?" + re.escape(end), lambda m: block, xml, flags=re.S)
    else:
        xml = xml.replace("</urlset>", f"  {block}\n</urlset>")
    with open(path, "w", encoding="utf-8") as f:
        f.write(xml)
    return len(urls)
