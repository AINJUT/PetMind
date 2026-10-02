from io import BytesIO

from PIL import Image


def make_image(format="JPEG"):
    output = BytesIO()
    Image.new("RGB", (64, 64), "#c69462").save(output, format=format)
    return output.getvalue()


TEST_JPEG = make_image()
