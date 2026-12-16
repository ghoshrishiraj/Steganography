"""Read text from recovered secret images with PaddleOCR (PP-OCRv5).

Usage:
  python testing\\ocr_check.py                # checks the default image set
  python testing\\ocr_check.py <image> ...    # checks specific images

First run downloads the PP-OCRv5 models (one-time, a few hundred MB total).
"""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

DEFAULTS = [
    os.path.join(HERE, 'LSB4', 'secret.png'),            # lab original (baseline)
    os.path.join(HERE, 'LSB4', 'decrypt_secret.png'),    # lab, 4-bit recovery
    os.path.join(ROOT, 'LSB', 'output', 'extracted.png'),  # lab, 2-bit recovery
    os.path.join(HERE, 'LSB2_image', 'new_secret.png'),      # document original
    os.path.join(HERE, 'LSB2_image', 'decrypt_secret.png'),  # document, 2-bit recovery
]


def main():
    from paddleocr import PaddleOCR
    paths = sys.argv[1:] or [p for p in DEFAULTS if os.path.exists(p)]
    ocr = PaddleOCR(
        lang='en',
        enable_mkldnn=False,  # oneDNN path crashes on PP-OCRv6 models on Windows
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
    )
    for path in paths:
        rel = os.path.relpath(path, ROOT)
        try:
            results = ocr.predict(path)          # PaddleOCR 3.x API
        except AttributeError:
            results = ocr.ocr(path)              # 2.x fallback
        texts, scores = [], []
        for res in results:
            texts.extend(res['rec_texts'])
            scores.extend(res['rec_scores'])
        if not texts:
            print(f'{rel}  =>  <nothing recognized>')
        else:
            print(f'{rel}  =>  "{" ".join(texts)}"  (lowest confidence {min(scores):.2f})')


if __name__ == '__main__':
    main()
