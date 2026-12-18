"""Testes da validação de preço contra o histórico.

Um preço que diverge do último preço publicado do mesmo produto além
do limiar (±30%) vai para a conferência como 'Preço fora do padrão
(histórico)' — é o que pega o dígito trocado que a correção pós-OCR
não toca. Um reajuste legítimo dentro do limiar não é sinalizado.
"""
import tempfile
import unittest
from pathlib import Path

from case_novo_ambiente.base_precos import conectar, publicar_versao
from case_novo_ambiente.modelos import LinhaPreco
from case_novo_ambiente.pipeline import processar_arquivo
from case_novo_ambiente.regras import valida_contra_historico


def _linha(codigo, variacao, preco, flags=None):
    return LinhaPreco(codigo=codigo, produto='Produto', variacao=variacao,
                      preco=preco, preco_original=f'R$ {preco:,.2f}',
                      vigencia_de='04/01/2027', flags=list(flags or []))


class TestHistorico(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name) / 'precos.db'
        self.conn = conectar(self.base)
        # v1 publicada: o "último preço" de referência
        publicar_versao(self.conn, [
            _linha('JAT-02', 'Grade 2 — Bouclé e chenille', 13890.0),
            _linha('MES-01', 'Travertino', 2350.0),
            _linha('MES-02', 'Freijó', 1000.0),
        ], tabela_n='27', fornecedor='Oficina Modelo Móveis')

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_digito_trocado_sinalizado(self):
        # R$ 13.890,00 lido como R$ 1.389,00: queda de 90%
        linhas = [_linha('JAT-02', 'Grade 2 — Bouclé e chenille', 1389.0)]
        excecoes = []
        valida_contra_historico(linhas, excecoes, self.conn)
        self.assertEqual(len(excecoes), 1)
        self.assertEqual(excecoes[0].tipo, 'Preço fora do padrão (histórico)')
        self.assertIn('13.890,00', excecoes[0].detalhe)
        self.assertIn('-90%', excecoes[0].detalhe)
        self.assertIn('PREÇO FORA DO PADRÃO', linhas[0].flags)
        self.assertEqual(linhas[0].status, 'ATENÇÃO')

    def test_reajuste_legitimo_nao_sinalizado(self):
        # +10%: dentro do limiar de ±30%
        linhas = [_linha('MES-01', 'Travertino', 2585.0)]
        excecoes = []
        valida_contra_historico(linhas, excecoes, self.conn)
        self.assertEqual(excecoes, [])
        self.assertEqual(linhas[0].flags, [])

    def test_aumento_grande_sinalizado(self):
        # +100%: acima do limiar, mesmo para cima
        linhas = [_linha('MES-02', 'Freijó', 2000.0)]
        excecoes = []
        valida_contra_historico(linhas, excecoes, self.conn)
        self.assertEqual(len(excecoes), 1)
        self.assertIn('+100%', excecoes[0].detalhe)

    def test_sem_historico_nao_sinaliza(self):
        linhas = [_linha('NOV-99', 'Grade 1', 1.0)]
        excecoes = []
        valida_contra_historico(linhas, excecoes, self.conn)
        self.assertEqual(excecoes, [])

    def test_sem_preco_nao_sinaliza(self):
        linhas = [LinhaPreco(codigo='MES-01', produto='Produto',
                              variacao='Travertino', preco=None,
                              preco_original='—')]
        excecoes = []
        valida_contra_historico(linhas, excecoes, self.conn)
        self.assertEqual(excecoes, [])

    def test_suspeito_nao_duplica(self):
        # a monotonicidade já pegou: não repete a mesma suspeita
        linhas = [_linha('JAT-02', 'Grade 2 — Bouclé e chenille', 1389.0,
                         flags=['PREÇO SUSPEITO'])]
        excecoes = []
        valida_contra_historico(linhas, excecoes, self.conn)
        self.assertEqual(excecoes, [])

    def test_limiar_configuravel(self):
        # +10% sinaliza quando o limiar é 5%
        linhas = [_linha('MES-01', 'Travertino', 2585.0)]
        excecoes = []
        valida_contra_historico(linhas, excecoes, self.conn, limiar=0.05)
        self.assertEqual(len(excecoes), 1)

    def test_variacao_por_prefixo(self):
        # a variação guardada inclui o tecido; a busca por prefixo acha
        linhas = [_linha('JAT-02', 'Grade 2', 1389.0)]
        excecoes = []
        valida_contra_historico(linhas, excecoes, self.conn)
        self.assertEqual(len(excecoes), 1)

    def test_processar_com_base_sinaliza(self):
        # fluxo completo: uma tabela nova com o preço da mesa trocado
        csv = (Path(self.tmp.name) / 'tabela.csv')
        csv.write_text(
            'Código;Produto;Configuração;Medidas (cm);Variação;Preço (R$);'
            'Preço no original;Vigência de;Vigência até\n'
            'MES-01;Mesa;redonda;Ø 45 x 55 cm;Travertino;235,00;235,00;'
            '04/01/2027;\n'
            'MES-02;Mesa;redonda;Ø 45 x 55 cm;Freijó;1.000,00;1.000,00;'
            '04/01/2027;\n', encoding='utf-8')
        tabela = processar_arquivo(csv, base=str(self.base))
        tipos = [e.tipo for e in tabela.excecoes]
        self.assertIn('Preço fora do padrão (histórico)', tipos)
        fora = [ln for ln in tabela.linhas
                if 'PREÇO FORA DO PADRÃO' in ln.flags]
        self.assertEqual([ln.codigo for ln in fora], ['MES-01'])
        # sem base, a mesma tabela não sinaliza nada
        tabela2 = processar_arquivo(csv)
        self.assertNotIn('Preço fora do padrão (histórico)',
                         [e.tipo for e in tabela2.excecoes])


if __name__ == '__main__':
    unittest.main()
