"""Pure-SVG QR code generator for 100% free in-room guest intercom calls."""

from __future__ import annotations

import io

import qrcode
import qrcode.image.svg


def generate_qr_svg(url: str) -> str:
    """Return a clean standalone SVG QR code string."""
    factory = qrcode.image.svg.SvgPathImage
    img = qrcode.make(url, image_factory=factory, box_size=10, border=2)
    buf = io.BytesIO()
    img.save(buf)
    svg = buf.getvalue().decode("utf-8")
    return svg
