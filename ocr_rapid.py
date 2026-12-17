#!/usr/bin/env python3
"""OCR de uma imagem com RapidOCR (PaddleOCR) — saída JSON.

Uso: <venv>/bin/python ocr_rapid.py imagem.png
Imprime uma lista JSON: [{"text": ..., "x": ..., "y": ..., "conf": ...}]
onde x/y são o centro da caixa (em pixels da imagem).
"""
import json
import sys

from rapidocr_onnxruntime import RapidOCR


def main():
    if len(sys.argv) < 2:
        print('uso: ocr_rapid.py imagem.png', file=sys.stderr)
        return 1
    eng = RapidOCR()
    result, _ = eng(sys.argv[1])
    tokens = []
    for box, text, conf in (result or []):
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        tokens.append({
            'text': text,
            'x': round(sum(xs) / len(xs), 1),
            'y': round(sum(ys) / len(ys), 1),
            'conf': round(float(conf), 2),
        })
    print(json.dumps(tokens, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
