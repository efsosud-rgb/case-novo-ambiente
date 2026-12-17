"""Leitor de OCR: RapidOCR (preferência) / tesseract (alternativa).

Devolve tokens com posição — ``{'text', 'x', 'y', 'conf'}`` — porque o
parser de OCR precisa saber *onde* cada palavra está para atribuir cada
preço à coluna certa. Sem coordenadas, a página 5 seria só uma sopa de
palavras.

Ordem de tentativa:
  1. RapidOCR em processo (rapidocr-onnxruntime instalado);
  2. tesseract com saída TSV (se o binário existir);
  3. None + motivo (a página é sinalizada, não some da lista).
"""
import subprocess
from pathlib import Path


def ocr_imagem(caminho_imagem):
    """Extrai os tokens (texto + posição) de uma imagem.

    Retorna (tokens, metodo) ou (None, motivo).
    """
    caminho = Path(caminho_imagem)
    if not caminho.exists():
        return None, f'imagem não encontrada: {caminho}'
    # 1) RapidOCR em processo
    try:
        from rapidocr_onnxruntime import RapidOCR
        eng = RapidOCR()
        result, _ = eng(str(caminho))
        tokens = []
        for box, text, conf in (result or []):
            xs = [p[0] for p in box]
            ys = [p[1] for p in box]
            tokens.append({
                'text': text,
                'x': round(sum(xs) / len(xs), 1),
                'y': round(sum(ys) / len(ys), 1),
                'x0': round(min(xs), 1), 'x1': round(max(xs), 1),
                'y0': round(min(ys), 1), 'y1': round(max(ys), 1),
                'conf': round(float(conf), 2),
            })
        if tokens:
            return tokens, 'OCR (RapidOCR/PaddleOCR)'
    except Exception as exc:  # RapidOCR ausente ou falhou: tenta o próximo
        motivo_rapid = f'RapidOCR indisponível ({exc})'
    else:
        motivo_rapid = 'RapidOCR não retornou tokens'
    # 2) tesseract TSV (coordenadas por palavra)
    try:
        r = subprocess.run(
            ['tesseract', str(caminho), 'stdout', '--psm', '6', '-l', 'por', 'tsv'],
            capture_output=True, text=True, timeout=120)
        if r.returncode == 0 and r.stdout.strip():
            tokens = []
            for ln in r.stdout.splitlines()[1:]:
                partes = ln.split('\t')
                if len(partes) == 12 and partes[11].strip():
                    try:
                        x0 = float(partes[6]); y0 = float(partes[7])
                        w = float(partes[8]); h = float(partes[9])
                        tokens.append({'text': partes[11].strip(),
                                       'x': x0 + w / 2, 'y': y0 + h / 2,
                                       'x0': x0, 'x1': x0 + w,
                                       'y0': y0, 'y1': y0 + h,
                                       'conf': float(partes[10]) / 100.0})
                    except ValueError:
                        continue
            if tokens:
                return tokens, 'OCR (tesseract, por)'
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    return None, ('nenhum mecanismo de OCR disponível: ' + motivo_rapid +
                  ' e tesseract ausente (instale rapidocr-onnxruntime ou tesseract)')


def ocr_pagina_pdf(doc, indice_pagina, dpi=200, tmp_dir='/tmp'):
    """Renderiza a página do PDF e roda o OCR nela. Devolve (tokens, metodo)."""
    from .leitor_pdf import renderizar_pagina_png
    caminho = Path(tmp_dir) / f'case-pagina-{indice_pagina + 1}-ocr.png'
    renderizar_pagina_png(doc, indice_pagina, caminho, dpi=dpi)
    return ocr_imagem(caminho)
