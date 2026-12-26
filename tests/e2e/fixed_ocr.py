"""The OCR engine of the browser suites: it needs no model and always reads the same."""

from PIL import Image

from visiofirm.inference.ocr.reading import TextBox


class FixedOcr:
    """Two lines in a picture, one in a region, whatever is in them."""

    name = "rapidocr"

    def close(self) -> None: ...

    def read(self, image: Image.Image, *, languages, granularity):
        width, height = image.size

        def box(x, y, w, h):
            return (x, y, x + w, y, x + w, y + h, x, y + h)

        if width < 600 or height < 400:
            return [
                TextBox(
                    "Read 60606",
                    0.94,
                    (2.0, 2.0, width - 4.0, max(6.0, min(height - 4.0, height * 0.6))),
                    box(2.0, 2.0, width - 4.0, max(6.0, min(height - 4.0, height * 0.6))),
                )
            ]
        return [
            TextBox("60606", 0.96, (8.0, 6.0, width - 16.0, 16.0), box(8.0, 6.0, width - 16.0, 16.0)),
            TextBox("Main St", 0.62, (8.0, 28.0, width - 16.0, 14.0), box(8.0, 28.0, width - 16.0, 14.0)),
        ]
