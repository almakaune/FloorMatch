"""Floormatch: Streamlit front end for match.py.

Run from the folder that holds match.py and your *_sample folders:
    streamlit run app.py
"""
import glob, os, tempfile

import streamlit as st

import match

st.set_page_config(page_title="Floormatch", page_icon="🪵", layout="wide")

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


def fmt(v, d=2):
    if v is None:
        return "n/a"
    s = f"{v:.{d}f}"
    return s.rstrip("0").rstrip(".") if "." in s else s


# ---------- database ----------
folders = tuple(sorted(os.path.dirname(p) for p in glob.glob("*_sample/products.csv")))
st.title("Floormatch")
st.caption("Find a close match for a discontinued floor. Colour is an on-screen estimate; always confirm with a physical sample.")
if not folders:
    st.error("No product databases found. Run floorbank_sample.py and drflooring_sample.py first, "
             "and start this app from the same folder.")
    st.stop()
db = get_db(folders)

# ---------- inputs ----------
with st.sidebar:
    st.header("Your reference floor")
    link = st.text_input("Product link", placeholder="https://drflooring.ca/products/...")
    photo = st.file_uploader("Photo (on a phone this can open the camera)", type=["jpg", "jpeg", "png", "webp"])
    desc = st.text_area("Description", placeholder="5 inch wide, 1/2 inch thick, white oak, wire brushed, greige", height=90)
    st.subheader("Filters")
    width = st.number_input("Plank width (in), 0 = from description", 0.0, 12.0, 0.0, 0.25)
    width_tol = st.slider("Width tolerance (± in)", 0.0, 2.0, 0.5, 0.25)
    thick = st.number_input("Thickness (in), 0 = from description", 0.0, 2.0, 0.0, 0.0625, format="%.4f")
    species = st.text_input("Species", placeholder="white oak")
    top = st.slider("Results to show", 3, 20, 8)
    go = _full(st.button, "Find matches", type="primary")
    st.caption(f"{len(db)} products in database")

if not go:
    st.info("Add a link, a photo, a description, or any mix, then press Find matches.")
    st.stop()
if not (link.strip() or photo or desc.strip()):
    st.warning("Give at least one of: link, photo or description.")
    st.stop()

# ---------- build the reference ----------
ref_text, ref_img, ref_title = desc.strip(), None, "Your reference"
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

ref_lab = None
if ref_img:
    try:
        ref_lab = match.measure(ref_img)
    except Exception:
        st.warning("Couldn't read the reference image, so ranking by specs only.")

# ---------- rank ----------
with st.spinner("Measuring colours and ranking..."):
    ranked, dropped = match.rank(spec, ref_lab, db, width_tol, 0.7, lab_store())

# ---------- reference summary ----------
c1, c2 = st.columns([1, 3])
with c1:
    if ref_img:
        _full(st.image, ref_img)
    else:
        st.caption("No photo, so colour can't be compared.")
with c2:
    st.subheader(ref_title)
    st.write(f"Species: **{spec['species'] or 'unknown'}** · width: **{fmt(spec['width'])} in** · "
             f"thickness: **{fmt(spec['thick'])} in**")
    st.caption(f"{len(ranked)} candidates fit the species and width filter; {dropped} filtered out of {len(db)}.")
    if not ref_lab:
        st.info("Ranking by specs only. Add a photo or a link with a product image to compare colour.")

if not ranked:
    st.error("Nothing fits those filters. Try a wider width tolerance or clear the species.")
    st.stop()

# ---------- recommendation ----------
best = [r for r in ranked if r["de"] is not None][:3]
if best:
    st.subheader("Top picks")
    for r in best:
        grade = "very close" if r["de"] < 3 else "close" if r["de"] < 6 else "noticeably different" if r["de"] < 10 else "different"
        st.markdown(f"- **{r['title']}** ({r['source']}): {grade} (ΔE {r['de']:.1f}). "
                    + "; ".join(match.diff_words(ref_lab, r["lab"])) + ".")

# ---------- results ----------
st.subheader("All matches")
for i, r in enumerate(ranked[:top], 1):
    a, b = st.columns([1, 3])
    with a:
        if r["image"]:
            _full(st.image, r["image"])
        else:
            st.caption("no image")
    with b:
        shown = f"{fmt(r['score'], 0)}" if r["score"] is not None else f"{fmt(r['spec_score'], 0)} (specs only)"
        st.markdown(f"**#{i} {r['title']}**")
        st.caption(f"{r['source']} · width {fmt(r['width'])} in · thickness {fmt(r['thick'])} in · "
                   f"price {r['price'] or 'n/a'} · score {shown}"
                   + (f" · ΔE {fmt(r['de'], 1)}" if r["de"] is not None else ""))
        if r["lab"] and ref_lab:
            st.write("; ".join(match.diff_words(ref_lab, r["lab"])))
        if r["flags"]:
            st.caption("Check: " + ", ".join(r["flags"]))
        if r["url"].startswith("http"):
            st.link_button("Product page", r["url"])
    st.divider()
