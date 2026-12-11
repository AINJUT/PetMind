from io import BytesIO

from PIL import Image, ImageDraw


def make_image(format="JPEG"):
    output = BytesIO()
    image = Image.new("RGB", (64, 64), "#ebe0d4")
    draw = ImageDraw.Draw(image)
    # Deterministic 64x64 front-facing cat-face texture for contract and quality-gate tests.
    draw.polygon([(10, 22), (17, 5), (27, 18)], fill="#966946", outline="#462d1e")
    draw.polygon([(54, 22), (47, 5), (37, 18)], fill="#966946", outline="#462d1e")
    draw.ellipse((12, 14, 52, 54), fill="#c69462", outline="#5a3c28")
    draw.ellipse((19, 24, 28, 31), fill="#28231e", outline="#f5f0dc")
    draw.ellipse((36, 24, 45, 31), fill="#28231e", outline="#f5f0dc")
    draw.polygon([(29, 37), (35, 37), (32, 41)], fill="#be6464")
    draw.line([(26, 44), (32, 41), (38, 44)], fill="#3c2823", width=1)
    draw.line([(14, 39), (26, 38)], fill="#3c2823", width=1)
    draw.line([(38, 38), (50, 39)], fill="#3c2823", width=1)
    image.save(output, format=format)
    return output.getvalue()


TEST_JPEG = make_image()
