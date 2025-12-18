#!/usr/bin/env python3
import threading
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from pathlib import Path
import sys
import os

# Drag & drop support
try:
    from tkinterdnd2 import TkinterDnD, DND_FILES  # type: ignore
    _DND_AVAILABLE = True
except Exception:
    _DND_AVAILABLE = False

from PIL import Image, ImageTk
import pytesseract
import fitz  # PyMuPDF

import process_remitos as core

# Elegir clase base de ventana según disponibilidad de DnD
BaseTk = TkinterDnD.Tk if _DND_AVAILABLE else tk.Tk


def validate_remito_number(raw: str) -> str:
    s = ''.join(ch for ch in raw.upper() if ch.isalnum())
    # Debe ser 5 dígitos, 1 letra, 3 dígitos, 5 dígitos
    if len(s) != 14:
        return ''
    g1, g2, g3, g4 = s[:5], s[5], s[6:9], s[9:]
    g1 = core._normalize_numeric(g1)
    g3 = core._normalize_numeric(g3)
    g4 = core._normalize_numeric(g4)
    if g1.isdigit() and g2.isalpha() and g3.isdigit() and g4.isdigit():
        return f"{g1}{g2}{g3}{g4}"
    return ''

class GradientProgress(tk.Canvas):
    """Simple animated gradient progress bar (indeterminate)."""
    def __init__(self, master, width=400, height=10,
                 track='#1a222c', start='#2EC9F8', middle="#6388AA", end='#8F39FF', pre_start="#B176C9"):
        super().__init__(master, width=width, height=height,
                         highlightthickness=0, bg=track)
        self._track = track
        self._start = start
        self._middle = middle
        self._end = end
        self._pre_start = pre_start
        self._img = None
        self._img_id = None
        self._running = False
        self._offset = 0
        self._anim_after = None
        self.bind('<Configure>', self._on_resize)

    def _on_resize(self, event):
        self._build_gradient(max(1, event.width), max(1, event.height))

    def _hex_to_rgb(self, hx):
        hx = hx.lstrip('#')
        return tuple(int(hx[i:i+2], 16) for i in (0, 2, 4))

    def _rgb_to_hex(self, r, g, b):
        return f'#{r:02X}{g:02X}{b:02X}'

    def _build_gradient(self, w, h):
        # Create a left->right gradient image and tile it twice for smooth scroll
        try:
            w = int(w)
            h = int(h)
        except Exception:
            w = int(float(w))
            h = int(float(h))
        w = max(1, w)
        h = max(1, h)
        pre_start = self._hex_to_rgb(self._pre_start)
        start = self._hex_to_rgb(self._start)
        middle = self._hex_to_rgb(self._middle)
        end = self._hex_to_rgb(self._end)
        # Use PhotoImage; build one scanline and copy
        img = tk.PhotoImage(width=max(2, int(w*2)), height=int(h))
        line = []

        # Piecewise HSV gradient with eased interpolation to preserve vivid colors
        import colorsys

        def rgb_to_hsv(c):
            r, g, b = c
            return colorsys.rgb_to_hsv(r/255.0, g/255.0, b/255.0)

        def hsv_to_rgb(hu, s, v):
            r, g, b = colorsys.hsv_to_rgb(hu, s, v)
            return int(r*255 + 0.5), int(g*255 + 0.5), int(b*255 + 0.5)

        def hue_lerp(h0, h1, t):
            # shortest-path hue interpolation
            dh = ((h1 - h0 + 0.5) % 1.0) - 0.5
            h = (h0 + dh * t) % 1.0
            return h

        def ease(t):
            return t * t * (3.0 - 2.0 * t)

        stops = [
            (0.00, rgb_to_hsv(pre_start)),
            (0.12, rgb_to_hsv(start)),
            (0.55, rgb_to_hsv(middle)),
            (1.00, rgb_to_hsv(end)),
        ]

        n = max(1, w - 1)
        for x in range(w):
            t = x / n
            # find segment
            for i in range(len(stops) - 1):
                t0, c0 = stops[i]
                t1, c1 = stops[i + 1]
                if t <= t1 or i == len(stops) - 2:
                    u = 0.0 if t1 == t0 else (t - t0) / (t1 - t0)
                    u = ease(u)
                    hu = hue_lerp(c0[0], c1[0], u)
                    s = c0[1] + (c1[1] - c0[1]) * u
                    v = c0[2] + (c1[2] - c0[2]) * u
                    r, g, b = hsv_to_rgb(hu, s, v)
                    line.append(self._rgb_to_hex(r, g, b))
                    break
        # tile with mirror to avoid visible seams when scrolling
        pal = '{' + ' '.join(line + list(reversed(line))) + '}'
        for y in range(h):
            img.put(pal, to=(0, y))
        self.delete('all')
        self.configure(bg=self._track)
        self._img = img
        self._img_id = self.create_image(0, h//2, image=self._img, anchor='w')
        self._offset = 0

    def start(self, interval_ms=30):
        if self._running:
            return
        self._running = True
        self._animate(interval_ms)

    def _animate(self, interval_ms):
        if not self._running or self._img is None:
            return
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 1 or h <= 1:
            self._anim_after = self.after(interval_ms, lambda: self._animate(interval_ms))
            return
        # scroll image by a few pixels
        self._offset = (self._offset + 4) % (w)
        self.coords(self._img_id, -self._offset, h//2)
        self._anim_after = self.after(interval_ms, lambda: self._animate(interval_ms))

    def stop(self):
        self._running = False
        if self._anim_after is not None:
            try:
                self.after_cancel(self._anim_after)
            except Exception:
                pass
            self._anim_after = None

class ReviewWindow(tk.Toplevel):
    def __init__(self, master, unresolved, outdir: Path):
        super().__init__(master)
        self.title("Revisión manual de remitos")
        self.unresolved = unresolved
        self.outdir = outdir
        self.idx = 0
        self.resolved = 0

        self.canvas = tk.Canvas(self, width=800, height=800, bg='#333')
        self.canvas.grid(row=0, column=0, columnspan=4, sticky='nsew', padx=8, pady=8)

        tk.Label(self, text="Numero de remito (14 digitos o 12 digitos):").grid(row=1, column=0, sticky='w', padx=8)
        self.entry = ttk.Entry(self, width=40)
        self.entry.grid(row=1, column=1, sticky='w')
        self.save_btn = ttk.Button(self, text="Guardar y siguiente", command=self.save_and_next)
        self.save_btn.grid(row=1, column=2, padx=4)
        self.skip_btn = ttk.Button(self, text="Saltar", command=self.skip)
        self.skip_btn.grid(row=1, column=3, padx=4)

        self.nav_prev = ttk.Button(self, text="← Anterior", command=self.prev_item)
        self.nav_prev.grid(row=2, column=0, pady=6)
        self.nav_next = ttk.Button(self, text="Siguiente →", command=self.next_item)
        self.nav_next.grid(row=2, column=1, pady=6)

        self.status = tk.StringVar(value=f"Pendientes: {len(self.unresolved)}")
        ttk.Label(self, textvariable=self.status).grid(row=2, column=2, columnspan=2, sticky='e', padx=8)

        self.grid_columnconfigure(0, weight=1)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        self._imgtk = None
        self.load_current()

    def load_current(self):
        if not self.unresolved:
            self.finish()
            return
        item = self.unresolved[self.idx]
        pdf: Path = item['pdf']
        mode = item.get('mode', 'page')
        page_index = item.get('page_index')
        try:
            doc = fitz.open(pdf)
            if mode == 'pdf' or page_index is None:
                page = doc.load_page(0)
            else:
                page = doc.load_page(page_index)
            pil = core.render_page_image(page, dpi=180)
            doc.close()
        except Exception as e:
            messagebox.showerror("Error", f"No se pudo renderizar la página: {e}")
            return

        # escalar para caber en canvas
        max_w, max_h = 800, 1000
        w, h = pil.size
        scale = min(max_w / w, max_h / h, 1.0)
        if scale < 1.0:
            pil = pil.resize((int(w * scale), int(h * scale)))
        self._imgtk = ImageTk.PhotoImage(pil)
        self.canvas.delete('all')
        self.canvas.create_image(max_w // 2, 10, image=self._imgtk, anchor='n')
        self.entry.delete(0, tk.END)
        self.entry.focus_set()
        self.update_status()

    def update_status(self):
        self.status.set(f"Pendientes: {len(self.unresolved)} | Actual: {self.idx + 1}/{len(self.unresolved)} | Resueltos: {self.resolved}")

    def next_item(self):
        if not self.unresolved:
            self.finish()
            return
        self.idx = (self.idx + 1) % len(self.unresolved)
        self.load_current()

    def prev_item(self):
        if not self.unresolved:
            self.finish()
            return
        self.idx = (self.idx - 1) % len(self.unresolved)
        self.load_current()

    def save_and_next(self):
        raw_in = self.entry.get()
        num = validate_remito_number(raw_in)
        if not num:
            messagebox.showwarning(
                "Número inválido",
                "Ingrese un número (14 dígitos 6-3-5, o 12 dígitos 4+8) o un nombre de nota/documento (se sanitiza a un nombre de archivo)."
            )
            return
        item = self.unresolved[self.idx]
        pdf: Path = item['pdf']
        mode = item.get('mode', 'page')
        page_index = item.get('page_index')
        try:
            dst = self.outdir / f"{num}.pdf"
            if mode == 'pdf' or page_index is None:
                # Copiar PDF completo con nombre indicado
                core.copy_full_pdf(pdf, dst)
            else:
                # Guardar solo la página indicada
                if dst.exists():
                    base = self.outdir / f"{num}"
                    k = 1
                    while (self.outdir / f"{base.name}_{k}.pdf").exists():
                        k += 1
                    dst = self.outdir / f"{base.name}_{k}.pdf"
                doc = fitz.open(pdf)
                core.save_single_page_pdf(doc, page_index, dst)
                doc.close()
        except Exception as e:
            messagebox.showerror("Error", f"No se pudo guardar la página: {e}")
            return

        # quitar de pendientes
        del self.unresolved[self.idx]
        self.resolved += 1
        if self.idx >= len(self.unresolved):
            self.idx = 0
        if not self.unresolved:
            self.finish()
            return
        self.load_current()

    def skip(self):
        self.next_item()

    def finish(self):
        messagebox.showinfo("Revisión", "Revisión finalizada.")
        self.destroy()


class App(BaseTk):
    def __init__(self):
        super().__init__()
        self.title("Renombrar Remitos (ZIP → OCR → Revisión → ZIP)")
        # Altura mínima para evitar recortes en pantallas con escalado
        try:
            self.minsize(700, 320)
        except Exception:
            pass

        # Estilos y encabezado de marca
        self._setup_brand_style()
        self._setup_header()

        self.zip_var = tk.StringVar()
        self.out_var = tk.StringVar()
        self.log_var = tk.StringVar(value="Listo.")

        frm = ttk.Frame(self, padding=10, style='Brand.TFrame')
        frm.grid(row=1, column=0, sticky='nsew')
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        # ZIP
        ttk.Label(frm, text="ZIP de remitos:", style='Brand.TLabel').grid(row=0, column=0, sticky='w')
        self.zip_entry = ttk.Entry(frm, textvariable=self.zip_var, width=60)
        self.zip_entry.grid(row=0, column=1, sticky='ew')
        ttk.Button(frm, text="Buscar...", command=self.browse_zip, style='Brand.TButton').grid(row=0, column=2)

        # Output dir
        ttk.Label(frm, text="Carpeta de salida:", style='Brand.TLabel').grid(row=1, column=0, sticky='w')
        ttk.Entry(frm, textvariable=self.out_var, width=60).grid(row=1, column=1, sticky='ew')
        ttk.Button(frm, text="Elegir...", command=self.browse_out, style='Brand.TButton').grid(row=1, column=2)

        # Progreso y acciones
        # Modo de procesamiento
        self.mode_var = tk.StringVar(value='page')
        ttk.Label(frm, text="Modo:", style='Brand.TLabel').grid(row=2, column=0, sticky='w')
        mode_frame = ttk.Frame(frm, style='Brand.TFrame')
        mode_frame.grid(row=2, column=1, sticky='w')
        ttk.Radiobutton(mode_frame, text="Un remito por página", value='page', variable=self.mode_var).pack(side='left')
        ttk.Radiobutton(mode_frame, text="Un remito por PDF", value='pdf', variable=self.mode_var).pack(side='left', padx=(10,0))

        # DPI OCR
        ttk.Label(frm, text="DPI OCR:").grid(row=3, column=0, sticky='w')
        self.dpi_var = tk.StringVar(value='160')
        ttk.Entry(frm, textvariable=self.dpi_var, width=8).grid(row=3, column=1, sticky='w')

        # Zona visible para arrastrar y soltar (oculta por defecto)
        self.drop_zone = tk.Label(
            frm,
            text="Arrastrá y soltá el ZIP aquí",
            bg="#0d1117",
            fg="#E6EDF3",
            bd=2,
            relief="ridge",
            padx=10,
            pady=14,
            anchor='center'
        )
        # No la mostramos inicialmente; se mostrará en eventos de drag
        self.drop_zone_visible = False
        if _DND_AVAILABLE:
            try:
                self.drop_zone.drop_target_register(DND_FILES)
                self.drop_zone.dnd_bind('<<Drop>>', self.on_drop)
                self.drop_zone.dnd_bind('<<DropEnter>>', self.on_drag_enter)
                self.drop_zone.dnd_bind('<<DropPosition>>', self.on_drag_motion)
                self.drop_zone.dnd_bind('<<DropLeave>>', self.on_drag_leave)
            except Exception:
                pass

        # Barra de progreso con gradiente (indeterminada)
        self.pb = GradientProgress(frm, height=10)
        self.pb.grid(row=5, column=0, columnspan=3, sticky='ew', pady=(8, 4))
        self.btn_process = ttk.Button(frm, text="Procesar", command=self.on_process)
        self.btn_process.grid(row=6, column=1, pady=8, sticky='w')
        self.btn_zip = ttk.Button(frm, text="Generar ZIP", command=self.on_zip, state='disabled')
        self.btn_zip.grid(row=6, column=2, pady=8, sticky='w')

        ttk.Label(frm, textvariable=self.log_var).grid(row=7, column=0, columnspan=3, sticky='w', pady=(8, 0))

        for c in range(3):
            frm.grid_columnconfigure(c, weight=1)

        # Usar Optional[Path] para compatibilidad Python < 3.10
        self.outdir_path: Path = None  # type: ignore[assignment]
        self.unresolved = []

        # Intentar configurar Tesseract embebido automáticamente y TESSDATA_PREFIX
        self._configure_embedded_tesseract()

        # Arrastrar y soltar ZIP (si tkinterdnd2 está disponible)
        if _DND_AVAILABLE:
            try:
                # Overlay de "Soltá aquí" oculto por defecto
                self.drop_overlay = tk.Label(
                    self,
                    text="Soltá aquí el ZIP",
                    font=("Segoe UI", 14, "bold"),
                    bg="#e9ffe9",
                    fg="#0a6a0a",
                    bd=2,
                    relief="solid",
                    padx=20,
                    pady=12,
                )
                self.drop_overlay.place_forget()

                # Registrar drag & drop en ventana y en el input ZIP
                self.drop_target_register(DND_FILES)
                self.dnd_bind('<<Drop>>', self.on_drop)
                self.dnd_bind('<<DropEnter>>', self.on_drag_enter)
                self.dnd_bind('<<DropPosition>>', self.on_drag_motion)
                self.dnd_bind('<<DropLeave>>', self.on_drag_leave)

                self.zip_entry.drop_target_register(DND_FILES)
                self.zip_entry.dnd_bind('<<Drop>>', self.on_drop)
                self.zip_entry.dnd_bind('<<DropEnter>>', self.on_drag_enter)
                self.zip_entry.dnd_bind('<<DropPosition>>', self.on_drag_motion)
                self.zip_entry.dnd_bind('<<DropLeave>>', self.on_drag_leave)

                # Registrar también el frame principal (cubre la ventana)
                frm.drop_target_register(DND_FILES)
                frm.dnd_bind('<<Drop>>', self.on_drop)
                frm.dnd_bind('<<DropEnter>>', self.on_drag_enter)
                frm.dnd_bind('<<DropPosition>>', self.on_drag_motion)
                frm.dnd_bind('<<DropLeave>>', self.on_drag_leave)
            except Exception:
                pass

        # Si se arrastra un ZIP al exe (argv), autocompletar
        if len(sys.argv) > 1:
            p = Path(sys.argv[1])
            if p.exists() and p.suffix.lower() == '.zip':
                self.zip_var.set(str(p))

    def _resource_path(self, rel: str) -> Path:
        try:
            if getattr(sys, 'frozen', False):
                base = Path(getattr(sys, '_MEIPASS', Path('.')))
            else:
                base = Path(__file__).parent
        except Exception:
            base = Path(__file__).parent
        return (base / rel)

    def _setup_header(self):
        header = ttk.Frame(self)
        header.grid(row=0, column=0, sticky='new')
        header.grid_columnconfigure(1, weight=1)
        # Logo
        self._logo_imgtk = None
        logo_path = self._resource_path('tucumind.png')
        if logo_path.exists():
            try:
                img = Image.open(logo_path)
                icon = img.copy().resize((24, 24))
                self._logo_imgtk = ImageTk.PhotoImage(img.resize((36, 36)))
                try:
                    self.iconphoto(True, ImageTk.PhotoImage(icon))
                except Exception:
                    pass
                ttk.Label(header, image=self._logo_imgtk).grid(row=0, column=0, padx=(10,8), pady=8)
            except Exception:
                pass
        ttk.Label(header, text='Tucumind • Renombrar Remitos').grid(row=0, column=1, sticky='w', pady=8)

    def _setup_brand_style(self):
        PRIMARY = '#2EC9F8'
        ACCENT = '#8F39FF'
        BG = "#dfdfdf"
        FG = "#000000"

        try:
            style = ttk.Style()
            style.theme_use('clam')
        except Exception:
            style = ttk.Style()
        # Fondo general
        try:
            self.configure(bg=BG)
        except Exception:
            pass
        style.configure('.', background=BG, foreground=FG)
        # Contenedores y textos
        style.configure('TFrame', background=BG)
        style.configure('TLabel', background=BG, foreground=FG)
        style.configure('Brand.TFrame', background=BG)
        style.configure('Brand.TLabel', background=BG, foreground=FG)
        style.configure('Muted.TLabel', background=BG, foreground='#9aa4ad')
        # Botones
        style.configure('TButton', font=('Segoe UI', 10))
        style.map('TButton', background=[('active', ACCENT)])
        style.configure('Brand.TButton', font=('Segoe UI', 10))
        style.map('Brand.TButton', background=[('active', ACCENT)])
        # Radiobuttons
        style.configure('TRadiobutton', background=BG, foreground=FG)
        style.configure('Brand.TRadiobutton', background=BG, foreground=FG)
        # Entry
        style.configure('TEntry', fieldbackground="#ffffff", foreground=FG, insertcolor=FG)
        # Progressbar
        style.configure('Horizontal.TProgressbar', troughcolor='#1a222c', background=PRIMARY)
        style.configure('Brand.Horizontal.TProgressbar', troughcolor='#1a222c', background=PRIMARY)

    def browse_zip(self):
        p = filedialog.askopenfilename(title="Seleccionar ZIP", filetypes=[("ZIP", "*.zip")])
        if p:
            self.zip_var.set(p)

    def browse_out(self):
        d = filedialog.askdirectory(title="Seleccionar carpeta de salida")
        if d:
            self.out_var.set(d)

    def _configure_embedded_tesseract(self):
        try:
            if getattr(sys, 'frozen', False):
                base = Path(getattr(sys, '_MEIPASS', Path('.')))
            else:
                base = Path(__file__).parent
            tesseract_exe = base / 'tesseract' / 'tesseract.exe'
            if tesseract_exe.exists():
                pytesseract.pytesseract.tesseract_cmd = str(tesseract_exe)
                # Establecer TESSDATA_PREFIX para que encuentre 'spa.traineddata'
                tessdata = tesseract_exe.parent / 'tessdata'
                if tessdata.exists():
                    os.environ['TESSDATA_PREFIX'] = str(tessdata)
        except Exception:
            pass

    def set_running(self, running: bool):
        if running:
            try:
                self.pb.start(30)
            except Exception:
                pass
            self.btn_process.config(state='disabled')
        else:
            try:
                self.pb.stop()
            except Exception:
                pass
            self.btn_process.config(state='normal')

    def on_drop(self, event):
        try:
            # Ocultar la franja de drop al soltar
            if hasattr(self, 'drop_zone') and getattr(self, 'drop_zone_visible', False):
                self.drop_zone.grid_remove()
                self.drop_zone_visible = False
            # Puede traer múltiples rutas; tomar la primera
            paths = self.tk.splitlist(event.data)
            if not paths:
                return
            p = Path(paths[0].strip('{}'))
            if p.is_file() and p.suffix.lower() == '.zip':
                self.zip_var.set(str(p))
            else:
                messagebox.showwarning("Archivo no soportado", "Soltá un archivo ZIP válido")
        except Exception:
            pass

    def on_drag_enter(self, event):
        try:
            # Mostrar zona de drop sólo durante el drag
            if hasattr(self, 'drop_zone') and not self.drop_zone_visible:
                self.drop_zone.grid(row=4, column=0, columnspan=3, sticky='ew', pady=(6, 2))
                self.drop_zone_visible = True
        except Exception:
            pass

    def on_drag_motion(self, event):
        # Mantener visible mientras se mueve el archivo sobre la ventana
        self.on_drag_enter(event)

    def on_drag_leave(self, event):
        try:
            if hasattr(self, 'drop_zone') and self.drop_zone_visible:
                self.drop_zone.grid_remove()
                self.drop_zone_visible = False
        except Exception:
            pass

    def on_process(self):
        zip_path = Path(self.zip_var.get()) if self.zip_var.get() else None
        if not zip_path or not zip_path.exists():
            messagebox.showwarning("Falta ZIP", "Selecciona un archivo ZIP válido")
            return
        outdir = None
        if self.out_var.get():
            outdir = Path(self.out_var.get()) / f"{zip_path.stem}__renamed_remitos"

        def work():
            try:
                self.after(0, lambda: self.set_running(True))
                try:
                    dpi = int(self.dpi_var.get())
                except Exception:
                    dpi = 160
                outdir_path, unresolved = core.process_zip_remitos(zip_path, outdir=outdir, mode=self.mode_var.get(), dpi=dpi)
                self.outdir_path = outdir_path
                self.unresolved = unresolved
                self.after(0, lambda: self.after_process())
            except Exception as e:
                self.after(0, lambda: messagebox.showerror("Error", str(e)))
            finally:
                self.after(0, lambda: self.set_running(False))

        threading.Thread(target=work, daemon=True).start()

    def after_process(self):
        if not self.outdir_path:
            return
        self.log_var.set(f"Hecho. Guardado en: {self.outdir_path} | Pendientes: {len(self.unresolved)}")
        self.btn_zip.config(state='normal')
        if self.unresolved:
            ReviewWindow(self, self.unresolved, self.outdir_path)

    def on_zip(self):
        if not self.outdir_path:
            messagebox.showwarning("Sin salida", "Primero procesa un ZIP")
            return
        zip_out = self.outdir_path.with_name(f"{self.outdir_path.name}.zip")
        try:
            core.write_zip_from_folder(self.outdir_path, zip_out)
        except Exception as e:
            messagebox.showerror("Error", f"No se pudo generar el ZIP: {e}")
            return
        messagebox.showinfo("ZIP generado", f"Archivo: {zip_out}")


# --- override: validate_remito_number para revisión manual (más permisivo) ---
def validate_remito_number(raw: str) -> str:
    """
    Permite:
    - 14 dígitos exactos (6-3-5) → se usa tal cual.
    - 12 dígitos (4+8) → se mapea a 6-3-5 con ceros: 0006-00044182 -> 00000600044182.
    - Cualquier texto (ej. notas) → se sanitiza a un nombre seguro: alfanumérico + - _ .
    """
    s = ''.join(ch for ch in raw.upper() if ch.isalnum())
    if not s:
        return ''
    s = core._normalize_numeric(s)
    # 14 dígitos
    if s.isdigit() and len(s) == 14:
        return s
    # 4+8 -> 6-3-5
    if s.isdigit() and len(s) == 12:
        g1 = s[:4].zfill(6)
        g2 = s[4:]
        mid = g2[:3].zfill(3)
        tail = g2[3:].zfill(5)
        return f"{g1}{mid}{tail}"
    # Fallback: sanitizar a nombre seguro (para notas u otros documentos)
    safe = []
    for ch in raw.strip():
        if ch.isalnum():
            safe.append(ch)
        elif ch in ('-', '_', '.', ' '):
            safe.append('_' if ch == ' ' else ch)
        # caracteres demás se descartan
    name = ''.join(safe).strip('_')
    if name:
        # límite razonable de longitud para nombre de archivo
        return name[:80]
    return ''
# --- runtime override: ensure Tesseract path autodetection (handles 'Tesseract'/'tesseract' and Program Files) ---
def _app_tesseract_autoconf(self):
    try:
        def _looks_usable_tesseract(exe: Path) -> bool:
            try:
                if not exe.exists():
                    return False
                return True
            except Exception:
                return False

        def _prepend_path(p: Path) -> None:
            try:
                p = p.resolve()
            except Exception:
                pass
            cur = os.environ.get("PATH", "")
            parts = cur.split(os.pathsep) if cur else []
            sp = str(p)
            if sp and sp not in parts:
                os.environ["PATH"] = sp + (os.pathsep + cur if cur else "")

        if getattr(sys, 'frozen', False):
            base = Path(getattr(sys, '_MEIPASS', Path('.')))
        else:
            base = Path(__file__).parent
        candidates = [
            base / 'tesseract.exe',
            base / 'Tesseract' / 'tesseract.exe',
            base / 'tesseract' / 'tesseract.exe',
            Path('C:/Program Files/Tesseract-OCR/tesseract.exe'),
            Path('C:/Program Files (x86)/Tesseract-OCR/tesseract.exe'),
        ]
        for exe in candidates:
            if _looks_usable_tesseract(exe):
                # Asegurar que Windows encuentre las DLLs (PyInstaller suele dejarlas en sys._MEIPASS).
                _prepend_path(base)
                _prepend_path(exe.parent)
                pytesseract.pytesseract.tesseract_cmd = str(exe)
                tessdata = (base / 'tessdata') if (base / 'tessdata').exists() else (exe.parent / 'tessdata')
                if tessdata.exists():
                    # Tesseract espera que TESSDATA_PREFIX apunte al directorio que contiene los *.traineddata
                    os.environ['TESSDATA_PREFIX'] = str(tessdata)
                break
    except Exception:
        pass

App._configure_embedded_tesseract = _app_tesseract_autoconf
if __name__ == "__main__":
    App().mainloop()

