#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
IN—FORM—ARCHITEKTI — generátor statického webu.

Čte data z CSV (data/*.csv — export z Google Sheetu) a obrazy ze složek
(obrazky/…), generuje hotový web do složky site/.

Spuštění:  python3 generator/build.py
Vše ostatní (CSS, fonty, chování) je zabudováno zde a v šabloně.
"""

import csv, os, html, shutil, re, json, urllib.parse
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
IMG  = ROOT / "obrazky"
OUT  = ROOT / "site"

# ------- konfigurace webu -------
DOMENA   = "https://informarchitekti.cz"      # kanonická adresa
IMG_EXT  = (".jpg", ".jpeg", ".jfif", ".png", ".webp", ".avif", ".mp4", ".webm", ".gif")
VIDEO_EXT= (".mp4", ".webm")

# ---------------------------------------------------------------------------
# načtení dat
# ---------------------------------------------------------------------------
def read_csv(name):
    path = DATA / f"{name}.csv"
    if not path.exists():
        return []
    with open(path, encoding="utf-8-sig") as f:   # utf-8-sig = odstraní BOM z Googlu
        rows = list(csv.DictReader(f))
    # normalizace klíčů: ořez mezer a BOM, sjednocení
    clean = []
    for r in rows:
        clean.append({(k or "").strip().lstrip("\ufeff"): (v if v is not None else "")
                      for k, v in r.items()})
    print(f"  [data] {name}.csv: {len(clean)} řádků, sloupce: {list(clean[0].keys()) if clean else '—'}")
    return clean

def truthy(v):
    return str(v).strip().upper() in ("ANO", "YES", "1", "TRUE", "X")

def load_projects(csvname, folder):
    rows = read_csv(csvname)
    out = []
    for r in rows:
        if not r.get("slug"): continue
        if r.get("publikovat") and not truthy(r["publikovat"]): continue
        slug = r["slug"].strip()
        out.append({
            "slug": slug,
            "nazev": (r.get("nazev_cz") or "").strip(),
            "lokalita": (r.get("lokalita") or "").strip(),
            "rok": (r.get("rok") or "").strip().replace(".0",""),
            "typ": (r.get("typ") or "").strip(),
            "faze": (r.get("faze") or "").strip(),
            "charakter": (r.get("charakter") or "").strip(),
            "anotace": (r.get("anotace_cz") or "").strip(),
            "seo": (r.get("seo_popis_cz") or "").strip(),
            "slozka": (r.get("slozka_obrazu") or slug).strip(),
            "foto": (r.get("autor_fotografii") or "").strip(),
            # spolupráce - název sloupce s diakritikou i bez, velikost písmen nevadí
            "spoluprace": next((str(v).strip() for k, v in r.items()
                                if k.lower() in ("spoluprace", "spolupráce") and str(v).strip()), ""),
            "poradi": r.get("poradi") or "999",
            "images": gather_images(folder, (r.get("slozka_obrazu") or slug).strip()),
        })
    out.sort(key=lambda p: (int(re.sub(r"\D","",p["poradi"]) or 999)))
    return out

def gather_images(folder, slozka):
    """Seznam obrazů ve složce projektu + popisky z popisky.txt."""
    d = IMG / folder / slozka
    captions, weaves = parse_popisky(d / "popisky.txt")
    files = []
    if d.exists():
        for fn in sorted(os.listdir(d)):
            if fn.lower().endswith(IMG_EXT):
                num = re.sub(r"\D", "", os.path.splitext(fn)[0])[:2] or None
                files.append({"file": fn, "num": num,
                              "video": fn.lower().endswith(VIDEO_EXT),
                              "cap": captions.get(num, "")})
    # fallback: nejsou-li fyzické soubory, vytvoř 3 placeholdery, ať web žije
    if not files:
        for i in range(1, 4):
            n = f"{i:02d}"
            files.append({"file": None, "num": n, "video": False, "cap": captions.get(n, "")})
    return {"files": files, "weaves": weaves}

def parse_popisky(path):
    """[01] -> první řádek = hlavička (caption/alt), zbytek = vpletený text."""
    captions, weaves = {}, {}
    if not path.exists():
        return captions, weaves
    blocks = re.split(r"\n(?=\[\d+\])", path.read_text(encoding="utf-8").strip())
    for b in blocks:
        m = re.match(r"\[(\d+)\]\s*(.*)", b, re.S)
        if not m: continue
        num = m.group(1)
        body = [l.rstrip() for l in m.group(2).splitlines() if l.strip()]
        if body:
            captions[num] = body[0]
            if len(body) > 1:
                weaves[num] = " ".join(body[1:])
    return captions, weaves

def load_news(rows):
    """Inkubátor v novinkové podobě (datum/stitek/titulek/text/obraz/projekt_slug)."""
    out = []
    for r in rows:
        if r.get("publikovat") and not truthy(r["publikovat"]): continue
        tit = (r.get("titulek_cz") or "").strip()
        if not tit and not (r.get("text_cz") or "").strip(): continue
        out.append({
            "datum": (r.get("datum") or "").strip(),
            "stitek": (r.get("stitek") or "").strip(),
            "titulek": tit,
            "text": (r.get("text_cz") or "").strip(),
            "obraz": (r.get("obraz") or "").strip(),
            "projekt": (r.get("projekt_slug") or "").strip(),
        })
    return out


def load_settings():
    return {r["klic"]: (r.get("hodnota_cz") or "").strip()
            for r in read_csv("nastaveni") if r.get("klic")}

def filename_parts(fn):
    """Název souboru bez přípony rozdělený podle '_' na řádky, přesně v té
    velikosti písmen, v jaké je pojmenovaný soubor (žádné vynucené malé/velké).
    Jiné znaky (pomlčky, mezery, čísla, diakritika) se v rámci řádku nemění."""
    stem = os.path.splitext(fn)[0]
    return [part for part in stem.split("_") if part]

def load_backgrounds():
    # titulky z listu POZADI, klíčované názvem souboru (volitelné)
    caps = {}
    for r in read_csv("pozadi"):
        f = (r.get("soubor") or "").strip()
        if f:
            caps[os.path.basename(f)] = (r.get("titulek_cz") or "").strip()
    # pozadí = vše, co je fyzicky ve složce obrazky/pozadi
    d = IMG / "pozadi"
    out = []
    if d.exists():
        for fn in sorted(os.listdir(d)):
            if fn.lower().endswith(IMG_EXT):
                is_video = fn.lower().endswith(VIDEO_EXT)
                # text uprostřed: přednost má titulek z listu POZADI, když tam obrázek
                # není (nebo má titulek prázdný), použije se název souboru. V obou
                # případech se řádky dělí podle "_". U videí bez titulku v tabulce se
                # název souboru nevypisuje.
                tab = caps.get(fn, "")
                if tab:
                    parts = [x.strip() for x in tab.split("_") if x.strip()]
                else:
                    parts = [] if is_video else filename_parts(fn)
                out.append({"file": f"pozadi/{fn}", "video": is_video, "name_parts": parts})
    print(f"  [pozadi] {len(out)} souborů použito jako pozadí")
    return out

# ---------------------------------------------------------------------------
# stavební kameny šablony
# ---------------------------------------------------------------------------
def e(s): return html.escape(s or "", quote=True)

def ebr(s):
    """Jako e(), ale ponechá ručně zapsané <br> (i <br/>, <br />) jako zalomení
    řádku. Do textu v tabulce lze tedy napsat <br> a určit, kde se řádek zlomí."""
    return re.sub(r"&lt;br\s*/?&gt;", "<br>", e(s))

CSS = (ROOT / "generator" / "styl.css").read_text(encoding="utf-8")

# skript kříže-kurzoru a společná PALETA - vkládá se do hlavičky každé stránky
CURSOR_JS = "\n<script>\n// PALETA - náhodné barvy pro (1) obdélník přes logo na titulní straně a\n// (2) kříž-kurzor nad odkazem. Barvy klidně přepiš / přidej / uber.\nvar PALETA=['#DDA5B6','#F2CC8C','#F1E6C1','#3F6A8A','#4D5E72','#FFA94D','#FF6F67','#F354A9','#FA2577','#F9B235','#38CEAC','#54D6DE','#7B8BFF','#660EF7','#9AB2C4','#F0B4D6','#E7C2D1','#E7B5F8','#F5F5E0','#ECECDC','#AADC9E','#FDB84B','#E07D3E','#351E1C','#000A5C'];\n// KURZOR-KŘÍŽ: místo šipky myši se zobrazuje rovnoramenný kříž z tenkých linek\n// (jako na pihlmann.dk). SIZE = délka ramene kříže od konce ke konci,\n// LINE = tloušťka linky. Střed kříže = bod, kam se kliká.\n// Barva = barva písma (šedá #4A4A4A; na titulní straně se řídí jasem obrazu\n// stejně jako text). Nad aktivním odkazem kříž změní barvu na náhodnou z PALETY.\n// Jen pro počítač s myší - na dotykových zařízeních se nic nemění.\n(function(){\n  if(!window.matchMedia || !matchMedia('(hover:hover) and (pointer:fine)').matches) return;\n  var SIZE=90, LINE=2.4, GREY='#4A4A4A', dot=null, link=null, linkColor='';\n  function init(){\n    // vzhled kříže je přímo tady ve skriptu, aby fungoval vždy, i kdyby\n    // styl.css na webu byl jiné (starší) verze\n    var st=document.createElement('style');\n    st.textContent='html.kurzor-bod, html.kurzor-bod *{cursor:none !important}'+\n      '#kurzor{position:fixed;left:0;top:0;width:calc('+SIZE+'*var(--u,1px));height:calc('+SIZE+'*var(--u,1px));color:'+GREY+';'+\n      'background:linear-gradient(currentColor,currentColor) center/calc('+LINE+'*var(--u,1px)) 100% no-repeat,'+\n      'linear-gradient(currentColor,currentColor) center/100% calc('+LINE+'*var(--u,1px)) no-repeat;'+\n      'pointer-events:none;z-index:2147483647;opacity:0;margin:0;padding:0;'+\n      'transition:color .15s ease,opacity .2s ease;will-change:transform}';\n    document.head.appendChild(st);\n    dot=document.createElement('div'); dot.id='kurzor'; dot.setAttribute('aria-hidden','true');\n    document.body.appendChild(dot);\n    document.documentElement.classList.add('kurzor-bod');\n  }\n  function baseColor(el){\n    var v=el && el.closest && el.closest('#vstup');\n    return v ? getComputedStyle(v).color : GREY;\n  }\n  function randomColor(){\n    var c, n=0;\n    do{ c=PALETA[Math.floor(Math.random()*PALETA.length)]; n++; }\n    while(n<20 && (c===linkColor || c===window.lastBrandColor));   // jiná než minule a než obdélník loga\n    return c;\n  }\n  document.addEventListener('mousemove',function(ev){\n    if(!dot) init();\n    dot.style.transform='translate('+(ev.clientX-dot.offsetWidth/2)+'px,'+(ev.clientY-dot.offsetHeight/2)+'px)';\n    dot.style.opacity='1';\n    var a=ev.target.closest ? ev.target.closest('a[href],button,[role=button],summary,label') : null;\n    if(a!==link){ link=a; if(a) linkColor=randomColor(); }\n    dot.style.color = link ? linkColor : baseColor(ev.target);\n  },{passive:true});\n  document.addEventListener('mouseout',function(ev){ if(!ev.relatedTarget && dot) dot.style.opacity='0'; });\n})();\n</script>"

# Google Analytics (GA4) - měřicí značka, vkládá se do hlavičky každé stránky.
# ID měření najdeš v Analytics: Administrátor → Datové streamy → informarchitekti.cz
GA_ID = "G-C35JR8P8WY"
GA_JS = f"""
<!-- Google tag (gtag.js) -->
<script async src="https://www.googletagmanager.com/gtag/js?id={GA_ID}"></script>
<script>
  window.dataLayer = window.dataLayer || [];
  function gtag(){{dataLayer.push(arguments);}}
  gtag('js', new Date());
  gtag('config', '{GA_ID}');
</script>""" if GA_ID else ""

def head(title, desc, canonical, depth, jsonld=None):
    root = "../" * depth
    ld = f'\n<script type="application/ld+json">{json.dumps(jsonld, ensure_ascii=False)}</script>' if jsonld else ""
    return f"""<!DOCTYPE html>
<html lang="cs">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0, viewport-fit=cover">{GA_JS}
<title>{e(title)}</title>
<meta name="description" content="{e(desc)}">
<link rel="canonical" href="{canonical}">
<meta property="og:title" content="{e(title)}">
<meta property="og:description" content="{e(desc)}">
<meta property="og:type" content="website">
<meta name="theme-color" content="#0a0a0a">
<link rel="icon" type="image/svg+xml" href="{root}favicon.svg">
<link rel="preload" as="font" type="font/woff" href="{root}fonty/Ciutadella-Regular.woff" crossorigin>
<link rel="preload" as="font" type="font/woff" href="{root}fonty/Ciutadella-SemiBold.woff" crossorigin>
<link rel="preload" as="font" type="font/woff" href="{root}fonty/Ciutadella-Medium.woff" crossorigin>
<link rel="stylesheet" href="{root}fonty/fonty.css">
<style>{CSS}</style>{CURSOR_JS}{ld}
</head>
<body>"""

FOOT = "\n</body>\n</html>\n"

def brand_html(anim=False, cover=False):
    """Logo IN—FORM—ARCHITEKTI. Dva nedělitelné bloky + <wbr>: na širokém okně
    je logo na jednom řádku, na úzkém telefonu se zalomí JEN za druhou pomlčkou,
    nikdy uprostřed slova. anim=True přidá animaci vysunutí pomlček (titulní strana).
    cover=True přidá překryvný obdélník (.cover) pro efekt na titulní straně -
    po najetí myší text zmizí pod plnou barvou (barvu vybírá JS z palety)."""
    d1 = '<span class="dash">\u2014</span>' if anim else "\u2014"
    d2 = '<span class="dash2">\u2014</span>' if anim else "\u2014"
    cov = '<span class="cover" aria-hidden="true"></span>' if cover else ""
    return (f'<span class="bl">IN{d1}FORM{d2}</span><wbr>'
            f'<span class="bl">ARCHITEKTI</span>{cov}')

def bar(active, depth):
    root = "../" * depth
    items = [("projekty","PROJEKTY","projekty/"),
             ("kontakt","KONTAKT","kontakt/")]
    links = "".join(
        f'<a href="{root}{href}" class="{"act" if k==active else ""}">{lbl}</a>'
        for k,lbl,href in items)
    return f"""<header class="bar meta">
  <a class="home display" href="{root}">{brand_html()}</a>
  <nav>{links}</nav>
</header>"""

def ph(kind, cls, num=None, src=None, root=""):
    """Obraz nebo placeholder. src=None -> šedý placeholder s číslem."""
    inner = f'<div class="inner">{e(num or "")}</div>'
    if src:
        if src.lower().endswith(VIDEO_EXT):
            return f'<div class="ph {cls}"><video class="media" src="{root}{src}" autoplay muted loop playsinline></video></div>'
        return f'<div class="ph {cls}"><img class="media" loading="lazy" src="{root}{src}" alt="{e(kind)}"></div>'
    return f'<div class="ph {cls}">{inner}</div>'

# ---------------------------------------------------------------------------
# galerie + detail projektu (rytmus obrazů + vpletené texty)
# ---------------------------------------------------------------------------
RATIOS = ["r43", "r34", "r34", "r43", "r32", "r34"]

def gallery_html(p, root):
    imgs = p["images"]["files"]
    weaves = p["images"]["weaves"]
    parts = []
    used_weaves = set()
    for i, im in enumerate(imgs):
        ratio = "r43" if i == 0 else RATIOS[i % len(RATIOS)]
        wide = ' class="wide"' if (i == 0 or ratio == "r32") else ""
        src = f'obrazky/{p["_folder"]}/{p["slozka"]}/{im["file"]}' if im["file"] else None
        cap = f'<figcaption>{e(im["cap"])}</figcaption>' if im["cap"] else ""
        parts.append(f'<figure{wide}>{ph(im["cap"], ratio, im["num"], src, root)}{cap}</figure>')
        # vpletený text po obrazu, k jehož číslu patří
        if im["num"] in weaves and im["num"] not in used_weaves:
            used_weaves.add(im["num"])
            parts.append(f'<div class="weave"><p class="body-t">{e(weaves[im["num"]])}</p></div>')
    # vpletené texty bez odpovídajícího obrazu doplň na konec
    for num, txt in weaves.items():
        if num not in used_weaves:
            parts.append(f'<div class="weave"><p class="body-t">{e(txt)}</p></div>')
    return '<div class="gal">' + "".join(parts) + "</div>"

def detail_block(p, root, is_ink=False, is_main=False):
    # is_main=True jen pro první (rozkliknutý) projekt na stránce - ten odpovídá
    # kanonické URL, a proto má jediné <h1>. Ostatní projekty zobrazené pod ním
    # (rotace zbytku skupiny + druhá skupina) jsou podřazené <h2>, aby na stránce
    # bylo vždy přesně jedno <h1>.
    tag = "h1" if is_main else "h2"
    eyebrow = '<p class="meta ink-eyebrow">INKUBÁTOR</p>' if is_ink else ""
    params = [("Místo", p["lokalita"]), ("Typ", p["typ"]), ("Fáze", p["faze"]),
              ("Charakter", p["charakter"]),
              ("Spolupráce", p.get("spoluprace", "")), ("Foto", p["foto"])]
    # Rok se v parametrech detailu záměrně nezobrazuje (zůstává jen na kartě v přehledu)
    # více jmen v jedné buňce: každé na nový řádek (Alt+Enter v tabulce) nebo <br>
    phtml = "".join(f'<div><div class="k">{e(k)}</div><div>{ebr(v).replace(chr(10), "<br>")}</div></div>'
                    for k, v in params if v)
    return f"""<article class="proj" id="proj-{e(p['slug'])}">
  {eyebrow}<div class="detail-head"><{tag} class="h-page display">{e(p['nazev'])}</{tag}></div>
  <div class="params meta">{phtml}</div>
  <p class="body-t">{e(p['anotace'])}</p>
  {gallery_html(p, root)}
</article>"""

def jsonld_project(p):
    return {"@context":"https://schema.org","@type":"CreativeWork",
            "name":p["nazev"],"creator":{"@type":"Organization","name":"IN—FORM—ARCHITEKTI"},
            "locationCreated":p["lokalita"],"dateCreated":p["rok"],
            "description":p["seo"] or p["anotace"][:155]}

# ---------------------------------------------------------------------------
# stránky
# ---------------------------------------------------------------------------
def write(path_parts, content):
    out = OUT.joinpath(*path_parts)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(content, encoding="utf-8")

def page_vstup(cfg, backs):
    name = cfg.get("nazev_atelieru", "IN—FORM—ARCHITEKTI")
    intro = cfg.get("uvodni_text", "")
    data = [{"src": (b["file"] if b["file"].startswith("http") else urllib.parse.quote(f'obrazky/{b["file"]}', safe="/")),
             "video": b["video"], "parts": b["name_parts"]} for b in backs]
    # Logo je pevná značka: na titulní straně se sází vždy stejně jako v liště
    # podstránek (dlouhé pomlčky, nedělitelné bloky, barevný efekt po najetí myší).
    # Dříve se při jiné pomlčce v tabulce (– nebo -) vypsal jen holý text -> logo
    # mělo jinou podobu a zmizel barevný efekt. Hodnota z tabulky se teď používá
    # jen pro titulek okna prohlížeče a krátké/dlouhé pomlčky se v ní sjednotí.
    name = re.sub(r"\s*[-\u2010-\u2015]\s*", "\u2014", name)
    brand = brand_html(anim=True, cover=True)
    intro_html = f'<p class="intro body-t">{ebr(intro)}</p>' if intro else ""
    return head(name, cfg.get("medailon","")[:155], DOMENA+"/", 0) + f"""
<section id="vstup" title="Klikněte pro další obraz">
  <div class="bg" id="bg"></div>
  <h1><a class="brand display" href="projekty/" id="brandLink">{brand}</a></h1>
  <p class="filename display" id="fname"></p>
  <div class="corner">{intro_html}</div>
  <a class="kontakt-bod" href="kontakt/" aria-label="Kontakt" title="Kontakt"><span></span></a>
</section>
<style>
/* BÍLÁ TEČKA uprostřed titulní strany = přímý odkaz na KONTAKT.
   Tečka má průměr 16 px (původní velikost bodu-kurzoru). Klikací plocha (celý odkaz) má
   DVOJNÁSOBNOU PLOCHU tečky: průměr 16 px × √2 ≈ 22,6 px. Pro větší
   klikací plochu stačí zvýšit --kb-hit (např. 32px = dvojnásobný průměr). */
#vstup .kontakt-bod{{--kb-dot:calc(16*var(--u));--kb-hit:calc(var(--kb-dot) * 1.4142);
  position:absolute;left:50%;top:50%;width:var(--kb-hit);height:var(--kb-hit);
  transform:translate(-50%,-50%);border-radius:50%;z-index:3;
  display:flex;align-items:center;justify-content:center;cursor:pointer}}
#vstup .kontakt-bod span{{display:block;width:var(--kb-dot);height:var(--kb-dot);
  border-radius:50%;background:currentColor;pointer-events:none;transition:background-color .12s ease}}
/* tečka má STEJNÁ PRAVIDLA jako logo IN—FORM—ARCHITEKTI:
   - barva = barva textu (světlá na tmavém obraze, tmavá na světlém), dědí se z #vstup
   - po najetí myší i při probliknutí před psaním textu dostane barvu z PALETY,
     při probliknutí přesně stejnou jako obdélník přes logo */
#vstup .kontakt-bod{{color:inherit}}
#vstup .kontakt-bod:hover span,#vstup .kontakt-bod:focus-visible span,
#vstup .kontakt-bod.flash span{{background:var(--kb-barva,currentColor)}}
#vstup .kontakt-bod{{transition:opacity .2s ease}}
/* během psaného textu (třída .pise z JS) je tečka skrytá a neklikací */
#vstup.pise .kontakt-bod{{opacity:0;pointer-events:none}}
</style>
<script>
const B={json.dumps(data, ensure_ascii=False)};
let i = B.length ? Math.floor(Math.random()*B.length) : -1;
const vstup=document.getElementById('vstup'), bg=document.getElementById('bg'), fname=document.getElementById('fname');
const TYPE_MS=90, PRE_PAUSE_MS=5000, HOLD_MS=2000;
// PALETA (barvy obdélníku přes logo i kříže-kurzoru) je jedna pro celý web -
// je v hlavičce každé stránky, viz CURSOR_JS na začátku build.py.
(function(){{
  var bl=document.getElementById('brandLink'); if(!bl) return;
  var cover=bl.querySelector('.cover'); if(!cover) return;
  var last=-1;
  function pick(){{ var j; do{{ j=Math.floor(Math.random()*PALETA.length); }}while(PALETA.length>1 && j===last); last=j; cover.style.background=PALETA[j]; window.lastBrandColor=PALETA[j]; }}
  window.pickBrandColor=pick;          // používá i problik loga před psaním textu
  var kb=document.querySelector('#vstup .kontakt-bod');
  if(kb){{ var kbPick=function(){{ pick(); kb.style.setProperty('--kb-barva', window.lastBrandColor); }};
    kb.addEventListener('mouseenter',kbPick); kb.addEventListener('focusin',kbPick); }}
  bl.addEventListener('mouseenter',pick);
  bl.addEventListener('focusin',pick);
}})();

let seq=0;
function fallback(){{bg.style.backgroundImage='';bg.style.background='linear-gradient(160deg,#3d3d3d,#141414)';bg.innerHTML='';}}
// barva VEŠKERÉHO textu na titulní straně (logo, středový text, popisek...) se řídí
// jasem právě zobrazeného obrazu: světlá #F7F7F7 na tmavém obraze, tmavá #4A4A4A na
// světlém. Nastavuje se na celou sekci #vstup, aby se všechny texty přepnuly společně.
function pickTextColor(img){{
  try{{
    var cw=32, ch=32;
    var c=document.createElement('canvas'); c.width=cw; c.height=ch;
    var ctx=c.getContext('2d');
    var iw=img.naturalWidth||img.width, ih=img.naturalHeight||img.height;
    var cropW=iw*0.6, cropH=ih*0.6, sx=(iw-cropW)/2, sy=(ih-cropH)/2;
    ctx.drawImage(img, sx, sy, cropW, cropH, 0, 0, cw, ch);
    var d=ctx.getImageData(0,0,cw,ch).data, sum=0, n=0;
    for(var k=0;k<d.length;k+=4){{ sum+=0.2126*d[k]+0.7152*d[k+1]+0.0722*d[k+2]; n++; }}
    vstup.style.color = (sum/n) > 175 ? '#4A4A4A' : '#F7F7F7';
  }}catch(e){{ vstup.style.color = '#F7F7F7'; }}
}}
// psací stroj: pro každý zobrazený obraz zvlášť. Přepnutí na jiný obraz (klik i nové
// načtení) okamžitě zruší běžící sekvenci a smaže text; pro nový obraz jede pravidlo znovu:
// 5 s pauza -> napsání po písmenech -> 2 s pauza -> smazání najednou.
function typeParts(parts, wi, ci, mySeq, done, span){{
  if(mySeq!==seq) return;               // mezitím se přepnul obraz - přestat
  if(wi>=parts.length){{done();return;}}
  const word=parts[wi];
  if(ci===0){{
    // každý úsek (mezi "_") dostane vlastní nedělitelný blok - zalomit řádek
    // smí jedině naše <br>, nikdy mezera/pomlčka uvnitř úseku
    if(wi>0) fname.appendChild(document.createElement('br'));
    span=document.createElement('span');
    span.className='w';
    fname.appendChild(span);
  }}
  if(ci<word.length){{
    span.appendChild(document.createTextNode(word[ci]));
    setTimeout(function(){{typeParts(parts,wi,ci+1,mySeq,done,span);}}, TYPE_MS);
  }} else {{
    typeParts(parts,wi+1,0,mySeq,done,span);
  }}
}}
// PROBLIK LOGA: po 5 s pauze se přes nápis IN—FORM—ARCHITEKTI na chvíli objeví
// barevný obdélník (náhodná barva z PALETY) - stejný jako po najetí myší - aby bylo
// zřejmé, že logo je odkaz. Hned po problikutí začne psaní textu.
const FLASH_MS=600;
function flashBrand(mySeq, done){{
  var bl=document.getElementById('brandLink');
  if(!bl || !window.pickBrandColor){{ done(); return; }}
  window.pickBrandColor();
  var kb=document.querySelector('#vstup .kontakt-bod');
  if(kb){{ kb.style.setProperty('--kb-barva', window.lastBrandColor); kb.classList.add('flash'); }}
  bl.classList.add('flash');
  setTimeout(function(){{ bl.classList.remove('flash'); if(kb) kb.classList.remove('flash'); if(mySeq===seq) done(); }}, FLASH_MS);
}}
function scheduleTyping(p, mySeq){{
  setTimeout(function(){{
    if(mySeq!==seq) return;
    flashBrand(mySeq, function(){{
      if(p.video || !p.parts || !p.parts.length) return;   // u videa jen problik, bez textu
      vstup.classList.add('pise');          // během psaného textu se tečka-odkaz skryje
      typeParts(p.parts, 0, 0, mySeq, function(){{
        if(mySeq!==seq) return;
        setTimeout(function(){{ if(mySeq===seq){{ fname.textContent=''; vstup.classList.remove('pise'); }} }}, HOLD_MS);
      }});
    }});
  }}, PRE_PAUSE_MS);
}}
function show(){{
  const mySeq=++seq;
  fname.textContent='';                 // okamžitý reset při každém přepnutí/načtení
  vstup.classList.remove('pise');       // text zmizel -> tečka-odkaz je zase vidět
  vstup.querySelectorAll('.flash').forEach(function(el){{ el.classList.remove('flash'); }});  // přerušit problik
  vstup.style.color='#F7F7F7';          // výchozí, dokud se nezjistí jas nového obrazu
  if(i<0){{fallback();return;}}
  const p=B[i];
  if(p.video){{bg.style.background='#141414';bg.innerHTML='';var v=document.createElement('video');v.className='media';v.src=p.src;v.autoplay=v.muted=v.loop=v.playsInline=true;v.onerror=fallback;bg.appendChild(v);scheduleTyping(p,mySeq);}}
  else{{fallback();var im=new Image();im.onload=function(){{bg.innerHTML='';bg.style.backgroundImage='url('+p.src+')';bg.style.backgroundSize='cover';bg.style.backgroundPosition='center';pickTextColor(im);scheduleTyping(p,mySeq);}};im.onerror=function(){{fallback();scheduleTyping(p,mySeq);}};im.src=p.src;}}
}}
show();
// přepínání obrazů: krok +1 = další, -1 = předchozí (dokola)
function go(step){{ if(B.length>1){{ i=(i+step+B.length)%B.length; show(); }} }}
let swiped=false;
// KLIK: obrazovka je rozdělená napůl - klik do pravé poloviny = další obraz,
// do levé poloviny = předchozí. Kurzor ukazuje šipkou, kam klik povede.
document.getElementById('vstup').addEventListener('click',function(ev){{
  if(swiped){{ swiped=false; return; }}  // klik vyvolaný koncem přejetí prstem ignorovat
  if(ev.target.closest('#brandLink') || ev.target.closest('.kontakt-bod')) return;   // odkazy nepřepínají obraz
  go(ev.clientX < window.innerWidth/2 ? -1 : 1);
}});
vstup.addEventListener('mousemove',function(ev){{
  vstup.classList.toggle('vlevo', ev.clientX < window.innerWidth/2);
}});
// DOTYK (tablet, telefon): přejetí prstem doleva = další obraz, doprava = předchozí.
// Za přejetí se počítá pohyb aspoň 40 px převážně do strany; krátké klepnutí
// dál funguje jako klik (další obraz), klepnutí na logo dál otevírá web.
(function(){{
  var x0=null, y0=null, t0=0;
  vstup.addEventListener('touchstart',function(ev){{
    if(ev.touches.length!==1){{ x0=null; return; }}
    x0=ev.touches[0].clientX; y0=ev.touches[0].clientY; t0=Date.now();
  }},{{passive:true}});
  vstup.addEventListener('touchend',function(ev){{
    if(x0===null) return;
    var t=ev.changedTouches[0], dx=t.clientX-x0, dy=t.clientY-y0;
    x0=null;
    if(Math.abs(dx)>=40 && Math.abs(dx)>Math.abs(dy)*1.2 && Date.now()-t0<800){{
      swiped=true; setTimeout(function(){{ swiped=false; }}, 400);
      go(dx<0 ? 1 : -1);
    }}
  }},{{passive:true}});
}})();
// KLÁVESNICE (počítač): šipka vpravo = další obraz, vlevo = předchozí
document.addEventListener('keydown',function(ev){{
  if(ev.key==='ArrowRight') go(1);
  else if(ev.key==='ArrowLeft') go(-1);
}});
</script>""" + FOOT

def page_rozcestnik(cfg):
    return head("IN—FORM—ARCHITEKTI", cfg.get("medailon","")[:155], DOMENA+"/rozcestnik/", 1) + f"""
<section id="rozcestnik">
  <h1><a class="brand-s display" href="../">{brand_html()}</a></h1>
  <nav>
    <a class="display" href="../onas/"><span class="pre">—</span>O NÁS</a>
    <a class="display" href="../projekty/"><span class="pre">—</span>PROJEKTY</a>
    <a class="display" href="../kontakt/"><span class="pre">—</span>KONTAKT</a>
  </nav>
  <div class="foot meta"><span>Praha</span><span>50.0755 N · 14.4378 E</span></div>
</section>""" + FOOT

def card(p, root, base):
    ratio = "r43"
    im = p["images"]["files"][0]
    src = f'obrazky/{p["_folder"]}/{p["slozka"]}/{im["file"]}' if im["file"] else None
    tag = " · ".join(x for x in (p["typ"], p["faze"], p["charakter"]) if x)
    loc = " · ".join(x for x in (p["lokalita"], p["rok"]) if x)
    return f"""<a class="card" href="{root}{base}/{e(p['slug'])}/">
  {ph(p['nazev'], ratio, im['num'], src, root)}
  <p class="tag meta">{e(tag)}</p>
  <h3 class="display">{e(p['nazev'])}</h3>
  <p class="loc meta">{e(loc)}</p>
  <p class="txt body-t">{e(p['anotace'][:180])}</p>
</a>"""

def page_projekty(cfg, projekty):
    medailon = cfg.get("medailon", "")
    cards = "".join(card(p, "../", "projekty") for p in projekty)
    med = f"""<div class="medailon">
      {ph("Ateliér","r34", None, ("../obrazky/"+cfg['medailon_foto']) if (cfg.get('medailon_foto') and (IMG/cfg['medailon_foto']).exists()) else None, "")}
      <div class="txt"><h2 class="h-page display">Ateliér</h2><p class="body-t">{e(medailon)}</p></div>
    </div>""" if medailon else ""
    body = f"""{bar("projekty",1)}
<div class="page">
  <h1 class="vh">Projekty</h1>
  {med}
  <div class="grid">{cards}</div>
</div>"""
    return head("Projekty — IN—FORM—ARCHITEKTI",
                "Realizace, projekty a studie ateliéru IN—FORM—ARCHITEKTI.",
                DOMENA+"/projekty/", 1) + body + FOOT

def page_stream(item, projekty, inkubator, group):
    """Detail: rozkliknutý první, pak zbytek skupiny (rotace), pak druhá skupina."""
    root = "../../"
    if group == "i":
        idx = [x["slug"] for x in inkubator].index(item["slug"])
        order = [(x, True) for x in inkubator[idx:] + inkubator[:idx]] + [(x, False) for x in projekty]
        back = ("../../inkubator/", "← zpět na inkubátor")
    else:
        idx = [x["slug"] for x in projekty].index(item["slug"])
        order = [(x, False) for x in projekty[idx:] + projekty[:idx]] + [(x, True) for x in inkubator]
        back = ("../../projekty/", "← všechny projekty")
    blocks = '<hr class="proj-sep">'.join(
        detail_block(x, root, is_ink, is_main=(idx == 0))
        for idx, (x, is_ink) in enumerate(order))
    body = f"""{bar("inkubator" if group=="i" else "projekty",2)}
<div class="page">
  <a class="back meta" href="{back[0]}">{back[1]}</a>
  {blocks}
</div>"""
    title = f'{item["nazev"]} — IN—FORM—ARCHITEKTI'
    desc = item["seo"] or item["anotace"][:155]
    canon = f'{DOMENA}/{"inkubator" if group=="i" else "projekty"}/{item["slug"]}/'
    return head(title, desc, canon, 2, jsonld_project(item)) + body + FOOT

def news_feed_html(items, root):
    arts = []
    for n in items:
        has_img = n["obraz"] and (IMG / n["obraz"]).exists()
        img = ph(n["titulek"], "r43", None, (n["obraz"] if has_img else None), root)
        tag = f'<p class="tag meta" style="margin-top:calc(14*var(--u))">{e(n["stitek"])}</p>' if n["stitek"] else ""
        date = f'<p class="date meta">{e(n["datum"])}</p>' if n["datum"] else ""
        link = (f'<p style="margin-top:calc(10*var(--u))"><a class="body-t" href="{root}projekty/{e(n["projekt"])}/">Projekt →</a></p>'
                if n["projekt"] else "")
        arts.append(f'<article>{img}{tag}<h3 class="display">{e(n["titulek"])}</h3>{date}'
                    f'<p class="body-t">{e(n["text"])}</p>{link}</article>')
    return '<div class="news">' + "".join(arts) + '</div>'


def page_inkubator(cfg, inkubator, inkubator_news):
    intro = '<p class="body-t intro-block">Rozpracované, experimentální a výzkumné práce ateliéru — prototypy, materiálové zkoušky, soutěžní návrhy.</p>'
    if inkubator:                       # projektová podoba listu
        inner = '<div class="grid">' + "".join(card(p, "../", "inkubator") for p in inkubator) + '</div>'
    else:                               # novinková podoba listu
        inner = news_feed_html(inkubator_news, "../")
    body = f"""{bar("inkubator",1)}
<div class="page">
  <h1 class="h-page display">Inkubátor</h1>
  {intro}
  {inner}
</div>"""
    return head("Inkubátor — IN—FORM—ARCHITEKTI",
                "Rozpracované a experimentální práce ateliéru IN—FORM—ARCHITEKTI.",
                DOMENA+"/inkubator/", 1) + body + FOOT

def page_text(cfg, active, title, key, fallback=""):
    txt = cfg.get(key, fallback)
    paras = "".join(f"<p>{e(l)}</p>" for l in txt.split("\n") if l.strip())
    body = f"""{bar(active,1)}
<div class="page"><h1 class="h-page display">{e(title)}</h1><div class="stack body-t">{paras}</div></div>"""
    return head(f"{title} — IN—FORM—ARCHITEKTI", txt[:155] or title, f"{DOMENA}/{active}/", 1) + body + FOOT

def page_kontakt(cfg):
    # Stránka obsahuje jen text adresy z tabulky (NASTAVENI -> kontakt_adresa).
    # Samostatné řádky E-mail / Telefon / IČ / Instagram se nevypisují - vše potřebné
    # je přímo v textu adresy. Nadpis "Kontakt" zůstává kvůli vyhledávačům (h1),
    # ale je neviditelný (viz .kontakt-h ve styl.css).
    # Na konci je pevně odkaz na platformu KvalitaMísta (kvalitamista.cz).
    adr = cfg.get("kontakt_adresa","").replace("\n","<br>")
    body = f"""{bar("kontakt",1)}
<div class="page">
<div class="stack body-t kontakt">
  <h1 class="kontakt-h">Kontakt</h1>
  <p>{adr}</p>
  <p class="kontakt-km"><a href="https://kvalitamista.cz" target="_blank" rel="noopener">KvalitaMísta</a> je naše nezávislá platforma pro obce a města, která pomáhá s analýzou místa a přípravou kvalitního zadání pro veřejný prostor a investice.</p>
</div></div>"""
    return head("Kontakt — IN—FORM—ARCHITEKTI", "Kontakt na ateliér IN—FORM—ARCHITEKTI.",
                DOMENA+"/kontakt/", 1) + body + FOOT

def sitemap(projekty, inkubator):
    urls = ["/", "/projekty/", "/inkubator/", "/onas/", "/kontakt/", "/jobs/", "/projektove-rizeni/"]
    urls += [f"/projekty/{p['slug']}/" for p in projekty]
    urls += [f"/inkubator/{p['slug']}/" for p in inkubator]
    body = "".join(f"<url><loc>{DOMENA}{u}</loc></url>" for u in urls)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>'

# ---------------------------------------------------------------------------
# build
# ---------------------------------------------------------------------------
def main():
    if OUT.exists(): shutil.rmtree(OUT)
    OUT.mkdir(parents=True)

    cfg = load_settings()
    projekty = load_projects("projekty", "projekty")
    for p in projekty:  p["_folder"] = "projekty"

    ink_rows = read_csv("inkubator")
    ink_project_mode = bool(ink_rows) and ("slug" in ink_rows[0])
    if ink_project_mode:
        inkubator = load_projects("inkubator", "inkubator")
        for p in inkubator: p["_folder"] = "inkubator"
        inkubator_news = []
        print(f"  [inkubator] projektový režim: {len(inkubator)} položek")
    else:
        inkubator = []
        inkubator_news = load_news(ink_rows)
        print(f"  [inkubator] novinkový režim: {len(inkubator_news)} položek")
    backs = load_backgrounds()

    write(["index.html"], page_vstup(cfg, backs))
    write(["projekty","index.html"], page_projekty(cfg, projekty))
    write(["inkubator","index.html"], page_inkubator(cfg, inkubator, inkubator_news))
    for p in projekty:
        write(["projekty", p["slug"], "index.html"], page_stream(p, projekty, inkubator, "p"))
    for p in inkubator:
        write(["inkubator", p["slug"], "index.html"], page_stream(p, projekty, inkubator, "i"))
    write(["onas","index.html"], page_text(cfg, "onas", "O nás", "onas_text",
          "Text o ateliéru doplňte v listu NASTAVENÍ (onas_text)."))
    write(["jobs","index.html"], page_text(cfg, "jobs", "Jobs", "jobs_text",
          "V tuto chvíli nenabíráme."))
    write(["kontakt","index.html"], page_kontakt(cfg))

    # kopie statiky
    shutil.copytree(ROOT / "fonty", OUT / "fonty")
    if IMG.exists(): shutil.copytree(IMG, OUT / "obrazky", dirs_exist_ok=True)
    # projektove rizeni (rozcestnik do aplikace v Apps Scriptu) -> informarchitekti.cz/projektove-rizeni/
    for slozka in ("projektove-rizeni", "kd"):   # kd/ = presmerovani ze stare adresy
        if (ROOT / slozka).exists(): shutil.copytree(ROOT / slozka, OUT / slozka)
    write(["sitemap.xml"], sitemap(projekty, inkubator))
    write(["robots.txt"], f"User-agent: *\nAllow: /\nSitemap: {DOMENA}/sitemap.xml\n")
    (OUT / ".nojekyll").write_text("")
    # favicon: signálně žlutý čtverec (barvu lze změnit níže)
    (OUT / "favicon.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32">'
        '<rect width="32" height="32" fill="#FFD400"/></svg>')
    # vlastní doména
    (OUT / "CNAME").write_text("informarchitekti.cz\n")

    print(f"Hotovo: {len(projekty)} projektů, {len(inkubator)} inkubátor. Web ve složce site/.")

if __name__ == "__main__":
    main()
