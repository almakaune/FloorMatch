"""Download the product images listed in products.csv (one image per row, slowly).

Run from inside the carpet_sample folder:
    python3 get_images.py
Images are saved to ./images/ using the image_file name in the csv.
"""
import csv, os, time

import requests

os.makedirs("images", exist_ok=True)
H = {"User-Agent": "Mozilla/5.0 (Floormatch prototype; personal use)"}
for r in csv.DictReader(open("products.csv", encoding="utf-8")):
    url, name = r.get("image_url", ""), r.get("image_file", "")
    if not url or not name:
        continue
    out = os.path.join("images", name)
    if os.path.exists(out):
        print("have", name)
        continue
    try:
        resp = requests.get(url, headers=H, timeout=30)
        resp.raise_for_status()
        open(out, "wb").write(resp.content)
        print("saved", name)
    except Exception as e:
        print("failed", name, e)
    time.sleep(2)  # be gentle
