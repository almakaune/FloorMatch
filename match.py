"""Floor matcher: find the closest products in your local sample folders to a reference floor.

Reference can be any mix of:  --link URL   --photo FILE   --desc "text"
Database: folders like drflooring_sample/ and floorbank_sample/ (each has products.csv and images/).

Examples (run from the folder that holds the *_sample folders, at a normal Terminal prompt):
  python3 match.py --link "https://drflooring.ca/products/dansk-engineered-monterey-wb-evening-mist"
  python3 match.py --photo evening_mist.jpg --width 5 --thickness 0.5 --species "white oak"
  python3 match.py --desc "5 inch wide white oak engineered 1/2 inch wire brushed greige"

Setup once:  pip install pillow numpy requests
Output: match_results/report.html (open it), match_results/ranking.csv, and a summary in the terminal.

Colour is measured from product photos, so it is an on-screen estimate. Confirm with physical samples.
"""
import argparse, csv, glob, html, json, math, os, re, shutil, sys, urllib.parse, urllib.robotparser
import numpy as np
import requests
from PIL import Image, ImageOps

UA = {"User-Agent": "Mozilla/5.0 (compatible; personal-research-script)"}
SPECIES = ["white oak", "european oak", "red oak", "oak", "maple", "hickory", "walnut", "birch", "ash"]


# ---------- colour ----------
def to_lab(rgb01):
    lin = np.where(rgb01 <= 0.04045, rgb01 / 12.92, ((rgb01 + 0.055) / 1.055) ** 2.4)
    m = np.array([[0.4124564, 0.3575761, 0.1804375], [0.2126729, 0.7151522, 0.0721750], [0.0193339, 0.1191920, 0.9503041]])
    xyz = (lin @ m.T) / np.array([0.95047, 1.0, 1.08883])
    f = np.where(xyz > 0.008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return 116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])


def measure(path, crop=0.7):
    im = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    w, h = im.size
    cw, ch = int(w * crop), int(h * crop)
    l, t = (w - cw) // 2, (h - ch) // 2
    im = im.crop((l, t, l + cw, t + ch)).resize((128, 128))
    L, A, B = to_lab(np.asarray(im, dtype=float) / 255)
    return {"L": float(L.mean()), "a": float(A.mean()), "b": float(B.mean()), "sd": float(L.std())}


def de2000(p, q):
    L1, a1, b1, L2, a2, b2 = p["L"], p["a"], p["b"], q["L"], q["a"], q["b"]
    C1, C2 = math.hypot(a1, b1), math.hypot(a2, b2)
    Cb = (C1 + C2) / 2
    G = 0.5 * (1 - math.sqrt(Cb ** 7 / (Cb ** 7 + 25 ** 7)))
    a1p, a2p = (1 + G) * a1, (1 + G) * a2
    C1p, C2p = math.hypot(a1p, b1), math.hypot(a2p, b2)
    h1p = math.degrees(math.atan2(b1, a1p)) % 360 if (a1p or b1) else 0.0
    h2p = math.degrees(math.atan2(b2, a2p)) % 360 if (a2p or b2) else 0.0
    dLp, dCp = L2 - L1, C2p - C1p
    if C1p * C2p == 0:
        dhp = 0.0
    else:
        dh = h2p - h1p
        dhp = dh - 360 if dh > 180 else dh + 360 if dh < -180 else dh
    dHp = 2 * math.sqrt(C1p * C2p) * math.sin(math.radians(dhp / 2))
    Lbp, Cbp = (L1 + L2) / 2, (C1p + C2p) / 2
    if C1p * C2p == 0:
        hbp = h1p + h2p
    elif abs(h1p - h2p) <= 180:
        hbp = (h1p + h2p) / 2
    else:
        hbp = (h1p + h2p + 360) / 2 if h1p + h2p < 360 else (h1p + h2p - 360) / 2
    T = (1 - 0.17 * math.cos(math.radians(hbp - 30)) + 0.24 * math.cos(math.radians(2 * hbp))
         + 0.32 * math.cos(math.radians(3 * hbp + 6)) - 0.20 * math.cos(math.radians(4 * hbp - 63)))
    dth = 30 * math.exp(-(((hbp - 275) / 25) ** 2))
    Rc = 2 * math.sqrt(Cbp ** 7 / (Cbp ** 7 + 25 ** 7))
    Sl = 1 + 0.015 * (Lbp - 50) ** 2 / math.sqrt(20 + (Lbp - 50) ** 2)
    Sc, Sh = 1 + 0.045 * Cbp, 1 + 0.015 * Cbp * T
    Rt = -math.sin(math.radians(2 * dth)) * Rc
    return math.sqrt((dLp / Sl) ** 2 + (dCp / Sc) ** 2 + (dHp / Sh) ** 2 + Rt * (dCp / Sc) * (dHp / Sh))


def diff_words(ref, c):
    dl, da, db, ds = c["L"] - ref["L"], c["a"] - ref["a"], c["b"] - ref["b"], c["sd"] - ref["sd"]
    out = []
    if abs(dl) >= 1.5:
        out.append(f"{abs(dl):.1f} {'lighter' if dl > 0 else 'darker'}")
    if abs(db) >= 1.0:
        out.append(f"undertone {abs(db):.1f} {'warmer (more yellow)' if db > 0 else 'cooler (less yellow)'}")
    if abs(da) >= 1.0:
        out.append(f"{abs(da):.1f} {'redder' if da > 0 else 'greener'}")
    if abs(ds) >= 1.5:
        out.append(f"grain contrast {'higher' if ds > 0 else 'lower'}")
    return out or ["no clear difference in brightness, undertone or grain contrast"]


# ---------- specs ----------
def parse_specs(text):
    t = (text or "").replace("\\", "").replace("″", '"').replace("”", '"').replace("“", '"').replace("''", '"')
    vals = []
    for m in re.finditer(r'(?:(\d+)[\s-]+)?(\d+)/(\d+)\s*(?:"|in\b|inch(?:es)?)', t):
        vals.append((int(m.group(1) or 0) + int(m.group(2)) / int(m.group(3)), m.start()))
    t2 = re.sub(r'(?:(\d+)[\s-]+)?(\d+)/(\d+)\s*(?:"|in\b|inch(?:es)?)', " ", t)
    for m in re.finditer(r'(\d+(?:\.\d+)?)\s*(?:"|in\b|inch(?:es)?)', t2):
        vals.append((float(m.group(1)), m.start() + 10 ** 6))
    for m in re.finditer(r'(\d+(?:\.\d+)?)\s*mm', t):
        mm = float(m.group(1))
        if 8 <= mm <= 25:
            vals.append((mm / 25.4, m.start() + 2 * 10 ** 6))
    vals.sort(key=lambda x: x[1])
    width = next((v for v, _ in vals if 2.5 <= v <= 12.5), None)
    thick = next((v for v, _ in vals if 0.3 <= v <= 1.1), None)
    low = t.lower()
    species = next((s for s in SPECIES if s in low), None)
    return {"width": width, "thick": thick, "species": species}


def species_ok(a, b):
    if not a or not b or a == b:
        return True
    return "oak" in a and "oak" in b and "oak" in (a, b)


def thick_score(a, b):
    if a is None or b is None:
        return 50
    d = abs(a - b)
    return 100 if d < 0.01 else 75 if d <= 0.0626 else 40 if d <= 0.25 else 0


# ---------- reference ----------
def robots_ok(url):
    u = urllib.parse.urlparse(url)
    rp = urllib.robotparser.RobotFileParser(f"{u.scheme}://{u.netloc}/robots.txt")
    try:
        rp.read()
        return rp.can_fetch(UA["User-Agent"], url)
    except Exception:
        return True


def strip_html(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", s or "")).strip()


def fetch_link(url, out):
    u = urllib.parse.urlparse(url)
    base = f"{u.scheme}://{u.netloc}{u.path}"
    if not robots_ok(base):
        raise RuntimeError("That page is disallowed by the site's robots.txt. Use a photo and description instead.")
    title, text, img, price = "", "", "", None
    r = requests.get(base + ".js", headers=UA, timeout=30)
    if r.status_code in (403, 429):
        raise RuntimeError(f"Stopped: {r.status_code} from the site. Use a photo and description instead.")
    if r.ok and "json" in r.headers.get("content-type", ""):
        d = r.json()
        title = d.get("title", "")
        text = title + " " + strip_html(d.get("description", "")) + " " + " ".join(d.get("tags", []) if isinstance(d.get("tags"), list) else [])
        imgs = d.get("images", [])
        img = imgs[0] if imgs else ""
        if d.get("price") is not None:
            price = d["price"] / 100
    else:
        r = requests.get(base, headers=UA, timeout=30)
        r.raise_for_status()
        page = r.text
        g = lambda p: (re.search(p, page, re.I) or [None, ""])[1]
        title = html.unescape(g(r'<meta[^>]+property="og:title"[^>]+content="([^"]*)"') or g(r"<title>(.*?)</title>"))
        img = g(r'<meta[^>]+property="og:image"[^>]+content="([^"]*)"')
        text = title + " " + html.unescape(g(r'<meta[^>]+property="og:description"[^>]+content="([^"]*)"')) + " " + strip_html(page)[:3000]
    if img.startswith("//"):
        img = "https:" + img
    path = None
    if img:
        sep = "&" if "?" in img else "?"
        data = requests.get(img + sep + "width=900", headers=UA, timeout=30)
        if data.ok:
            path = os.path.join(out, "reference_image.jpg")
            open(path, "wb").write(data.content)
    return {"title": title, "text": text, "image": path, "price": price}


# ---------- database ----------
def load_db(folders):
    rows = []
    for fo in folders:
        p = os.path.join(fo, "products.csv")
        if not os.path.exists(p):
            print("No products.csv in", fo)
            continue
        for r in csv.DictReader(open(p, encoding="utf-8")):
            img = os.path.join(fo, "images", r.get("image_file", "")) if r.get("image_file") else ""
            text = " ".join(str(v) for v in r.values())
            sp = parse_specs(text)
            price = r.get("price_min") or r.get("price") or ""
            rows.append({"source": os.path.basename(fo), "id": r.get("id", ""), "title": r.get("title", ""),
                         "url": r.get("url", ""), "price": price, "stock": r.get("available") or r.get("stock", ""),
                         "image": img if img and os.path.exists(img) else "", **sp})
    return rows


# ---------- ranking ----------
def rank(spec, ref_lab, db, width_tol=0.5, crop=0.7, lab_cache=None):
    """Return (ranked, dropped). lab_cache: optional dict image_path -> lab, to avoid re-measuring."""
    ranked, dropped = [], 0
    for c in db:
        if not species_ok(spec["species"], c["species"]):
            dropped += 1; continue
        if spec["width"] and c["width"] and abs(c["width"] - spec["width"]) > width_tol + 1e-9:
            dropped += 1; continue
        flags = []
        if not c["width"]: flags.append("width unknown")
        if not c["species"]: flags.append("species unknown")
        if not c["thick"]: flags.append("thickness unknown")
        ts = thick_score(spec["thick"], c["thick"])
        ws = 100 if not (spec["width"] and c["width"]) else max(0, 100 - 100 * abs(c["width"] - spec["width"]) / (2 * width_tol))
        spec_score = 0.6 * ws + 0.4 * ts
        lab, de, col = None, None, None
        if ref_lab and c["image"]:
            try:
                if lab_cache is not None and c["image"] in lab_cache:
                    lab = lab_cache[c["image"]]
                else:
                    lab = measure(c["image"], crop)
                    if lab_cache is not None:
                        lab_cache[c["image"]] = lab
                de = de2000(ref_lab, lab)
                col = max(0.0, 100 - 8 * de)
            except Exception as e:
                flags.append("image unreadable")
        elif ref_lab:
            flags.append("no image")
        score = 0.75 * col + 0.25 * spec_score if col is not None else None
        ranked.append({**c, "lab": lab, "de": de, "col": col, "spec_score": spec_score, "score": score, "flags": flags})
    ranked.sort(key=lambda r: (r["score"] is None, -(r["score"] if r["score"] is not None else r["spec_score"])))
    return ranked, dropped


# ---------- main ----------
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--link"), ap.add_argument("--photo"), ap.add_argument("--desc")
    ap.add_argument("--width", type=float), ap.add_argument("--thickness", type=float), ap.add_argument("--species")
    ap.add_argument("--width-tol", type=float, default=0.5, help="inches either side (default 0.5)")
    ap.add_argument("--crop", type=float, default=0.7, help="centre fraction of each photo to measure (default 0.7)")
    ap.add_argument("--db", nargs="+"), ap.add_argument("--top", type=int, default=10)
    ap.add_argument("--out", default="match_results")
    a = ap.parse_args()
    if not (a.link or a.photo or a.desc):
        ap.error("give at least one of --link, --photo, --desc")
    os.makedirs(a.out + "/img", exist_ok=True)

    ref_text, ref_img, ref_title = (a.desc or ""), a.photo, "Your reference"
    if a.link:
        try:
            L = fetch_link(a.link, a.out)
        except RuntimeError as e:
            sys.exit(str(e))
        ref_title, ref_text = L["title"] or ref_title, ref_text + " " + L["text"]
        ref_img = ref_img or L["image"]
    spec = parse_specs(ref_text)
    if a.width is not None: spec["width"] = a.width
    if a.thickness is not None: spec["thick"] = a.thickness
    if a.species: spec["species"] = a.species.lower()
    print(f"Reference: {ref_title}\n  species={spec['species']}  width={spec['width']}  thickness={spec['thick']}  photo={'yes' if ref_img else 'NO'}")

    ref_lab = measure(ref_img, a.crop) if ref_img else None
    if not ref_lab:
        print("No reference photo, so ranking by specs only. Add --photo or a --link with a product image for colour.")
    folders = a.db or sorted(os.path.dirname(p) for p in glob.glob("*_sample/products.csv"))
    db = load_db(folders)
    if not db:
        sys.exit("No products found. Run the scraper scripts first, or pass --db folder1 folder2")

    ranked, dropped = rank(spec, ref_lab, db, a.width_tol, a.crop)
    print(f"{len(ranked)} candidates fit the species and width filter; {dropped} filtered out; {len(db)} in the database.\n")

    def fmt(v, d=2):
        if v is None:
            return "n/a"
        s = f"{v:.{d}f}"
        return s.rstrip("0").rstrip(".") if "." in s else s
    print(f"{'#':>2} {'score':>5} {'dE00':>5}  {'title':<50} {'w':>5} {'t':>5} {'price':>7}  source")
    for i, r in enumerate(ranked[:a.top], 1):
        shown = fmt(r["score"], 0) if r["score"] is not None else fmt(r["spec_score"], 0) + "*"
        print(f"{i:>2} {shown:>5} {fmt(r['de'], 1):>5}  {r['title'][:50]:<50} {fmt(r['width']):>5} {fmt(r['thick']):>5} {str(r['price'])[:7]:>7}  {r['source']}")
    if any(r["score"] is None for r in ranked[:a.top]):
        print("* spec score only (no colour reading for that row)")

    print("\nRecommendation (on-screen estimate; confirm with physical samples):")
    best = [r for r in ranked if r["de"] is not None][:3]
    for r in best:
        grade = "very close" if r["de"] < 3 else "close" if r["de"] < 6 else "noticeably different" if r["de"] < 10 else "different"
        print(f"- {r['title']} ({r['source']}): {grade}, dE00 {r['de']:.1f}. " + "; ".join(diff_words(ref_lab, r["lab"])) + "." + (f" Check: {', '.join(r['flags'])}." if r["flags"] else ""))
    if not best:
        print("- No colour-measured candidates. Check that the images folders exist next to products.csv.")

    # report files
    with open(os.path.join(a.out, "ranking.csv"), "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f); w.writerow(["rank", "score", "dE00", "title", "source", "width_in", "thickness_in", "species", "price", "stock", "url", "flags"])
        for i, r in enumerate(ranked, 1):
            w.writerow([i, fmt(r["score"], 0), fmt(r["de"], 1), r["title"], r["source"], r["width"], r["thick"], r["species"], r["price"], r["stock"], r["url"], "; ".join(r["flags"])])
    def img_tag(p, name):
        if not p: return '<div class="ph">no image</div>'
        dst = os.path.join(a.out, "img", name)
        shutil.copyfile(p, dst)
        return f'<img src="img/{html.escape(name)}" alt="{html.escape(name)}">'
    cards = []
    for i, r in enumerate(ranked[:a.top], 1):
        d = ("<br>".join(diff_words(ref_lab, r["lab"])) if r["lab"] else "no colour reading")
        link = f'<a href="{html.escape(r["url"])}" target="_blank" rel="noopener">product page</a>' if r["url"].startswith("http") else ""
        cards.append(f'<div class="c"><div class="n">#{i}</div>{img_tag(r["image"], f"m{i}.jpg")}<div><b>{html.escape(r["title"])}</b>'
                     f'<div class="m">{html.escape(r["source"])} · width {fmt(r["width"])} in · thickness {fmt(r["thick"])} in · {html.escape(str(r["price"]))}</div>'
                     f'<div class="m">score {fmt(r["score"], 0)} · dE00 {fmt(r["de"], 1)}</div><div class="m">{d}</div>'
                     f'<div class="m warn">{html.escape("; ".join(r["flags"]))}</div>{link}</div></div>')
    page = ('<!DOCTYPE html><meta charset="utf-8"><title>Floor match report</title><style>body{font:15px system-ui;margin:24px;max-width:900px}'
            '.c{display:flex;gap:14px;border:1px solid #ccc;border-radius:8px;padding:10px;margin:10px 0}.c img,.ph{width:160px;height:110px;object-fit:cover;border-radius:6px;background:#eee}'
            '.n{font-weight:600;width:28px}.m{font-size:13px;color:#555;margin-top:3px}.warn{color:#a86a12}</style>'
            f'<h1>Match for: {html.escape(ref_title)}</h1><p>species {spec["species"]}, width {spec["width"]}, thickness {spec["thick"]}. Colour is an on-screen estimate; confirm with samples.</p>'
            f'<div class="c"><div class="n">Ref</div>{img_tag(ref_img, "reference.jpg")}<div><b>Your reference</b></div></div>' + "".join(cards))
    open(os.path.join(a.out, "report.html"), "w", encoding="utf-8").write(page)
    print(f"\nOpen {a.out}/report.html  (Mac: open {a.out}/report.html)")


if __name__ == "__main__":
    main()
