"""Local OCR engines: RapidOCR (PP-OCRv5 ONNX), docTR and Tesseract.

Each engine answers the same question: what text is in this picture, as a list
of :class:`~visiofirm.inference.ocr.reading.TextBox` in its pixels. Nothing
leaves the machine; RapidOCR's ONNX models and docTR's weights download on
first use into VisioFirm's cache.
"""
