"""Testes das regras de validação.

As armadilhas do PDF de exemplo:
  - JAT-02 Grade 2 (R$ 1.389,00) quebra a ordem crescente das grades:
    preço suspeito, com palpite, NUNCA corrigido automaticamente;
  - CAM-01 Couro: impresso R$ 7.490,00, corrigido para R$ 7.940,00 pelas
    "Correções desta edição" (a correção do fornecedor prevalece);
  - linhas sem preço ("sob consulta" / "—") ficam em branco, nunca zero.
"""
import unittest
from pathlib import Path

from case_novo_ambiente.modelos import LinhaPreco
from case_novo_ambiente.pipeline import processar_arquivo
from case_novo_ambiente.regras import aplica_correcoes, valida_precos

FIXTURE = Path(__file__).parent / 'fixtures' / 'Case_IA_Tabela_de_Precos_Exemplo.pdf'


@unittest.skipUnless(FIXTURE.exists(), 'fixture PDF de exemplo não encontrada')
class TestRegrasPDF(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tabela = processar_arquivo(FIXTURE)

    def test_outlier_jat02_suspeito_nao_corrigido(self):
        jat02_g2 = [ln for ln in self.tabela.linhas
                    if ln.codigo == 'JAT-02' and ln.variacao.startswith('Grade 2')]
        self.assertEqual(len(jat02_g2), 1)
        ln = jat02_g2[0]
        # o preço impresso é mantido — a IA não "conserta" sozinha
        self.assertAlmostEqual(ln.preco, 1389.0)
        self.assertIn('PREÇO SUSPEITO', ln.flags)
        suspeito = [e for e in self.tabela.excecoes
                    if e.tipo.startswith('Preço suspeito')]
        self.assertEqual(len(suspeito), 1)
        self.assertIn('13.890,00', suspeito[0].detalhe)  # palpite do dígito

    def test_correcao_cam01_aplicada(self):
        cam01_couro = [ln for ln in self.tabela.linhas
                       if ln.codigo == 'CAM-01' and ln.variacao.startswith('Couro')]
        self.assertEqual(len(cam01_couro), 1)
        ln = cam01_couro[0]
        self.assertAlmostEqual(ln.preco, 7940.0)  # valor corrigido, não o impresso
        self.assertTrue(any('corrigido' in f for f in ln.flags))

    def test_sem_preco_em_branco_nunca_zero(self):
        sem_preco = [ln for ln in self.tabela.linhas if ln.preco is None]
        self.assertEqual(len(sem_preco), 4)
        for ln in sem_preco:
            self.assertIsNone(ln.preco)
            self.assertIn('SEM PREÇO', ln.flags)
            self.assertNotEqual(ln.preco, 0)

    def test_preco_sem_centavos_normalizado(self):
        qua = [ln for ln in self.tabela.linhas
               if ln.codigo == 'QUA-45' and 'Travertino' in ln.variacao]
        self.assertEqual(len(qua), 1)
        self.assertAlmostEqual(qua[0].preco, 2350.0)
        self.assertTrue(any('sem centavos' in f for f in qua[0].flags))


class TestRegrasUnitarias(unittest.TestCase):
    def test_monotonicidade_ok_nao_sinaliza(self):
        linhas = [
            LinhaPreco(codigo='T-01', produto='Teste', variacao='Grade 1 — A', preco=100.0),
            LinhaPreco(codigo='T-01', produto='Teste', variacao='Grade 2 — B', preco=200.0),
            LinhaPreco(codigo='T-01', produto='Teste', variacao='Grade 3 — C', preco=300.0),
        ]
        excecoes = []
        valida_precos(linhas, excecoes)
        self.assertEqual(excecoes, [])
        self.assertTrue(all(not ln.flags for ln in linhas))

    def test_aplica_correcoes_desconhecida_nao_quebra(self):
        excecoes = []
        aplica_correcoes([], [], ['texto qualquer sem código'], excecoes)
        self.assertEqual(excecoes, [])


if __name__ == '__main__':
    unittest.main()
