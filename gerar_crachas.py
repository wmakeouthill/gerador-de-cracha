"""Gerador de Crachás em Lote — Rio Sul Supermercados"""

import json
import os
import sys
import threading
from pathlib import Path

import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageDraw, ImageFont, ImageFilter


def _app_base() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _resource_base() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def _asset_path(name: str) -> Path | None:
    for base in (_app_base(), _resource_base()):
        path = base / "assets" / name
        if path.exists():
            return path
    return None


def _ensure_runtime_dirs() -> None:
    for folder in ("assets", "fotos", "crachas"):
        (_app_base() / folder).mkdir(exist_ok=True)

# ── Dimensões base; podem ser sobrescritas via config.json
BADGE_W = 638
BADGE_H = 1004
DESIGN_RATIO = BADGE_W / BADGE_H
CORNER_R = 42

# ── Paleta de cores padrão (R, G, B)
BLACK     = (0,   0,   0)
WHITE     = (255, 255, 255)
BLUE      = (24,   0, 173)
YELLOW    = (250, 223,  60)
DARK_TEXT = (20,  20,  20)
PHOTO_BORDER = BLUE
PILL_COLOR = YELLOW
SITE_COLOR = (255, 227, 21)


def _hex(h: str) -> tuple[int, int, int]:
    h = h.lstrip('#')
    return tuple(int(h[i:i+2], 16) for i in (0, 2, 4))


def load_config_from_dict(cfg: dict) -> None:
    """Aplica um dicionário de config nas variáveis globais de cor/tamanho."""
    global BADGE_W, BADGE_H, BLUE, YELLOW, BLACK, WHITE, DARK_TEXT
    global PHOTO_BORDER, PILL_COLOR, SITE_COLOR
    if 'widthMm' in cfg:
        BADGE_W = int(float(cfg['widthMm']) / 25.4 * 200)
        BADGE_H = int(BADGE_W / DESIGN_RATIO)
    if 'bg'          in cfg: BLACK     = _hex(cfg['bg'])
    if 'blobPrimary' in cfg: BLUE      = _hex(cfg['blobPrimary'])
    if 'blobAccent'  in cfg: YELLOW    = _hex(cfg['blobAccent'])
    if 'photoBorder' in cfg: PHOTO_BORDER = _hex(cfg['photoBorder'])
    elif 'blobPrimary' in cfg: PHOTO_BORDER = BLUE
    if 'pillColor'   in cfg: PILL_COLOR = _hex(cfg['pillColor'])
    elif 'blobAccent' in cfg: PILL_COLOR = YELLOW
    if 'nameColor'   in cfg: WHITE     = _hex(cfg['nameColor'])
    if 'cargoColor'  in cfg: DARK_TEXT = _hex(cfg['cargoColor'])
    if 'siteColor'   in cfg: SITE_COLOR = _hex(cfg['siteColor'])
    elif 'blobAccent' in cfg: SITE_COLOR = YELLOW


def load_config() -> dict:
    """Lê config.json (salvo pelo preview) e aplica nas globais."""
    cfg_path = _app_base() / 'config.json'
    if not cfg_path.exists():
        return {}
    try:
        cfg = json.loads(cfg_path.read_text(encoding='utf-8'))
        load_config_from_dict(cfg)
        return cfg
    except Exception:
        return {}

EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}

# ---------------------------------------------------------------------------
# Helpers de fonte
# ---------------------------------------------------------------------------
_FONT_CACHE: dict = {}

def _load_font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    key = (size, bold)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]

    candidates_bold = [
        "C:/Windows/Fonts/arialbd.ttf",
        "C:/Windows/Fonts/calibrib.ttf",
        "C:/Windows/Fonts/verdanab.ttf",
        "C:/Windows/Fonts/trebucbd.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    candidates_regular = [
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/calibri.ttf",
        "C:/Windows/Fonts/verdana.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    paths = candidates_bold if bold else candidates_regular
    for p in paths:
        try:
            font = ImageFont.truetype(p, size)
            _FONT_CACHE[key] = font
            return font
        except Exception:
            pass
    font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


# ---------------------------------------------------------------------------
# Helpers de desenho
# ---------------------------------------------------------------------------

def _rounded_mask(w: int, h: int, r: int) -> Image.Image:
    """Máscara L com cantos arredondados (para clipping)."""
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, w - 1, h - 1], radius=r, fill=255)
    return mask


def _circle_crop(img: Image.Image, diameter: int) -> Image.Image:
    """Recorta a imagem em círculo com anti-aliasing 4×."""
    scale = 4
    big = img.resize((diameter * scale, diameter * scale), Image.LANCZOS)
    mask = Image.new("L", (diameter * scale, diameter * scale), 0)
    ImageDraw.Draw(mask).ellipse([0, 0, diameter * scale - 1, diameter * scale - 1], fill=255)
    out = Image.new("RGBA", (diameter * scale, diameter * scale), (0, 0, 0, 0))
    src = big.convert("RGBA")
    out.paste(src, (0, 0))
    out.putalpha(mask)
    return out.resize((diameter, diameter), Image.LANCZOS)


def _remove_white_bg(img: Image.Image, threshold: int = 235) -> Image.Image:
    """Torna pixels quase-brancos/cinzas transparentes e faz autocrop."""
    img = img.convert("RGBA")
    data = img.getdata()
    new_data = []
    for r, g, b, a in data:
        if r >= threshold and g >= threshold and b >= threshold:
            new_data.append((r, g, b, 0))
        else:
            new_data.append((r, g, b, a))
    img.putdata(new_data)
    # autocrop: remove bordas totalmente transparentes
    bbox = img.getbbox()
    if bbox:
        img = img.crop(bbox)
    return img


_LAYER_TEMPLATE_CACHE: dict[tuple[int, int], tuple[Image.Image, Image.Image]] = {}


def _near_color(c: tuple[int, int, int], target: tuple[int, int, int],
                tolerance: int = 4) -> bool:
    return all(abs(c[i] - target[i]) <= tolerance for i in range(3))


def _find_front_template() -> Path | None:
    fixed = _asset_path("template_front.png")
    if fixed:
        return fixed
    for base in (_app_base(), _resource_base()):
        for p in sorted(base.glob("www.supermercadosriosul.com.br*.png")):
            try:
                with Image.open(p) as img:
                    probe = img.convert("RGB")
                    if probe.size[0] >= 500 and probe.getpixel((0, 0)) != (255, 255, 255):
                        return p
            except Exception:
                pass
    return None


def _front_layer_masks(w: int, h: int) -> tuple[Image.Image, Image.Image] | None:
    key = (w, h)
    if key in _LAYER_TEMPLATE_CACHE:
        return _LAYER_TEMPLATE_CACHE[key]

    template = _find_front_template()
    if not template:
        return None

    with Image.open(template) as src:
        img = src.convert("RGB")

    tw, th = img.size
    blue_mask = Image.new("L", img.size, 0)
    yellow_mask = Image.new("L", img.size, 0)
    blue_px = blue_mask.load()
    yellow_px = yellow_mask.load()
    source_px = img.load()

    for y in range(th):
        for x in range(tw):
            c = source_px[x, y]
            if y < th * 0.66 and _near_color(c, (24, 0, 173), 4):
                blue_px[x, y] = 255
            elif y < th * 0.18 and _near_color(c, (250, 223, 60), 6):
                yellow_px[x, y] = 255

    if (tw, th) != (w, h):
        blue_mask = blue_mask.resize((w, h), Image.LANCZOS)
        yellow_mask = yellow_mask.resize((w, h), Image.LANCZOS)

    masks = (blue_mask, yellow_mask)
    _LAYER_TEMPLATE_CACHE[key] = masks
    return masks


def _paste_front_template_layers(canvas: Image.Image, w: int, h: int) -> bool:
    masks = _front_layer_masks(w, h)
    if not masks:
        return False

    blue_mask, yellow_mask = masks
    yellow = Image.new("RGBA", (w, h), (*YELLOW, 255))
    blue = Image.new("RGBA", (w, h), (*BLUE, 255))
    canvas.paste(yellow, (0, 0), yellow_mask)
    canvas.paste(blue, (0, 0), blue_mask)
    return True


def _paste_logo(canvas: Image.Image, logo_path: str,
                max_w: int, max_h: int, cx: int, cy: int,
                remove_white: bool = True) -> None:
    """Carrega, redimensiona e cola logo centralizado em (cx, cy)."""
    try:
        logo = Image.open(logo_path).convert("RGBA")
        if remove_white:
            logo = _remove_white_bg(logo)
        logo.thumbnail((max_w, max_h), Image.LANCZOS)
        lw, lh = logo.size
        x, y = cx - lw // 2, cy - lh // 2
        canvas.paste(logo, (x, y), logo)
    except Exception:
        pass


# ---------------------------------------------------------------------------
# Geração da frente do crachá
# ---------------------------------------------------------------------------

def _draw_front_reference(photo_path: str, nome: str, cargo: str,
                          logo_riosul: str, logo_grupo_rc: str,
                          photo_offset_x_frac: float = 0.0,
                          photo_offset_y_frac: float = 0.0,
                          photo_scale: float = 1.0) -> Image.Image:
    W, H = BADGE_W, BADGE_H
    result = Image.new("RGBA", (W, H), (*BLACK, 255))
    draw = ImageDraw.Draw(result)

    used_template = _paste_front_template_layers(result, W, H)
    if not used_template:
        # Base fiel ao modelo de referencia.
        draw.polygon([
            (int(W * 0.500), 0),
            (W, 0),
            (W, int(H * 0.133)),
            (int(W * 0.697), int(H * 0.125)),
        ], fill=(*YELLOW, 255))
        draw.polygon([
            (0, 0),
            (int(W * 0.500), 0),
            (int(W * 0.792), int(H * 0.184)),
            (0, int(H * 0.418)),
        ], fill=(*BLUE, 255))

        arc_cx, arc_cy = int(W * 0.828), int(H * 0.259)
        arc_rx, arc_ry = int(W * 0.249), int(H * 0.157)
        draw.ellipse(
            [arc_cx - arc_rx, arc_cy - arc_ry, arc_cx + arc_rx, arc_cy + arc_ry],
            fill=(*BLACK, 255),
        )

    slot_x = int(W * 0.307)
    slot_y = int(H * 0.038)
    slot_w = int(W * 0.386)
    slot_h = int(H * 0.034)
    inset = max(2, int(W * 0.006))
    draw.rounded_rectangle(
        [slot_x, slot_y, slot_x + slot_w, slot_y + slot_h],
        radius=slot_h // 2,
        fill=(*BLACK, 255),
    )
    draw.rounded_rectangle(
        [
            slot_x + inset, slot_y + inset,
            slot_x + slot_w - inset, slot_y + slot_h - inset,
        ],
        radius=max(1, (slot_h - inset * 2) // 2),
        fill=WHITE,
    )

    ring_cx = int(W * 0.513)
    ring_cy = int(H * 0.396)
    ring_r = int(W * 0.360)
    if not used_template:
        draw.ellipse(
            [ring_cx - ring_r, ring_cy - ring_r, ring_cx + ring_r, ring_cy + ring_r],
            fill=(*PHOTO_BORDER, 255),
        )

    photo_cx = int(W * 0.513)
    photo_cy = int(H * 0.374)
    photo_r = int(W * 0.310)
    photo_border = max(3, int(W * 0.014))
    br = photo_r + photo_border
    draw.ellipse(
        [photo_cx - br, photo_cy - br, photo_cx + br, photo_cy + br],
        fill=(*BLACK, 255),
    )

    try:
        photo = Image.open(photo_path).convert("RGBA")
        pw, ph = photo.size
        side = min(pw, ph)
        photo = photo.crop(((pw-side)//2, (ph-side)//2, (pw+side)//2, (ph+side)//2))

        scaled_d = max(2, int(photo_r * 2 * photo_scale))
        photo = photo.resize((scaled_d, scaled_d), Image.LANCZOS)

        cc = Image.new("RGBA", (photo_r*2, photo_r*2), (0, 0, 0, 0))
        px = photo_r - scaled_d//2 + int(photo_offset_x_frac * photo_r * 2)
        py = photo_r - scaled_d//2 + int(photo_offset_y_frac * photo_r * 2)
        cc.paste(photo, (px, py))

        cmask = Image.new("L", (photo_r*2, photo_r*2), 0)
        ImageDraw.Draw(cmask).ellipse([0, 0, photo_r*2-1, photo_r*2-1], fill=255)
        cc.putalpha(cmask)
        result.paste(cc, (photo_cx - photo_r, photo_cy - photo_r), cc)
    except Exception:
        draw.ellipse([photo_cx-photo_r, photo_cy-photo_r,
                      photo_cx+photo_r, photo_cy+photo_r], fill=(70, 70, 70))

    font_nome = _load_font(max(10, int(W * 0.075)), bold=True)
    draw.text((W//2, int(H * 0.660)), nome.upper(),
              font=font_nome, fill=WHITE, anchor="mm")

    font_cargo = _load_font(max(8, int(W * 0.042)), bold=True)
    bbox = draw.textbbox((0, 0), cargo.upper(), font=font_cargo)
    pill_w = max(bbox[2] - bbox[0] + int(W * 0.140), int(W * 0.459))
    pill_w = min(pill_w, int(W * 0.840))
    pill_h = int(H * 0.050)
    pill_x = (W - pill_w) // 2
    pill_y = int(H * 0.702)
    draw.rounded_rectangle([pill_x, pill_y, pill_x+pill_w, pill_y+pill_h],
                            radius=pill_h//2, fill=PILL_COLOR)
    draw.text((W//2, pill_y + pill_h//2), cargo.upper(),
              font=font_cargo, fill=DARK_TEXT, anchor="mm")

    _paste_logo(result, logo_grupo_rc, int(W*.130), int(W*.130),
                int(W*.176), int(H*.862))
    _paste_logo(result, logo_riosul, int(W*.455), int(H*.095),
                W // 2, int(H*.872))

    font_site = _load_font(max(8, int(W * 0.041)), bold=True)
    draw.text((W//2, int(H * 0.940)), "www.supermercadosriosul.com.br",
              font=font_site, fill=SITE_COLOR, anchor="mm")

    return result.convert("RGB")


def draw_front(photo_path: str, nome: str, cargo: str,
               logo_riosul: str, logo_grupo_rc: str,
               photo_offset_x_frac: float = 0.0,
               photo_offset_y_frac: float = 0.0,
               photo_scale: float = 1.0) -> Image.Image:
    return _draw_front_reference(
        photo_path, nome, cargo, logo_riosul, logo_grupo_rc,
        photo_offset_x_frac, photo_offset_y_frac, photo_scale,
    )

    W, H = BADGE_W, BADGE_H
    Cr = max(10, int(W * 0.066))

    # layout proporcional
    photo_cx = W // 2
    photo_cy = int(H * 0.324)
    photo_r  = int(W * 0.291)
    border_w = int(W * 0.023)

    pad = 80
    canvas = Image.new("RGBA", (W + pad*2, H + pad*2), (*BLACK, 255))
    draw   = ImageDraw.Draw(canvas)

    # blobs — proporcionais ao tamanho do badge
    bx1 = int(pad - W * 0.328); by1 = int(pad - H * 0.231)
    bx2 = int(pad + W * 0.719); by2 = int(pad + H * 0.648)
    draw.ellipse([bx1, by1, bx2, by2], fill=(*BLUE, 255))

    yx1 = int(pad + W * 0.844); yy1 = int(pad - H * 0.220)
    yx2 = int(pad + W * 1.344); yy2 = int(pad + H * 0.143)
    draw.ellipse([yx1, yy1, yx2, yy2], fill=(*YELLOW, 255))

    badge = canvas.crop((pad, pad, pad + W, pad + H))
    badge.putalpha(_rounded_mask(W, H, Cr))
    result = Image.new("RGBA", (W, H), (*BLACK, 255))
    result.paste(badge, (0, 0), badge)
    draw = ImageDraw.Draw(result)

    # furo do cordão
    hw = int(W * 0.169); hh = int(H * 0.026)
    hx, hy = (W - hw) // 2, int(H * 0.011)
    draw.rounded_rectangle([hx, hy, hx+hw, hy+hh], radius=hh//2, fill=WHITE)

    # borda azul da foto
    br = photo_r + border_w
    draw.ellipse([photo_cx-br, photo_cy-br, photo_cx+br, photo_cy+br], fill=BLUE)

    # foto com offset/scale configurável
    try:
        photo = Image.open(photo_path).convert("RGBA")
        pw, ph = photo.size
        side  = min(pw, ph)
        photo = photo.crop(((pw-side)//2, (ph-side)//2, (pw+side)//2, (ph+side)//2))

        scaled_d = max(2, int(photo_r * 2 * photo_scale))
        photo    = photo.resize((scaled_d, scaled_d), Image.LANCZOS)

        # canvas circular e cola com offset
        cc = Image.new("RGBA", (photo_r*2, photo_r*2), (0, 0, 0, 0))
        px = photo_r - scaled_d//2 + int(photo_offset_x_frac * photo_r * 2)
        py = photo_r - scaled_d//2 + int(photo_offset_y_frac * photo_r * 2)
        cc.paste(photo, (px, py))

        cmask = Image.new("L", (photo_r*2, photo_r*2), 0)
        ImageDraw.Draw(cmask).ellipse([0, 0, photo_r*2-1, photo_r*2-1], fill=255)
        cc.putalpha(cmask)
        result.paste(cc, (photo_cx - photo_r, photo_cy - photo_r), cc)
    except Exception:
        draw.ellipse([photo_cx-photo_r, photo_cy-photo_r,
                      photo_cx+photo_r, photo_cy+photo_r], fill=(70, 70, 70))

    # nome
    font_nome = _load_font(max(10, int(W * 0.091)), bold=True)
    draw.text((W//2, int(H * 0.591)), nome.upper(),
              font=font_nome, fill=WHITE, anchor="mm")

    # pill do cargo
    font_cargo = _load_font(max(8, int(W * 0.047)), bold=True)
    bbox  = draw.textbbox((0, 0), cargo.upper(), font=font_cargo)
    pill_w = bbox[2] - bbox[0] + int(W * 0.118)
    pill_h = int(H * 0.055)
    pill_x = (W - pill_w) // 2
    pill_y = int(H * 0.635)
    draw.rounded_rectangle([pill_x, pill_y, pill_x+pill_w, pill_y+pill_h],
                            radius=pill_h//2, fill=YELLOW)
    draw.text((W//2, pill_y + pill_h//2), cargo.upper(),
              font=font_cargo, fill=DARK_TEXT, anchor="mm")

    # logos
    lcy = int(H * 0.855)
    _paste_logo(result, logo_grupo_rc, int(W*.17), int(W*.17), int(W*.18),  lcy)
    _paste_logo(result, logo_riosul,   int(W*.42), int(H*.12), int(W*.625), lcy)

    # site
    font_site = _load_font(max(8, int(W * 0.034)))
    draw.text((W//2, H - int(H*0.022)), "www.supermercadosriosul.com.br",
              font=font_site, fill=YELLOW, anchor="mm")

    return result.convert("RGB")


# ---------------------------------------------------------------------------
# Geração do verso do crachá
# ---------------------------------------------------------------------------

def draw_back(logo_riosul: str, logo_grupo_rc: str) -> Image.Image:
    W, H = BADGE_W, BADGE_H

    result = Image.new("RGBA", (W, H), (*BLACK, 255))
    result.putalpha(_rounded_mask(W, H, CORNER_R))
    canvas = Image.new("RGBA", (W, H), (*BLACK, 255))
    canvas.paste(result, (0, 0), result)
    draw = ImageDraw.Draw(canvas)

    # Furo do cordão
    hw, hh = 108, 24
    draw.rounded_rectangle(
        [(W - hw) // 2, 10, (W + hw) // 2, 10 + hh],
        radius=12, fill=WHITE,
    )

    # Logo Rio Sul centralizado e grande
    _paste_logo(canvas, logo_riosul,   480, 200, W // 2, H // 2 - 20)

    # Logo Grupo RC abaixo
    _paste_logo(canvas, logo_grupo_rc, 130, 130, W // 2, H - 160)

    # Site
    font_site = _load_font(24)
    draw.text((W // 2, H - 22), "www.supermercadosriosul.com.br",
              font=font_site, fill=YELLOW, anchor="mm")

    return canvas.convert("RGB")


# ---------------------------------------------------------------------------
# Montagem da folha A4 (landscape) com frente + verso
# ---------------------------------------------------------------------------

def create_sheet(front: Image.Image, back: Image.Image) -> Image.Image:
    """Coloca frente e verso lado a lado numa folha A4 landscape a 200 DPI."""
    DPI   = 200
    A4_W  = int(11.69 * DPI)   # 2338 px
    A4_H  = int(8.27  * DPI)   # 1654 px
    BG    = (230, 230, 230)

    sheet = Image.new("RGB", (A4_W, A4_H), BG)

    margin = 55
    max_h = A4_H - margin * 2
    max_w = (A4_W - margin * 3) // 2

    scale = min(max_w / BADGE_W, max_h / BADGE_H)
    bw = int(BADGE_W * scale)
    bh = int(BADGE_H * scale)

    fy = (A4_H - bh) // 2
    x_front = margin
    x_back  = margin * 2 + bw

    sheet.paste(front.resize((bw, bh), Image.LANCZOS), (x_front, fy))
    sheet.paste(back.resize((bw, bh),  Image.LANCZOS), (x_back,  fy))

    # Marcas de corte tracejadas
    draw = ImageDraw.Draw(sheet)
    CUT = (120, 120, 120)
    DASH = 8

    for bx in [x_front, x_back]:
        # laterais verticais
        for side_x in [bx - 12, bx + bw + 4]:
            for sy in range(fy, fy + bh, DASH * 2):
                draw.line([(side_x, sy), (side_x, min(sy + DASH, fy + bh))],
                          fill=CUT, width=1)
        # topo e base
        for side_y in [fy - 12, fy + bh + 4]:
            for sx in range(bx, bx + bw, DASH * 2):
                draw.line([(sx, side_y), (min(sx + DASH, bx + bw), side_y)],
                          fill=CUT, width=1)

    # Etiqueta "FRENTE / VERSO"
    font_lbl = _load_font(18)
    draw.text((x_front + bw // 2, fy - 22), "FRENTE",
              font=font_lbl, fill=(80, 80, 80), anchor="mm")
    draw.text((x_back  + bw // 2, fy - 22), "VERSO",
              font=font_lbl, fill=(80, 80, 80), anchor="mm")

    return sheet


# ---------------------------------------------------------------------------
# Processamento em lote
# ---------------------------------------------------------------------------

def parse_filename(name: str) -> tuple[str, str]:
    """NOME_CARGO.ext  →  ('NOME', 'CARGO')"""
    stem = Path(name).stem
    parts = stem.split("_", 1)
    nome  = parts[0].strip()
    cargo = parts[1].replace("_", " ").strip() if len(parts) > 1 else ""
    return nome, cargo


def process_batch(
    input_dir:     str,
    output_dir:    str,
    logo_riosul:   str,
    logo_grupo_rc: str,
    progress_cb=None,
    done_cb=None,
) -> None:
    in_path  = Path(input_dir)
    out_path = Path(output_dir)
    out_path.mkdir(parents=True, exist_ok=True)

    photos = [f for f in in_path.iterdir()
              if f.is_file() and f.suffix.lower() in EXTENSIONS]
    total = len(photos)

    if total == 0:
        if done_cb:
            done_cb(0, "Nenhuma foto encontrada na pasta de entrada.")
        return

    back = draw_back(logo_riosul, logo_grupo_rc)

    for i, photo in enumerate(photos):
        nome, cargo = parse_filename(photo.name)
        if not nome:
            continue

        front = draw_front(str(photo), nome, cargo, logo_riosul, logo_grupo_rc)
        sheet = create_sheet(front, back)

        safe_cargo = cargo.replace(" ", "_")
        out_file   = out_path / f"{nome}_{safe_cargo}.png"
        sheet.save(str(out_file), dpi=(200, 200))

        if progress_cb:
            progress_cb(i + 1, total, nome)

    if done_cb:
        done_cb(total, None)


# ---------------------------------------------------------------------------
# Interface gráfica
# ---------------------------------------------------------------------------

class App(tk.Tk):
    def __init__(self):
        super().__init__()
        _ensure_runtime_dirs()
        self.title("Gerador de Crachás — Rio Sul Supermercados")
        self.configure(bg="#1a1a2e")
        self.resizable(False, False)
        self._build()

    # ── Layout ──────────────────────────────────────────────────────────────

    def _build(self):
        PAD = 16
        BG  = "#1a1a2e"
        FG  = "#ffffff"
        ENTRY_BG  = "#16213e"
        BTN_BG    = "#e3aa00"
        BTN_FG    = "#1a1a2e"
        LABEL_FG  = "#aaaacc"

        # Cabeçalho
        tk.Label(self, text="GERADOR DE CRACHÁS",
                 bg=BG, fg=BTN_BG,
                 font=("Arial", 18, "bold")).grid(
            row=0, column=0, columnspan=3, pady=(20, 4))
        tk.Label(self, text="Rio Sul Supermercados",
                 bg=BG, fg=LABEL_FG,
                 font=("Arial", 10)).grid(
            row=1, column=0, columnspan=3, pady=(0, 18))

        # Variáveis
        self.var_fotos     = tk.StringVar(value=str((_app_base() / "fotos").resolve()))
        self.var_saida     = tk.StringVar(value=str((_app_base() / "crachas").resolve()))
        self.var_riosul    = tk.StringVar(value=str(_asset_path("logo_riosul.png") or ""))
        self.var_grupo_rc  = tk.StringVar(value=str(_asset_path("logo_grupo_rc.png") or ""))
        self.var_status    = tk.StringVar(value="Pronto.")
        self.var_progress  = tk.DoubleVar(value=0)

        fields = [
            ("Pasta de Fotos (entrada):",  self.var_fotos,    "folder"),
            ("Pasta de Saída (crachás):",  self.var_saida,    "folder"),
            ("Logo Rio Sul:",              self.var_riosul,   "file"),
            ("Logo Grupo RC:",             self.var_grupo_rc, "file"),
        ]

        for r, (label, var, kind) in enumerate(fields, start=2):
            tk.Label(self, text=label, bg=BG, fg=LABEL_FG,
                     font=("Arial", 10), anchor="w").grid(
                row=r, column=0, sticky="w", padx=(PAD, 4), pady=4)

            entry = tk.Entry(self, textvariable=var, width=42,
                             bg=ENTRY_BG, fg=FG, insertbackground=FG,
                             relief="flat", font=("Arial", 10))
            entry.grid(row=r, column=1, padx=4, pady=4)

            cmd = (self._browse_folder if kind == "folder"
                   else self._browse_file)
            tk.Button(self, text="…", bg="#0f3460", fg=FG,
                      relief="flat", font=("Arial", 10),
                      command=lambda v=var, c=cmd: c(v)).grid(
                row=r, column=2, padx=(0, PAD), pady=4)

        # Separador
        tk.Frame(self, bg="#333366", height=1).grid(
            row=6, column=0, columnspan=3, sticky="ew",
            padx=PAD, pady=(12, 8))

        # Barra de progresso
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("Rio.Horizontal.TProgressbar",
                        troughcolor="#16213e",
                        background="#e3aa00",
                        bordercolor="#1a1a2e",
                        lightcolor="#e3aa00",
                        darkcolor="#e3aa00")

        self.progress = ttk.Progressbar(
            self, variable=self.var_progress,
            maximum=100, length=440,
            style="Rio.Horizontal.TProgressbar")
        self.progress.grid(row=7, column=0, columnspan=3,
                           padx=PAD, pady=(0, 4))

        tk.Label(self, textvariable=self.var_status,
                 bg=BG, fg=LABEL_FG, font=("Arial", 9)).grid(
            row=8, column=0, columnspan=3, pady=(0, 12))

        # Botões de ação
        btn_frame = tk.Frame(self, bg=BG)
        btn_frame.grid(row=9, column=0, columnspan=3, pady=(0, 20))

        self.btn = tk.Button(
            btn_frame, text="  GERAR CRACHÁS  ",
            bg=BTN_BG, fg=BTN_FG,
            font=("Arial", 13, "bold"),
            relief="flat", cursor="hand2",
            padx=12, pady=8,
            command=self._start,
        )
        self.btn.pack(side="left", padx=(0, 10))

        tk.Button(
            btn_frame, text="🔍  Preview",
            bg="#0f3460", fg=FG,
            font=("Arial", 11, "bold"),
            relief="flat", cursor="hand2",
            padx=10, pady=8,
            command=self._open_preview,
        ).pack(side="left")

    # ── Callbacks ────────────────────────────────────────────────────────────

    def _browse_folder(self, var: tk.StringVar):
        path = filedialog.askdirectory()
        if path:
            var.set(path)

    def _browse_file(self, var: tk.StringVar):
        path = filedialog.askopenfilename(
            filetypes=[("Imagens", "*.png *.jpg *.jpeg *.webp *.bmp")])
        if path:
            var.set(path)

    def _open_preview(self):
        try:
            import preview_server
            preview_server.start(
                open_browser=True,
                photos_dir=self.var_fotos.get().strip(),
                output_dir=self.var_saida.get().strip(),
                logo_riosul=self.var_riosul.get().strip(),
                logo_grupo_rc=self.var_grupo_rc.get().strip(),
            )
        except Exception as e:
            messagebox.showerror("Erro", f"Não foi possível abrir o preview:\n{e}")

    def _start(self):
        load_config()   # aplica cores/tamanho do config.json antes de gerar
        fotos  = self.var_fotos.get().strip()
        saida  = self.var_saida.get().strip()
        riosul = self.var_riosul.get().strip()
        grprc  = self.var_grupo_rc.get().strip()

        if not fotos or not Path(fotos).is_dir():
            messagebox.showerror("Erro", "Selecione a pasta de fotos dos funcionários.")
            return
        if not saida:
            messagebox.showerror("Erro", "Selecione a pasta de saída.")
            return

        self.btn.config(state="disabled")
        self.var_progress.set(0)
        self.var_status.set("Iniciando…")

        threading.Thread(
            target=process_batch,
            args=(fotos, saida, riosul, grprc,
                  self._on_progress, self._on_done),
            daemon=True,
        ).start()

    def _on_progress(self, current: int, total: int, nome: str):
        pct = current / total * 100
        self.var_progress.set(pct)
        self.var_status.set(f"Gerando crachá de {nome}… ({current}/{total})")
        self.update_idletasks()

    def _on_done(self, count: int, error: str | None):
        self.btn.config(state="normal")
        self.var_progress.set(100 if not error else 0)
        if error:
            self.var_status.set("Erro.")
            messagebox.showerror("Erro", error)
        else:
            self.var_status.set(f"{count} crachá(s) gerado(s) com sucesso!")
            messagebox.showinfo(
                "Concluído",
                f"{count} crachá(s) gerado(s) com sucesso!\n\n"
                f"Arquivos salvos em:\n{self.var_saida.get()}"
            )


# ---------------------------------------------------------------------------

if __name__ == "__main__":
    app = App()
    app.mainloop()
