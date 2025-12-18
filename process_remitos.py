#!/usr/bin/env python3
"""
Procesar remitos (PDF escaneado) para detectar número con formato 00000X000XXXXX
y renombrar cada página como: 00000X000XXXXX.pdf (con ceros significativos).

Características:
- Recorre PDFs dentro de un ZIP y procesa cada página con OCR (Tesseract).
- Extrae el número de remito tolerando separadores (espacios/guiones) y
  confusiones comunes de OCR en los grupos numéricos (O↔0, I/L↔1, S↔5, B↔8, Z↔2).
- Devuelve lista de páginas no reconocidas para revisión manual por GUI.

Requisitos:
  pip install pytesseract Pillow PyMuPDF
  Instalar Tesseract OCR (Windows: C:\\Program Files\\Tesseract-OCR\\)

Uso CLI (solo procesamiento automático):
  python process_remitos.py --zip remitos.zip
Genera:
  <ZIP>__renamed_remitos/ con PDFs renombrados reconocidos automáticamente
  y <ZIP>__renamed_remitos.zip con los reconocidos. Las páginas no reconocidas
  se reportan por consola (para resolver en la GUI).
"""
import io
import re
import shutil
import zipfile
import argparse
from pathlib import Path
from typing import List, Tuple, Optional, Dict

import fitz  # PyMuPDF
from PIL import Image
import pytesseract


def ocr_image(img: Image.Image, psm: int = 6, lang: str = "eng") -> str:
    try:
        text = pytesseract.image_to_string(img, config=f"--psm {psm}", lang=lang)
    except pytesseract.pytesseract.TesseractError as e:
        rc = getattr(e, "status", None)
        # 0xC0000135: DLL faltante / no inicia el ejecutable (Windows).
        if rc in (3221225781, -1073741515):
            cmd = getattr(pytesseract.pytesseract, "tesseract_cmd", "tesseract")
            raise RuntimeError(
                "Tesseract no pudo iniciar (DLL faltante). "
                f"Revisa que `tesseract.exe` funcione y que su carpeta tenga todas las DLLs necesarias. "
                f"tesseract_cmd={cmd}"
            ) from e
        raise
    return re.sub(r"[ \t]+", " ", text)


def render_page_image(page: fitz.Page, dpi: int = 160) -> Image.Image:
    pix = page.get_pixmap(dpi=dpi)
    return Image.open(io.BytesIO(pix.tobytes("png")))


_NUM_AMBIGUOUS_MAP = {
    "O": "0", "o": "0", "D": "0",  # a veces 0 como O/D
    "I": "1", "l": "1", "L": "1", "|": "1",
    "S": "5", "s": "5",
    "B": "8", "b": "8",
    "Z": "2", "z": "2",
    "G": "6", "g": "6",
    "Q": "0", "q": "0",
}


def _normalize_numeric(s: str) -> str:
    return "".join(_NUM_AMBIGUOUS_MAP.get(c, c) for c in s)


# Formato esperado estricto: 6 dígitos + 3 dígitos + 5 dígitos (14 dígitos totales).
_REM_PAT = re.compile(r"(\d{6})\W*(\d{3})\W*(\d{5})")
# Variante 4+8 típica en encabezado ("REMITO 0006-00044182"), con o sin la palabra.
_REM_PAT_4_8 = re.compile(r"(?:REMITO[\s:|-]*)?(\d{4})\D*(\d{8})")


def extract_remito_number_from_text(text: str) -> Optional[str]:
    up = text.upper()
    # Prioridad: 4+8 en encabezado ("REMITO 0006-00044182") → mapear a 6-3-5
    for m in _REM_PAT_4_8.finditer(up):
        g1_raw = _normalize_numeric(m.group(1))
        g2_raw = _normalize_numeric(m.group(2))
        if g1_raw.isdigit() and len(g1_raw) == 4 and g2_raw.isdigit() and len(g2_raw) == 8:
            g1 = g1_raw.zfill(6)           # 4 -> 6 dígitos
            mid = g2_raw[:3].zfill(3)      # primeros 3 dígitos
            tail = g2_raw[3:].zfill(5)     # últimos 5 dígitos
            return f"{g1}{mid}{tail}"
    # Fallback: 6-3-5 numérico estricto (sin rellenar; si falta algo -> manual)
    for m in _REM_PAT.finditer(up):
        g1 = _normalize_numeric(m.group(1))
        g2 = _normalize_numeric(m.group(2))
        g3 = _normalize_numeric(m.group(3))
        if g1.isdigit() and g2.isdigit() and g3.isdigit():
            # Ya vienen exactos 6-3-5; no rellenamos para que OCR incompleto vaya a revisión manual.
            return f"{g1}{g2}{g3}"
    return None


def extract_remito_number_from_page(page: fitz.Page, dpi: int = 160) -> Optional[str]:
    # Intentar primero zonas superiores derechas y centro-superior.
    rect = page.rect
    regions = [
        # Top-right estrecho
        (rect.width * 0.60, 0, rect.width * 0.98, rect.height * 0.22),
        # Top-right un poco más ancho
        (rect.width * 0.50, 0, rect.width * 0.98, rect.height * 0.30),
        # Top-center
        (rect.width * 0.20, 0, rect.width * 0.80, rect.height * 0.30),
    ]

    for (x0, y0, x1, y1) in regions:
        crop = fitz.Rect(x0, y0, x1, y1)
        try:
            pix = page.get_pixmap(clip=crop, dpi=dpi)
            img = Image.open(io.BytesIO(pix.tobytes("png")))
        except Exception:
            continue
        text = ocr_image(img, psm=7)
        num = extract_remito_number_from_text(text)
        if num:
            return num
        # Segundo intento con otro PSM
        text = ocr_image(img, psm=6)
        num = extract_remito_number_from_text(text)
        if num:
            return num

    return None


def save_single_page_pdf(src_doc: fitz.Document, page_index: int, dst_path: Path) -> None:
    new_doc = fitz.open()
    new_doc.insert_pdf(src_doc, from_page=page_index, to_page=page_index)
    new_doc.save(dst_path)
    new_doc.close()


def _unique_path(dst: Path) -> Path:
    if not dst.exists():
        return dst
    base = dst.with_suffix("")
    ext = dst.suffix
    k = 1
    while True:
        cand = base.with_name(f"{base.name}_{k}").with_suffix(ext)
        if not cand.exists():
            return cand
        k += 1


def copy_full_pdf(src_pdf: Path, dst_path: Path) -> None:
    dst_path = _unique_path(dst_path)
    shutil.copy2(src_pdf, dst_path)


def process_zip_remitos(zip_path: Path, outdir: Optional[Path] = None, dpi: int = 160, mode: str = "page") -> Tuple[Path, List[Dict]]:
    """
    Procesa un ZIP con PDFs. Devuelve:
      - outdir: carpeta donde se guardan los PDFs renombrados (solo los reconocidos)
      - unresolved: lista de dicts { 'pdf': Path, 'page_index': int }
    """
    workdir = zip_path.with_suffix("")  # carpeta temporal extraída
    outdir = outdir or Path(f"{zip_path.stem}__renamed_remitos")

    if workdir.exists():
        shutil.rmtree(workdir)
    if outdir.exists():
        shutil.rmtree(outdir)
    workdir.mkdir(parents=True, exist_ok=True)
    outdir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(zip_path, "r") as z:
        z.extractall(workdir)

    pdfs = sorted(workdir.rglob("*.pdf"))
    if not pdfs:
        print("[ERROR] No se encontraron PDFs en el ZIP.")
        return outdir, []

    unresolved: List[Dict] = []

    for pdf in pdfs:
        print(f"[INFO] Procesando: {pdf.name}")
        if mode == "pdf":
            # Un remito por PDF: extraer número del documento (página 1)
            try:
                doc = fitz.open(pdf)
                page = doc.load_page(0)
                num = extract_remito_number_from_page(page, dpi=dpi)
                doc.close()
            except Exception:
                num = None
            if num:
                dst = outdir / f"{num}.pdf"
                copy_full_pdf(pdf, dst)
                print(f"[OK] {pdf.name}: {Path(dst).name}")
            else:
                print(f"[PENDIENTE] {pdf.name}: No se detectó número")
                unresolved.append({"pdf": pdf, "page_index": None, "mode": "pdf"})
        else:
            # Un remito por página (por defecto)
            doc = fitz.open(pdf)
            for i in range(doc.page_count):
                page = doc.load_page(i)
                num = extract_remito_number_from_page(page, dpi=dpi)
                if num:
                    dst = outdir / f"{num}.pdf"
                    dst = _unique_path(dst)
                    save_single_page_pdf(doc, i, dst)
                    print(f"[OK] {pdf.name} p{i+1}: {Path(dst).name}")
                else:
                    print(f"[PENDIENTE] {pdf.name} p{i+1}: No se detectó número")
                    unresolved.append({"pdf": pdf, "page_index": i, "mode": "page"})
            doc.close()

    return outdir, unresolved


def write_zip_from_folder(folder: Path, zip_out: Optional[Path] = None) -> Path:
    zip_out = zip_out or folder.with_name(f"{folder.name}.zip")
    with zipfile.ZipFile(zip_out, "w", compression=zipfile.ZIP_DEFLATED) as z:
        for p in sorted(folder.rglob("*.pdf")):
            z.write(p, arcname=p.relative_to(folder).as_posix())
    return zip_out


def main_cli():
    ap = argparse.ArgumentParser()
    ap.add_argument("--zip", required=True, help="Ruta al ZIP con PDFs de remitos")
    ap.add_argument("--mode", choices=["page", "pdf"], default="page", help="Modo: 'page' (un remito por página) o 'pdf' (un remito por PDF)")
    args = ap.parse_args()
    zip_path = Path(args.zip)

    outdir, unresolved = process_zip_remitos(zip_path, mode=args.mode)
    zip_out = Path(f"{zip_path.stem}__renamed_remitos.zip")
    write_zip_from_folder(outdir, zip_out=zip_out)
    print(f"[LISTO] ZIP generado con reconocidos: {zip_out.name}")
    if unresolved:
        print(f"[ATENCIÓN] Páginas no reconocidas: {len(unresolved)}. Resolver en la GUI.")


if __name__ == "__main__":
    main_cli()
