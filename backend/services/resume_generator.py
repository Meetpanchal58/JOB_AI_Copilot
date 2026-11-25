"""Resume PDF generation with ReportLab, in the same layout as the feed page's in-browser PDF builder
(web/index.html makePdf): A4, Carlito fonts (Calibri metrics), navy headings, one page with text scaled
down up to 14% to fit.

Only the document passed in is drawn; tailoring happens before this step.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any

from reportlab.lib.colors import Color
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

from backend.config import ROOT

W, H = 595.32, 841.92
ML, MR, BOT = 42.0, 595.32 - 41.0, 34.0
NAVY = Color(0x1F / 255, 0x3A / 255, 0x64 / 255)
INK = Color(0x22 / 255, 0x22 / 255, 0x22 / 255)
GRAY = Color(0.4, 0.4, 0.4)
RULE = Color(0.2, 0.2, 0.2)

_FONTS: dict[str, str] | None = None


def _fonts() -> dict[str, str]:
    global _FONTS
    if _FONTS is None:
        d = ROOT / "web" / "fonts"
        try:
            for key, file in (("R", "Carlito-Regular.ttf"), ("B", "Carlito-Bold.ttf"), ("I", "Carlito-Italic.ttf")):
                pdfmetrics.registerFont(TTFont(f"Carlito-{key}", str(d / file)))
            _FONTS = {"R": "Carlito-R", "B": "Carlito-B", "I": "Carlito-I"}
        except Exception:  # fonts missing: fall back to the built-in Helvetica family
            _FONTS = {"R": "Helvetica", "B": "Helvetica-Bold", "I": "Helvetica-Oblique"}
    return _FONTS


def _s(v: Any) -> str:
    return v if isinstance(v, str) else ""


def _safe_url(u: Any) -> str | None:
    u = _s(u)
    return u if u.startswith("https://") or u.startswith("mailto:") else None


class _Layout:
    def __init__(self, doc: dict[str, Any], scale: float, c: canvas.Canvas | None):
        self.d, self.s, self.c = doc, scale, c
        self.F = _fonts()
        self.y = 0.0
        self.pages = 1

    def width(self, t: str, f: str, sz: float) -> float:
        return pdfmetrics.stringWidth(t, self.F[f], sz)

    def new_page(self) -> None:
        self.pages += 1
        if self.c:
            self.c.showPage()
        self.y = 40

    def text(self, t: str, x: float, base: float, f: str, sz: float, color: Color, link: str | None = None) -> None:
        if not t or not self.c:
            return
        self.c.setFont(self.F[f], sz)
        self.c.setFillColor(color)
        self.c.drawString(x, H - base, t)
        if link:
            w = self.width(t, f, sz)
            self.c.setStrokeColor(color)
            self.c.setLineWidth(0.6)
            self.c.line(x, H - base - 1.2, x + w, H - base - 1.2)
            self.c.linkURL(link, (x, H - base - 2, x + w, H - base + sz * 0.8), relative=0)

    def para(self, runs: list[dict[str, Any]], x0: float, xi: float, xr: float, lh: float) -> None:
        words: list[dict[str, Any]] = []
        for r in runs:
            if r.get("link"):
                words.append(dict(r))
                continue
            for w in re.split(r"(\s+)", _s(r["t"])):
                if w:
                    words.append({**r, "t": w})
        lines: list[list[dict[str, Any]]] = [[]]
        cx = x0
        for w in words:
            ww = self.width(w["t"], w["f"], w["sz"])
            is_sp = bool(re.fullmatch(r"\s+", w["t"]))
            if not is_sp and cx + ww > xr and any(not re.fullmatch(r"\s+", p["t"]) for p in lines[-1]):
                lines.append([])
                cx = xi
            if is_sp and cx == (x0 if len(lines) == 1 else xi):
                continue
            lines[-1].append({**w, "x": cx})
            cx += ww
        for line in lines:
            while line and re.fullmatch(r"\s+", line[-1]["t"]):
                line.pop()
            if self.y + lh > H - BOT:
                self.new_page()
            self.y += lh
            # Merge neighbouring words with the same style into one string so text extraction (and ATS
            # parsers) read whole lines with normal spaces.
            merged: list[dict[str, Any]] = []
            for p in line:
                last = merged[-1] if merged else None
                if last and not p.get("link") and not last.get("link") and \
                        (last["f"], last["c"], last["sz"]) == (p["f"], p["c"], p["sz"]):
                    last["t"] += p["t"]
                else:
                    merged.append(dict(p))
            for p in merged:
                if p["t"].strip():
                    self.text(p["t"].lstrip() if p is merged[0] else p["t"], p["x"], self.y, p["f"], p["sz"],
                              p["c"], p.get("link"))

    def section(self, title: str) -> None:
        s = self.s
        if self.y + 40 * s > H - BOT:
            self.new_page()
        self.y += 4 * s + 12 * s
        sz = 10 * s
        if self.c:
            t = self.c.beginText(ML, H - self.y)
            t.setFont(self.F["B"], sz)
            t.setFillColor(NAVY)
            t.setCharSpace(1.1 * s)
            t.textOut(title.upper())
            t.setCharSpace(0)
            self.c.drawText(t)
        if self.c:
            self.c.setStrokeColor(RULE)
            self.c.setLineWidth(0.6)
            yy = H - self.y - 4.5 * s
            self.c.line(ML - 1.4, yy, MR, yy)
        self.y += 4.5 * s

    def bullet(self, b: dict[str, Any], body: float, lh: float) -> None:
        runs = []
        if _s(b.get("lead")):
            runs.append({"t": _s(b["lead"]) + ": ", "f": "B", "c": INK, "sz": body})
        runs.append({"t": _s(b.get("text")), "f": "R", "c": INK, "sz": body})
        y0 = self.y
        pages_before = self.pages
        self.para(runs, ML + 15, ML + 15, MR, lh)
        first = y0 + lh
        if self.pages == pages_before and self.y >= first:
            self.text("•", ML + 7, first, "B", body, INK)

    def left_right(self, lt: str, lf: str, rt: str, rf: str, sz: float, lh: float) -> None:
        if self.y + lh > H - BOT:
            self.new_page()
        self.y += lh
        self.text(lt, ML, self.y, lf, sz, INK)
        self.text(rt, MR - self.width(rt, rf, sz), self.y, rf, sz, INK)

    def run(self) -> None:
        d, s = self.d, self.s
        body, small, lh = 9.5 * s, 9 * s, 12 * s
        self.y = 56 * s + 1
        nsz = 22 * s
        name = _s(d.get("name"))
        self.text(name, (W - self.width(name, "B", nsz)) / 2, self.y, "B", nsz, NAVY)
        self.y += 16 * s
        hs = 11 * s
        head = _s(d.get("headline"))
        self.text(head, (W - self.width(head, "B", hs)) / 2, self.y, "B", hs, NAVY)
        self.y += 12 * s
        sep = " · "
        contact = d.get("contact") or []
        cw = sum(self.width(_s(c.get("text")), "R", body) + (self.width(sep, "R", body) if i else 0)
                 for i, c in enumerate(contact))
        cx = (W - cw) / 2
        for i, c in enumerate(contact):
            if i:
                self.text(sep, cx, self.y, "R", body, INK)
                cx += self.width(sep, "R", body)
            u = _safe_url(c.get("url"))
            self.text(_s(c.get("text")), cx, self.y, "R", body, NAVY if u else INK, u)
            cx += self.width(_s(c.get("text")), "R", body)
        if _s(d.get("summary")):
            self.section("Summary")
            self.para([{"t": d["summary"], "f": "R", "c": INK, "sz": body}], ML, ML, MR, lh)
        if d.get("experience"):
            self.section("Experience")
            for i, e in enumerate(d["experience"]):
                if i:
                    self.y += 3 * s
                self.left_right(_s(e.get("heading")), "B", _s(e.get("dates")), "I", body, lh)
                self.y += 1 * s
                for b in e.get("bullets") or []:
                    self.bullet(b, body, lh)
        if d.get("projects"):
            self.section("Projects")
            for i, p in enumerate(d["projects"]):
                if i:
                    self.y += 2 * s
                runs = [{"t": _s(p.get("name")), "f": "B", "c": INK, "sz": body}]
                link = p.get("link") or {}
                u = _safe_url(link.get("url")) if isinstance(link, dict) else None
                if u:
                    runs.append({"t": " — ", "f": "B", "c": INK, "sz": body})
                    runs.append({"t": _s(link.get("text")) or "Link", "f": "B", "c": NAVY, "sz": body, "link": u})
                if _s(p.get("stack")):
                    runs.append({"t": "  " + p["stack"], "f": "R", "c": GRAY, "sz": small})
                self.para(runs, ML, ML, MR, lh)
                for b in p.get("bullets") or []:
                    self.bullet(b, body, lh)
        if d.get("skills"):
            self.section("Technical Skills")
            self.y += 1 * s
            for sk in d["skills"]:
                self.para([{"t": _s(sk.get("category")) + ": ", "f": "B", "c": INK, "sz": small},
                           {"t": ", ".join(map(str, sk.get("items") or [])), "f": "R", "c": INK, "sz": small}],
                          ML, ML, MR, 11.4 * s)
        if d.get("education"):
            self.section("Education")
            self.y += 1 * s
            for e in d["education"]:
                self.left_right(_s(e.get("left")), "R", _s(e.get("right")), "I", body, lh)
        if _s(d.get("certifications")):
            self.section("Certifications")
            self.y += 1 * s
            self.para([{"t": d["certifications"], "f": "R", "c": INK, "sz": body}], ML, ML, MR, lh)


def render_pdf(doc: dict[str, Any], out_path: Path) -> dict[str, Any]:
    """Write the PDF and return {path, sha256, pages, scale}."""
    s = 1.0
    while s > 0.86 and _measure(doc, s) > 1:
        s = round(s - 0.01, 2)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    c = canvas.Canvas(str(out_path), pagesize=(W, H), pageCompression=1, invariant=1)
    name = _s(doc.get("name"))
    c.setTitle(re.sub(r"\b(\w)(\w*)", lambda m: m.group(1) + m.group(2).lower(), name) + " - Resume")
    c.setAuthor(name)
    c.setCreator("Resume")
    c.setProducer("Resume")
    lay = _Layout(doc, s, c)
    lay.run()
    c.save()
    data = out_path.read_bytes()
    return {"path": str(out_path), "sha256": hashlib.sha256(data).hexdigest(), "pages": lay.pages, "scale": s}


def _measure(doc: dict[str, Any], scale: float) -> int:
    lay = _Layout(doc, scale, None)
    lay.run()
    return lay.pages


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pdf_text(path: Path) -> str:
    """Best-effort text extraction for tests (uses pypdf if installed)."""
    try:
        from pypdf import PdfReader
    except ImportError:  # pragma: no cover
        return ""
    return "\n".join(p.extract_text() or "" for p in PdfReader(str(path)).pages)
