"""Serve the photo research preview locally; run with the PetMind vision environment."""
import argparse
import base64
import io
import json
import re
import subprocess
from tempfile import TemporaryDirectory
from threading import Lock
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from PIL import Image, ImageOps, UnidentifiedImageError

from predict_image import DEFAULT_MODEL, PhotoPredictor


MAX_BYTES = 15 * 1024 * 1024
MAX_PIXELS = 24_000_000
ROOT = Path(__file__).resolve().parent / "web"
PAGES = {
    "/": (ROOT / "index.html", "text/html; charset=utf-8"),
    "/app.js": (ROOT / "app.js", "text/javascript; charset=utf-8"),
    "/style.css": (ROOT / "style.css", "text/css; charset=utf-8"),
    "/research": (Path(__file__).with_name("preview.html"), "text/html; charset=utf-8"),
}


def decode_mobile_photo(payload):
    brands = {b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1"}
    if payload[4:8] != b"ftyp" or not brands.intersection(
        payload[i:i + 4] for i in range(8, min(len(payload), int.from_bytes(payload[:4], "big"), 128), 4)
    ):
        return payload
    with TemporaryDirectory(prefix="petmind-photo-") as temp:
        source = Path(temp) / "photo.heic"
        target = Path(temp) / "photo.jpg"
        source.write_bytes(payload)
        try:
            dimensions = subprocess.run(
                ["/usr/bin/sips", "-g", "pixelWidth", "-g", "pixelHeight", str(source)],
                capture_output=True, text=True, check=True, timeout=5,
            ).stdout
            width = re.search(r"pixelWidth: (\d+)", dimensions)
            height = re.search(r"pixelHeight: (\d+)", dimensions)
            if not width or not height or not 0 < int(width[1]) * int(height[1]) <= MAX_PIXELS:
                raise ValueError("Unsupported HEIC dimensions")
            subprocess.run(
                ["/usr/bin/sips", "-s", "format", "jpeg", str(source), "--out", str(target)],
                capture_output=True, check=True, timeout=10,
            )
            return target.read_bytes()
        except (OSError, subprocess.SubprocessError) as error:
            raise ValueError("Cannot decode HEIC image") from error


class PreviewHandler(BaseHTTPRequestHandler):
    timeout = 20

    def reply(self, status, payload, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(payload)
        except (BrokenPipeError, ConnectionResetError):
            return

    def do_GET(self):
        page = PAGES.get(self.path)
        if page is None:
            self.send_error(404)
            return
        path, content_type = page
        self.reply(200, path.read_bytes(), content_type)

    def do_POST(self):
        if self.path not in {"/predict", "/research/predict"}:
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if not 0 < length <= MAX_BYTES:
            self.reply(413, "请选择 15 MB 以内的图片。".encode(), "text/plain; charset=utf-8")
            return
        try:
            original = self.rfile.read(length)
            decoded = decode_mobile_photo(original)
            with Image.open(io.BytesIO(decoded)) as image:
                if image.format not in {"JPEG", "PNG", "WEBP"} or image.width * image.height > MAX_PIXELS:
                    raise ValueError("图片格式或尺寸不支持。")
                with self.server.inference_lock:
                    result = self.server.predictor.predict(image, quality_gate=self.path == "/predict")
                if decoded is not original and result["status"] == "multiple_faces":
                    preview = ImageOps.exif_transpose(image).convert("RGB")
                    preview.thumbnail((800, 800))
                    jpeg = io.BytesIO()
                    preview.save(jpeg, format="JPEG", quality=82)
                    result["preview_jpeg"] = base64.b64encode(jpeg.getvalue()).decode("ascii")
        except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError):
            self.reply(400, "请选择有效的 JPEG、PNG 或 WebP 图片，最多 2400 万像素。".encode(), "text/plain; charset=utf-8")
            return
        self.reply(200, json.dumps(result, allow_nan=False).encode(), "application/json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=DEFAULT_MODEL)
    parser.add_argument("--port", type=int, default=8771)
    parser.add_argument("--detector-checkpoint", type=Path)
    parser.add_argument("--landmark-checkpoint", type=Path)
    args = parser.parse_args()
    with ThreadingHTTPServer(("127.0.0.1", args.port), PreviewHandler) as server:
        server.inference_lock = Lock()
        server.predictor = PhotoPredictor(args.model, args.detector_checkpoint, args.landmark_checkpoint)
        print(f"http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()
