"""Floormatch: Streamlit front end for match.py (restyled to the mockup).

Run from the folder that holds match.py and your *_sample folders:
    streamlit run app.py
"""
import glob, html, os, tempfile

import streamlit as st

import match

st.set_page_config(page_title="Floormatch", page_icon="🪵", layout="wide")

CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600&family=Space+Grotesk:wght@500;600&display=swap');
html, body, [class*="css"], .stApp { font-family: 'Inter', system-ui, sans-serif; color:#1D1B18; }
.stApp { background:#FFFFFF; }
#MainMenu, footer { visibility:hidden; }
.block-container { max-width:1180px; padding-top:1.5rem; padding-bottom:4rem; }
h1, h2, h3 { font-family:'Space Grotesk', sans-serif !important; font-weight:600 !important; letter-spacing:-0.01em; }
section[data-testid="stSidebar"] { background:#F6F4F0; border-right:1px solid #E4E0DA; }
.fm-logo { display:flex; align-items:center; gap:10px; font-family:'Space Grotesk',sans-serif; font-weight:600; font-size:24px; margin-bottom:2px; }
.fm-logo i { width:22px; height:22px; border-radius:6px; background:#4F5D2F; display:inline-block; }
.fm-sub { color:#5E5A54; font-size:15px; margin-bottom:18px; }
.fm-hero { padding:36px 0 12px; }
.fm-hero h1 { font-size:44px; line-height:1.1; margin:0 0 12px; }
.fm-hero p { font-size:18px; color:#5E5A54; max-width:620px; line-height:1.5; margin:0; }
.fm-steps { display:flex; flex-wrap:wrap; gap:16px; margin-top:28px; }
.fm-step { flex:1 1 220px; background:#F6F4F0; border-radius:16px; padding:18px 20px; }
.fm-step b { display:block; margin-bottom:4px; font-size:16px; }
.fm-step span { color:#5E5A54; font-size:14px; line-height:1.5; }
.fm-ref { background:#F6F4F0; border-radius:20px; padding:18px 22px; margin-bottom:6px; }
.fm-ref .k { font-size:13px; font-weight:600; color:#5E5A54; }
.fm-ref .t { font-family:'Space Grotesk',sans-serif; font-weight:600; font-size:24px; margin:2px 0 4px; }
.fm-ref .s { font-size:15px; color:#5E5A54; }
.fm-name { display:flex; justify-content:space-between; align-items:baseline; gap:10px; margin-top:8px; }
.fm-name b { font-size:17px; font-weight:600; line-height:1.3; }
.fm-pct { font-weight:600; color:#4F5D2F; white-space:nowrap; font-size:15px; }
.fm-pct.low { color:#5E5A54; }
.fm-meta { font-size:14px; color:#5E5A54; margin:3px 0; }
.fm-diff { font-size:14px; margin:3px 0 6px; }
.fm-badge { display:inline-block; background:#EEF0E4; color:#363F20; font-size:12px; font-weight:600; padding:3px 10px; border-radius:999px; margin-bottom:4px; }
.fm-note { font-size:13px; color:#5E5A54; border-top:1px solid #E4E0DA; padding-top:14px; margin-top:24px; }
.fm-board { background:#F6F4F0; border-radius:16px; padding:18px 22px; }
div[data-testid="stImage"] img { border-radius:14px; }
.stButton > button, .stLinkButton > a { border-radius:999px !important; min-height:44px; font-weight:500; }
.stButton > button[kind="primary"] { background:#4F5D2F; border-color:#4F5D2F; color:#fff; font-weight:600; }
.stButton > button[kind="primary"]:hover { background:#363F20; border-color:#363F20; }
@media (max-width: 640px) { .fm-hero h1 { font-size:32px; } }
</style>
"""
st.markdown(CSS, unsafe_allow_html=True)

WORK = tempfile.mkdtemp(prefix="floormatch_")


@st.cache_data(show_spinner=False)
def get_db(folders):
    return match.load_db(list(folders))


@st.cache_resource
def lab_store():
    return {}  # image path -> measured colour, kept between searches


def save_upload(f, name):
    path = os.path.join(WORK, name)
    with open(path, "wb") as out:
        out.write(f.getbuffer())
    return path


def _full(fn, *args, **kw):
    """Full-width widget that works on any Streamlit version; falls back to a plain call."""
    for extra in ({"width": "stretch"}, {"use_container_width": True}, {"use_column_width": True}, {}):
        try:
            return fn(*args, **extra, **kw)
        except TypeError:
            continue
    return fn(*args, **kw)


def price_text(p):
    try:
        v = float(str(p).replace("$", "").replace(",", "").strip())
        return f"${v:,.2f} / sq ft" if v > 0 else "price on site"
    except Exception:
        return "price on site"


def fmt(v, d=2):
    if v is None:
        return "n/a"
    s = f"{v:.{d}f}"
    return s.rstrip("0").rstrip(".") if "." in s else s


def esc(s):
    return html.escape(str(s or ""))


def grade(de):
    if de is None:
        return "Specs only"
    return "Very close" if de < 3 else "Close" if de < 6 else "Noticeable difference" if de < 10 else "Different"


def pct(r):
    s = r["score"] if r["score"] is not None else r["spec_score"]
    return None if s is None else int(round(s))


def where(r):
    n = r["source"].replace("_sample", "").replace("_", " ")
    return {"drflooring": "D&R Flooring", "floorbank": "Floorbank", "carpet": "Home Depot"}.get(n, n.title())


def key_of(r):
    return r["url"] or r["title"]


def toggle_board(k, r):
    board = st.session_state.setdefault("board", {})
    if k in board:
        del board[k]
    else:
        board[k] = {"title": r["title"], "source": r["source"], "url": r["url"]}


st.session_state.setdefault("board", {})
st.session_state.setdefault("ran", False)

# ---------- database ----------
folders = tuple(sorted(os.path.dirname(p) for p in glob.glob("*_sample/products.csv")))
if not folders:
    st.error("No product databases found. Run floorbank_sample.py and drflooring_sample.py first, "
             "and start this app from the same folder.")
    st.stop()
db = get_db(folders)

# ---------- inputs ----------
with st.sidebar:
    st.markdown('<div class="fm-logo"><i></i>Floormatch</div><div class="fm-sub">Find the floor you pictured.</div>',
                unsafe_allow_html=True)
    has_carpet = any(os.path.basename(f).startswith("carpet") for f in folders)
    kind = st.radio("What are you matching?", ["Hardwood", "Carpet"], horizontal=True) if has_carpet else "Hardwood"
    link = st.text_input("Product link", placeholder="https://drflooring.ca/products/...")
    photo = st.file_uploader("Photo (on a phone this can open the camera)", type=["jpg", "jpeg", "png", "webp"])
    desc = st.text_area("Description", placeholder="5 inch wide, 1/2 inch thick, white oak, wire brushed, greige", height=90)
    species, width, width_tol, thick = "", 0.0, 0.5, 0.0
    if kind == "Hardwood":
        st.markdown("**Filters**")
        species = st.text_input("Species", placeholder="white oak")
        width = st.number_input("Plank width (in), 0 = from description", 0.0, 12.0, 0.0, 0.25)
        width_tol = st.slider("Width tolerance (± in)", 0.0, 2.0, 0.5, 0.25)
        thick = st.number_input("Thickness (in), 0 = from description", 0.0, 2.0, 0.0, 0.0625, format="%.4f")
    top = st.slider("Results to show", 3, 20, 9)
    go = _full(st.button, "Find matches", type="primary")
    db_view = [r for r in db if r["source"].startswith("carpet") == (kind == "Carpet")]
    st.caption(f"{len(db_view)} {kind.lower()} products in database")
    if st.session_state["board"]:
        st.markdown(f"**Sample board ({len(st.session_state['board'])})**")

if go:
    st.session_state["ran"] = True

if not st.session_state["ran"]:
    st.markdown(
        '<div class="fm-hero"><h1>Find the floor you pictured. Then get the samples.</h1>'
        '<p>Add a link, a photo or a description of a floor you love. Floormatch finds the closest '
        'options and explains the differences in plain words.</p></div>'
        '<div class="fm-steps">'
        '<div class="fm-step"><b>1. Show us the floor</b><span>Paste a product link, upload a photo, or describe it.</span></div>'
        '<div class="fm-step"><b>2. Compare matches</b><span>See how close each option is in colour, grain and size.</span></div>'
        '<div class="fm-step"><b>3. Save your shortlist</b><span>Build a sample board, then request samples to confirm in your own light.</span></div>'
        '</div>', unsafe_allow_html=True)
    st.stop()

if not (link.strip() or photo or desc.strip()):
    st.warning("Give at least one of: link, photo or description.")
    st.stop()

# ---------- build the reference ----------
ref_text, ref_img, ref_title = desc.strip(), None, "Your reference floor"
if photo:
    ref_img = save_upload(photo, "reference_upload.jpg")
if link.strip():
    try:
        with st.spinner("Reading the product page..."):
            L = match.fetch_link(link.strip(), WORK)
        ref_title = L["title"] or ref_title
        ref_text = (ref_text + " " + L["text"]).strip()
        ref_img = ref_img or L["image"]
    except Exception as e:
        st.warning(f"Couldn't read that link ({e}). Using whatever else you gave me.")

spec = match.parse_specs(ref_text)
if width > 0:
    spec["width"] = width
if thick > 0:
    spec["thick"] = thick
if species.strip():
    spec["species"] = species.strip().lower()

if kind == "Carpet":
    spec = {"width": None, "thick": None, "species": None}

ref_lab = None
if ref_img:
    try:
        ref_lab = match.measure(ref_img)
    except Exception:
        st.warning("Couldn't read the reference image, so ranking by specs only.")

# ---------- rank ----------
with st.spinner("Measuring colours and ranking..."):
    ranked, dropped = match.rank(spec, ref_lab, db_view, width_tol, 0.7, lab_store())

# ---------- reference strip ----------
c1, c2 = st.columns([1, 4])
with c1:
    if ref_img:
        _full(st.image, ref_img)
with c2:
    st.markdown(
        f'<div class="fm-ref"><div class="k">Matching your floor</div><div class="t">{esc(ref_title)}</div>'
        + (f'<div class="s">Carpet · matched on colour and texture</div></div>' if kind == "Carpet" else
           f'<div class="s">{esc((spec["species"] or "species unknown").title())} · {esc(fmt(spec["width"]))} in wide · '
           f'{esc(fmt(spec["thick"]))} in thick</div></div>'), unsafe_allow_html=True)
    missing = [] if kind == "Carpet" else [k for k, v in (("species", spec["species"]), ("thickness", spec["thick"])) if not v]
    if missing:
        hint = {"species": "species (for example white oak)", "thickness": "thickness (for example 0.5)"}
        st.warning("The page didn't say the " + " or ".join(missing) + ". Enter the " +
                   " and the ".join(hint[m] for m in missing) + " in the sidebar for better matches.")
    if not ref_lab:
        st.info("Ranking by specs only. Add a photo or a link with a product image to compare colour.")

if not ranked:
    st.error("Nothing fits those filters. Try a wider width tolerance or clear the species.")
    st.stop()

_scores = [pct(r) for r in ranked if pct(r) is not None]
_best = max(_scores) if _scores else None
st.markdown(f"### {len(ranked)} floors fit, closest first")
if _best is not None and _best < 60:
    st.info(f"Nothing here is a close match yet (the best is {_best}%). Try a wider width tolerance in the sidebar. "
            "If it's still low, the database doesn't have a near twin of this floor yet.")
st.caption(f"{dropped} of {len(db_view)} were filtered out by species and width." if kind == "Hardwood" else
           f"Comparing against {len(db_view)} carpets.")

# ---------- result cards (3 per row) ----------
shown = ranked[:top]
for row_start in range(0, len(shown), 3):
    cols = st.columns(3)
    for j, r in enumerate(shown[row_start:row_start + 3]):
        i = row_start + j
        k = key_of(r)
        with cols[j]:
            if r["image"]:
                _full(st.image, r["image"])
            p = pct(r)
            low = p is None or p < 65
            label = "Best match" if i == 0 and r["de"] is not None and p is not None and p >= 70 else ""
            badge = f'<span class="fm-badge">{label}</span><br>' if label else ""
            pct_html = (f'<span class="fm-pct{" low" if low else ""}">{p}% match</span>' if p is not None else "")
            diff = ""
            if r["lab"] and ref_lab:
                diff = f'{grade(r["de"])}. ' + "; ".join(match.diff_words(ref_lab, r["lab"]))
            elif r["de"] is None:
                diff = "Specs only, no photo to compare colour."
            st.markdown(
                f'{badge}<div class="fm-name"><b>{esc(r["title"])}</b>{pct_html}</div>'
                f'<div class="fm-meta">{esc(where(r))}' + ("" if kind == "Carpet" else f' · {esc(fmt(r["width"]))} in × {esc(fmt(r["thick"]))} in') + '</div>'
                f'<div class="fm-diff">{esc(diff)}</div>'
                f'<div class="fm-meta">{esc(price_text(r["price"]))}</div>', unsafe_allow_html=True)
            if r["flags"]:
                st.caption("Check: " + ", ".join(r["flags"]))
            saved = k in st.session_state["board"]
            b1, b2 = st.columns(2)
            with b1:
                _full(st.button, "Saved ✓" if saved else "Save to board", key=f"save{i}",
                      on_click=toggle_board, args=(k, r))
            with b2:
                if r["url"].startswith("http"):
                    try:
                        _full(st.link_button, "View page", r["url"])
                    except Exception:
                        st.markdown(f"[View page]({r['url']})")
            if ref_img and r["image"]:
                with st.expander("Compare side by side"):
                    x, y = st.columns(2)
                    with x:
                        _full(st.image, ref_img, caption="Your floor")
                    with y:
                        _full(st.image, r["image"], caption=r["title"])
                    if r["lab"] and ref_lab:
                        st.write("; ".join(match.diff_words(ref_lab, r["lab"])) + ".")
                        st.caption("Confidence: medium. One retailer photo; screens and lighting change how a floor looks. "
                                   "Confirm with a sample.")
    st.write("")

# ---------- sample board ----------
st.markdown("### Your sample board")
board = st.session_state["board"]
if not board:
    st.caption("Save floors above to build a shortlist, then request samples from each retailer.")
else:
    lines = []
    for v in board.values():
        lines.append(f"- {v['title']} ({v['source']})" + (f": {v['url']}" if v["url"] else ""))
    msg = ("Hi, I'd like to request a sample of each of these floors:\n\n" + "\n".join(lines) +
           "\n\nCould you tell me the sample cost, delivery time and whether it's in stock? Thank you.")
    st.markdown('<div class="fm-board">' + "<br>".join(esc(l) for l in lines) + "</div>", unsafe_allow_html=True)
    st.caption("Copy this message to send to the retailer:")
    st.code(msg, language=None)

st.markdown('<div class="fm-note">Colour is an on-screen estimate from retailer photos and can differ in your light. '
            'Order a sample before you decide.</div>', unsafe_allow_html=True)
