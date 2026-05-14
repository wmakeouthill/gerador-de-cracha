"""Servidor local do preview de crachás (http://localhost:7890)."""

import json
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import unquote

def _app_base() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _resource_base() -> Path:
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS)
    return Path(__file__).resolve().parent


def _resource_path(*parts: str) -> Path | None:
    for base in (BASE, _resource_base()):
        path = base.joinpath(*parts)
        if path.exists():
            return path
    return None


def _ensure_runtime_dirs() -> None:
    for path in (BASE / 'assets', PHOTOS_DIR, OUTPUT_DIR):
        path.mkdir(exist_ok=True)


BASE = _app_base()
PHOTOS_DIR = BASE / 'fotos'
OUTPUT_DIR = BASE / 'crachas'
LOGO_RIOSUL_PATH = ''
LOGO_GRUPO_RC_PATH = ''
PORT = 7890
EXTS = {'.jpg', '.jpeg', '.png', '.webp', '.bmp'}
MIME = {'.html': 'text/html', '.json': 'application/json',
        '.png': 'image/png', '.jpg': 'image/jpeg',
        '.jpeg': 'image/jpeg', '.webp': 'image/webp'}

DEFAULTS = {
    "widthMm": 90, "bg": "#000000", "blobPrimary": "#1800AD",
    "blobAccent": "#FADF3C", "photoBorder": "#1800AD",
    "nameColor": "#FFFFFF", "pillColor": "#FADF3C",
    "cargoColor": "#141414", "siteColor": "#FFE315",
}


def _list_photos() -> list[dict]:
    folder = PHOTOS_DIR
    if not folder.exists():
        return []
    files = sorted([f for f in folder.iterdir() if f.suffix.lower() in EXTS],
                   key=lambda f: f.name)
    result = []
    for f in files:
        stem  = f.stem
        parts = stem.split('_', 1)
        result.append({
            'filename': f.name,
            'nome':  parts[0].strip(),
            'cargo': parts[1].replace('_', ' ').strip() if len(parts) > 1 else '',
        })
    return result


class Handler(BaseHTTPRequestHandler):

    def do_GET(self):
        p = self.path.split('?')[0]

        if p in ('/', '/preview.html'):
            self._file(_resource_path('preview.html') or BASE / 'preview.html', 'text/html')

        elif p == '/config.json':
            cfg = BASE / 'config.json'
            self._bytes('application/json',
                        cfg.read_bytes() if cfg.exists()
                        else json.dumps(DEFAULTS).encode())

        elif p == '/positions.json':
            pos = BASE / 'positions.json'
            self._bytes('application/json',
                        pos.read_bytes() if pos.exists() else b'{}')

        elif p == '/photos':
            self._json(_list_photos())

        elif p.startswith('/photo/'):
            name = unquote(p[len('/photo/'):])
            self._file(PHOTOS_DIR / name, 'image/jpeg')

        elif p == '/sample-photo':
            photos = _list_photos()
            if photos:
                self._file(PHOTOS_DIR / photos[0]['filename'], 'image/jpeg')
            else:
                self.send_error(404)

        elif p == '/logo-riosul':
            self._logo('logo_riosul')

        elif p == '/logo-grupo-rc':
            self._logo('logo_grupo_rc')

        elif p == '/template-front':
            template = _find_template_front()
            if template:
                self._file(template, 'image/png')
            else:
                self.send_error(404)

        else:
            self.send_error(404)

    def do_POST(self):
        n = int(self.headers.get('Content-Length', 0))
        body = self.rfile.read(n)
        p = self.path.split('?')[0]

        if p == '/config.json':
            try:
                data = json.loads(body)
                (BASE / 'config.json').write_text(
                    json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')
                self._bytes('application/json', b'"ok"')
            except Exception as e:
                self.send_error(500, str(e))

        elif p == '/positions.json':
            try:
                data = json.loads(body)
                (BASE / 'positions.json').write_text(
                    json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')
                self._bytes('application/json', b'"ok"')
            except Exception as e:
                self.send_error(500, str(e))

        elif p == '/save-badge':
            try:
                data = json.loads(body)
                result = _generate_badge(data, save=True)
                self._json(result)
            except Exception as e:
                self.send_error(500, str(e))

        elif p == '/render-preview':
            try:
                data = json.loads(body)
                png_bytes = _generate_badge(data, save=False)
                self._bytes('image/png', png_bytes)
            except Exception as e:
                self.send_error(500, str(e))

        elif p.startswith('/upload-logo/'):
            name = p[len('/upload-logo/'):]   # 'riosul' or 'grupo-rc'
            stem = 'logo_riosul' if name == 'riosul' else 'logo_grupo_rc'
            ct   = self.headers.get('Content-Type', 'image/png')
            ext  = '.png' if 'png' in ct else '.jpg'
            dest = BASE / 'assets' / (stem + ext)
            try:
                dest.parent.mkdir(exist_ok=True)
                dest.write_bytes(body)
                self._bytes('application/json', b'"ok"')
            except Exception as e:
                self.send_error(500, str(e))

        else:
            self.send_error(404)

    # ── helpers ──────────────────────────────────────────────────────────────

    def _logo(self, stem: str):
        logo = _find_logo(stem)
        if logo:
            self._file(Path(logo), MIME.get(Path(logo).suffix.lower(), 'image/png'))
            return
        self.send_error(404)

    def _file(self, path: Path, ct: str):
        try:
            self._bytes(ct, path.read_bytes())
        except FileNotFoundError:
            self.send_error(404)

    def _json(self, obj):
        self._bytes('application/json', json.dumps(obj, ensure_ascii=False).encode())

    def _bytes(self, ct: str, data: bytes):
        self.send_response(200)
        self.send_header('Content-Type', ct)
        self.send_header('Content-Length', str(len(data)))
        self.send_header('Cache-Control', 'no-cache')
        self.send_header('Access-Control-Allow-Origin', '*')
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *_):
        pass


def _find_logo(stem: str) -> str:
    override = LOGO_RIOSUL_PATH if stem == 'logo_riosul' else LOGO_GRUPO_RC_PATH
    if override and Path(override).exists():
        return override
    for variant in [stem, stem + '_3d', stem + '_flat']:
        for ext in EXTS:
            for base in (BASE, _resource_base()):
                f = base / 'assets' / (variant + ext)
                if f.exists():
                    return str(f)
    return ''


def _find_template_front() -> Path | None:
    fixed = _resource_path('assets', 'template_front.png')
    if fixed:
        return fixed
    for base in (BASE, _resource_base()):
        for f in sorted(base.glob('www.supermercadosriosul.com.br*.png')):
            try:
                from PIL import Image
                with Image.open(f) as img:
                    probe = img.convert('RGB')
                    if probe.size[0] >= 500 and probe.getpixel((0, 0)) != (255, 255, 255):
                        return f
            except Exception:
                pass
    return None


def _generate_badge(data: dict, save: bool = True):
    """Chama gerar_crachas para produzir um crachá.
    save=True  → salva em crachas/ e retorna dict com metadados.
    save=False → retorna bytes PNG da frente do crachá (para preview).
    """
    import io
    import gerar_crachas as gc

    cfg = data.get('config', {})
    if cfg:
        gc.load_config_from_dict(cfg)
    else:
        gc.load_config()

    filename  = data['filename']
    nome      = data.get('nome', '')
    cargo     = data.get('cargo', '')
    ox        = float(data.get('offsetXFrac', 0))
    oy        = float(data.get('offsetYFrac', 0))
    scale     = float(data.get('scale', 1.0))

    logo_rs = data.get('logoRiosul') or _find_logo('logo_riosul')
    logo_rc = data.get('logoGrupoRc') or _find_logo('logo_grupo_rc')

    photo_path = PHOTOS_DIR / filename
    front = gc.draw_front(str(photo_path), nome, cargo, logo_rs, logo_rc, ox, oy, scale)

    if not save:
        buf = io.BytesIO()
        front.save(buf, format='PNG')
        return buf.getvalue()

    back  = gc.draw_back(logo_rs, logo_rc)
    sheet = gc.create_sheet(front, back)

    OUTPUT_DIR.mkdir(exist_ok=True)
    out_name = f"{nome}_{cargo.replace(' ', '_')}.png"
    out_path = OUTPUT_DIR / out_name
    sheet.save(str(out_path), dpi=(200, 200))
    return {'saved': out_name, 'path': str(out_path)}


# ── Inicialização ────────────────────────────────────────────────────────────

_server: HTTPServer | None = None


def start(open_browser: bool = True, photos_dir: str = '', output_dir: str = '',
          logo_riosul: str = '', logo_grupo_rc: str = '') -> None:
    global _server, PHOTOS_DIR, OUTPUT_DIR, LOGO_RIOSUL_PATH, LOGO_GRUPO_RC_PATH
    PHOTOS_DIR = Path(photos_dir) if photos_dir else BASE / 'fotos'
    OUTPUT_DIR = Path(output_dir) if output_dir else BASE / 'crachas'
    LOGO_RIOSUL_PATH = logo_riosul
    LOGO_GRUPO_RC_PATH = logo_grupo_rc
    _ensure_runtime_dirs()
    if _server:
        if open_browser:
            webbrowser.open(f'http://127.0.0.1:{PORT}')
        return
    _server = HTTPServer(('127.0.0.1', PORT), Handler)
    threading.Thread(target=_server.serve_forever, daemon=True).start()
    print(f'Preview: http://127.0.0.1:{PORT}')
    if open_browser:
        webbrowser.open(f'http://127.0.0.1:{PORT}')


if __name__ == '__main__':
    start()
    try:
        input('Pressione Enter para encerrar…\n')
    except (KeyboardInterrupt, EOFError):
        pass
