"""Portfolio Studio image compression (dr/pfcompress.py), with generated DEMO images only.

Run: python3 Application/server/tests/test_pfcompress.py
Needs the macOS helper (tools/pftool.swift, built on first use with Apple's Command Line Tools).
"""
import hashlib
import os
import random
import shutil
import sys
import tempfile
import unittest
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "vendor"))
sys.path.insert(0, os.path.join(HERE, ".."))

from pypdf import PdfReader, PdfWriter  # noqa: E402
from pypdf.annotations import Link  # noqa: E402
from pypdf.generic import (ArrayObject, DecodedStreamObject, DictionaryObject, NameObject, NumberObject,  # noqa: E402
                           StreamObject, TextStringObject)

from dr import pfcompress, pftool  # noqa: E402

RNG = random.Random(7)


def photo(w, h, n):
    """Smooth colour fields with fine grain, like a rendering: samples interleaved, n channels."""
    noise = RNG.randbytes(w * h * n)
    out = bytearray(w * h * n)
    for y in range(h):
        row = bytearray(w * n)
        for x in range(0, w, 8):                 # gradients in blocks of 8 pixels, cheap in Python
            for c in range(n):
                v = int(40 + 150 * ((x / w) if c % 2 else (y / h)) + 30 * ((c * 37 + x // 50 + y // 40) % 3))
                row[x * n + c: (x + 8) * n: n] = bytes([max(0, min(255, v))]) * len(range(x * n + c, min((x + 8) * n, w * n), n))
        out[y * w * n:(y + 1) * w * n] = row
    return bytes((a + (b % 9) - 4) & 0xFF if 8 < a < 247 else a for a, b in zip(out, noise))


def drawing(w, h):
    """CMYK line drawing: white paper (all inks 0) with thin black lines (K = 255) and a grid of small marks."""
    px = bytearray(w * h * 4)
    for y in range(0, h, 23):
        px[y * w * 4 + 3: (y + 1) * w * 4: 4] = b"\xff" * w
    for x in range(0, w, 31):
        for y in range(h):
            px[(y * w + x) * 4 + 3] = 255
    for y in range(5, h - 5, 47):                   # small "labels": 3 x 5 blocks
        for x in range(7, w - 5, 61):
            for dy in range(5):
                for dx in range(3):
                    px[((y + dy) * w + x + dx) * 4 + 3] = 255
    return bytes(px)


def image(w, h, data, cs, extra=None, flt="/FlateDecode"):
    s = StreamObject()
    s[NameObject("/Type")] = NameObject("/XObject")
    s[NameObject("/Subtype")] = NameObject("/Image")
    s[NameObject("/Width")] = NumberObject(w)
    s[NameObject("/Height")] = NumberObject(h)
    s[NameObject("/BitsPerComponent")] = NumberObject(8)
    s[NameObject("/ColorSpace")] = cs
    s[NameObject("/Filter")] = NameObject(flt)
    for k, v in (extra or {}).items():
        s[NameObject(k)] = v
    s._data = zlib.compress(data, 6) if flt == "/FlateDecode" else data
    return s


def make_demo(path):
    """A two-page DEMO portfolio PDF: page 1 photographs (CMYK, ICC RGB, palette, one image twice as two objects,
    one with a soft mask) and text; page 2 a CMYK line drawing; a link and a bookmark."""
    w = PdfWriter()
    icc = StreamObject()
    icc[NameObject("/N")] = NumberObject(3)
    icc._data = zlib.compress(b"DEMO ICC PROFILE " * 40)     # stands for an embedded profile: must survive unchanged
    icc[NameObject("/Filter")] = NameObject("/FlateDecode")
    icc_ref = w._add_object(icc)
    cmyk = photo(1600, 1100, 4)
    rgb = photo(1200, 800, 3)
    pal_table = bytes(v for i in range(256) for v in (i, 255 - i, (i * 3) % 256, i // 4))
    pgrain = RNG.randbytes(1000 * 700)
    pal_idx = bytes(((x // 6) + (y // 5) + pgrain[y * 1000 + x] % 4) % 256 for y in range(700) for x in range(1000))
    grain = RNG.randbytes(1600 * 1100)
    mask = bytes(min(255, x // 8 + y // 8 + grain[y * 1600 + x] % 5) for y in range(1100) for x in range(1600))
    refs = {
        "Cm": w._add_object(image(1600, 1100, cmyk, NameObject("/DeviceCMYK"),
                                  {"/SMask": w._add_object(image(1600, 1100, mask, NameObject("/DeviceGray")))})),
        "Rg": w._add_object(image(1200, 800, rgb, ArrayObject([NameObject("/ICCBased"), icc_ref]))),
        "Px": w._add_object(image(1000, 700, pal_idx, ArrayObject([NameObject("/Indexed"), NameObject("/DeviceCMYK"), NumberObject(255),
                                                                  w._add_object(_stream(pal_table))]))),
        "D1": w._add_object(image(1200, 800, rgb, NameObject("/DeviceRGB"))),
        "D2": w._add_object(image(1200, 800, rgb, NameObject("/DeviceRGB"))),
        "Dr": w._add_object(image(2400, 1700, drawing(2400, 1700), NameObject("/DeviceCMYK"))),
    }
    font = w._add_object(DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"),
                                           NameObject("/BaseFont"): NameObject("/Helvetica")}))
    p1 = w.add_blank_page(842, 595)
    # drawn 3.5 inches wide: 1600 px / 3.5 in = 457 ppi, so the levels resample it
    ops = ("q 252 0 0 173 30 380 cm /Cm Do Q q 252 0 0 168 300 380 cm /Rg Do Q q 200 0 0 140 570 380 cm /Px Do Q "
           "q 160 0 0 107 30 200 cm /D1 Do Q q 160 0 0 107 300 200 cm /D2 Do Q "
           "BT /F1 9 Tf 30 150 Td (DEMO caption: Floor plan level +8'0\") Tj ET")
    _page(w, p1, {"Cm": refs["Cm"], "Rg": refs["Rg"], "Px": refs["Px"], "D1": refs["D1"], "D2": refs["D2"]}, font, ops)
    p2 = w.add_blank_page(842, 595)
    _page(w, p2, {"Dr": refs["Dr"]}, font, "q 600 0 0 425 120 100 cm /Dr Do Q BT /F1 7 Tf 120 80 Td (DEMO section A-A) Tj ET")
    w.add_annotation(0, Link(rect=(30, 140, 200, 160), target_page_index=1))
    w.add_outline_item(title="DEMO drawing", page_number=1)
    with open(path, "wb") as f:
        w.write(f)
    return {"icc_sha": hashlib.sha256(zlib.decompress(icc._data)).hexdigest(), "rgb": rgb}


def _stream(data):
    s = StreamObject()
    s._data = data
    return s


def _page(w, page, xobjects, font, ops):
    page[NameObject("/Resources")] = DictionaryObject({
        NameObject("/XObject"): DictionaryObject({NameObject("/" + k): v for k, v in xobjects.items()}),
        NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    cs = DecodedStreamObject()
    cs.set_data(ops.encode("latin-1"))
    page[NameObject("/Contents")] = w._add_object(cs)


def sha(path):
    with open(path, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def images_of(path):
    r = PdfReader(path)
    out = {}
    for i, page in enumerate(r.pages):
        xo = page["/Resources"]["/XObject"]
        for k in xo:
            o = xo[k].get_object()
            out[(i, k[1:])] = o
    return r, out


class Compression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="dr-pfcompress-")
        cls.src = os.path.join(cls.tmp, "DEMO portfolio.pdf")
        cls.info = make_demo(cls.src)
        cls.src_sha = sha(cls.src)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def out(self, name):
        return os.path.join(self.tmp, name)

    def test_01_application_level_keeps_cmyk_profiles_text_links(self):
        out = self.out("app.pdf")
        rep = pfcompress.compress(self.src, out, "application", None, {})
        self.assertEqual(sha(self.src), self.src_sha, "the source is never written")
        self.assertLess(rep["bytes"], os.path.getsize(self.src) * 0.6, rep)
        r, ims = images_of(out)
        cm = ims[(0, "Cm")]
        self.assertEqual(cm["/ColorSpace"], "/DeviceCMYK", "CMYK stays CMYK")
        self.assertEqual(cm["/Filter"], "/DCTDecode")
        self.assertLess(int(cm["/Width"]), 1600, "an over-resolution photograph is resampled")
        self.assertIn("/SMask", cm, "the soft mask stays")
        self.assertLess(int(cm["/SMask"].get_object()["/Width"]), 1600, "and is reduced with its image, losslessly")
        self.assertEqual(cm["/SMask"].get_object()["/Filter"], "/FlateDecode")
        rg = ims[(0, "Rg")]
        cs = rg["/ColorSpace"]
        self.assertEqual(cs[0], "/ICCBased")
        self.assertEqual(hashlib.sha256(cs[1].get_object().get_data()).hexdigest(), self.info["icc_sha"], "the ICC profile is unchanged")
        px = ims[(0, "Px")]
        self.assertEqual(px["/ColorSpace"], "/DeviceCMYK", "a palette photograph becomes CMYK samples of its own palette")
        dr = ims[(1, "Dr")]
        self.assertEqual(dr["/Filter"], "/FlateDecode", "a drawing stays lossless at the application level")
        self.assertEqual(rep["duplicates"]["count"], 1, "the doubled image is found")
        self.assertIs(ims[(0, "D1")].indirect_reference.idnum, ims[(0, "D2")].indirect_reference.idnum, "and stored once")
        self.assertIn("DEMO caption: Floor plan level", r.pages[0].extract_text(), "text stays text")
        self.assertTrue(any(a.get_object()["/Subtype"] == "/Link" for a in r.pages[0]["/Annots"]), "links stay")
        self.assertEqual(r.outline[0].title, "DEMO drawing", "bookmarks stay")

    def test_02_colours_render_the_same(self):
        out = self.out("app2.pdf")
        pfcompress.compress(self.src, out, "application", None, {})
        for page in (0, 1):
            d = pftool.call("diff", {"a": self.src, "b": out, "page_a": page, "page_b": page, "dpi": 100, "tolerance": 24})
            self.assertGreater(d["psnr"], 33, (page, d["psnr"]))
            self.assertLess(max(abs(x) for x in d["mean_signed_rgb"]), 1.5, ("no colour shift", page, d["mean_signed_rgb"]))
            self.assertLess(d["differ_outside"] / d["pixels"], 0.01, (page, d["differ_outside"]))

    def test_03_target_search_uses_the_best_level_that_fits(self):
        src_mb = os.path.getsize(self.src) / 1e6
        target = round(src_mb * 0.35, 2)
        out = self.out("target.pdf")
        rep = pfcompress.compress(self.src, out, None, target, {})
        self.assertLessEqual(os.path.getsize(out), target * 1e6, rep)
        self.assertFalse(rep.get("target_unreachable"))
        self.assertTrue(rep["levels_tried"])
        # a looser target never compresses harder
        out2 = self.out("target2.pdf")
        rep2 = pfcompress.compress(self.src, out2, None, round(src_mb * 0.7, 2), {})
        self.assertGreaterEqual(os.path.getsize(out2), os.path.getsize(out))
        self.assertLessEqual(os.path.getsize(out2), src_mb * 0.7 * 1e6)
        self.assertLessEqual(int(rep2["level"][1]), int(rep["level"][1]))

    def test_04_unreachable_target_stops_at_the_floor_unless_allowed(self):
        rep = pfcompress.compress(self.src, self.out("tiny.pdf"), None, 0.01, {})
        self.assertTrue(rep["target_unreachable"])
        self.assertEqual(rep["level"], pfcompress.LEVELS[pfcompress.FLOOR]["key"])
        rep2 = pfcompress.compress(self.src, self.out("tiny2.pdf"), None, 0.01, {"allow_below_floor": True})
        self.assertEqual(rep2["level"], pfcompress.LEVELS[-1]["key"])
        self.assertTrue(any("below 150 ppi" in w for w in rep2["warnings"]))

    def test_05_strict_colour_leaves_cmyk_alone(self):
        out = self.out("strict.pdf")
        pfcompress.compress(self.src, out, "compressed", None, {"color": "strict"})
        _, ims = images_of(out)
        src_ims = images_of(self.src)[1]
        for key in ((0, "Cm"), (1, "Dr")):
            self.assertEqual(ims[key]._data, src_ims[key]._data, key)
        self.assertEqual(ims[(0, "Rg")]["/Filter"], "/DCTDecode", "RGB is still compressed")

    def test_06_original_preset_changes_nothing_but_doubles(self):
        out = self.out("orig.pdf")
        rep = pfcompress.compress(self.src, out, "original", None, {})
        self.assertEqual(rep["recoded"], 0)
        _, ims = images_of(out)
        src_ims = images_of(self.src)[1]
        for key in ims:
            self.assertEqual(ims[key]._data, src_ims[key]._data, key)

    def test_07_cancel(self):
        calls = {"n": 0}

        def cancel():
            calls["n"] += 1
            return True
        with self.assertRaises(pfcompress.Cancelled):
            pfcompress.compress(self.src, self.out("cancel.pdf"), "application", None, {}, cancel=cancel)
        self.assertFalse(os.path.exists(self.out("cancel.pdf")), "nothing written")

    def test_08_drawing_classifier(self):
        self.assertTrue(pfcompress.is_drawing({"dominant": 0.88, "colours": 50, "edges": 0.03}))      # plan on white
        self.assertTrue(pfcompress.is_drawing({"dominant": 0.85, "colours": 980, "edges": 0.033}))    # board with text
        self.assertFalse(pfcompress.is_drawing({"dominant": 0.96, "colours": 202, "edges": 0.001}))   # render on black
        self.assertFalse(pfcompress.is_drawing({"dominant": 0.2, "colours": 1300, "edges": 0.09}))    # photograph


if __name__ == "__main__":
    unittest.main(verbosity=2)
