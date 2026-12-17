"""Testes dos perfis de fornecedor: memória do formato de cada um."""
import json
import tempfile
import unittest
from pathlib import Path

import openpyxl

from case_novo_ambiente.catalogo import Catalogo
from case_novo_ambiente.perfis import (
    ArmazenamentoPerfis, PerfilFornecedor)
from case_novo_ambiente.pipeline import processar_arquivo

RAIZ = Path(__file__).parent.parent
CATALOGO = RAIZ / 'exemplos' / 'catalogo_exemplo.json'
XLSX_EXEMPLO = RAIZ / 'exemplos' / 'tabela_exemplo.xlsx'


class TestArmazenamentoPerfis(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.armaz = ArmazenamentoPerfis(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_carregar_inexistente_devolve_none(self):
        self.assertIsNone(self.armaz.carregar('Fornecedor Novo'))

    def test_salvar_e_carregar(self):
        perfil, mudou = self.armaz.atualizar(
            'Oficina Modelo', tipo_arquivo='pdf',
            layouts=['grade', 'lista livre', 'imagem'], parser='pdf')
        self.assertFalse(mudou)
        carregado = self.armaz.carregar('Oficina Modelo')
        self.assertEqual(carregado.tipo_arquivo, 'pdf')
        self.assertEqual(carregado.parser, 'pdf')
        self.assertIn('grade', carregado.layouts)
        self.assertEqual(carregado.n_tabelas, 1)

    def test_criacao_com_mapeamento_nao_e_mudanca(self):
        # a primeira tabela cria o perfil: aprender as colunas não é
        # "o formato mudou" — só a segunda em diante compara
        _perfil, mudou = self.armaz.atualizar(
            'Oficina Modelo', tipo_arquivo='planilha', layouts=['tabela'],
            parser='planilha',
            mapeamento_colunas={'codigo': 'codigo', 'preco': 'preco'})
        self.assertFalse(mudou)

    def test_segunda_tabela_nao_muda_nada(self):
        self.armaz.atualizar('Oficina Modelo', tipo_arquivo='pdf',
                             layouts=['grade'], parser='pdf')
        _perfil, mudou = self.armaz.atualizar(
            'Oficina Modelo', tipo_arquivo='pdf', layouts=['grade'],
            parser='pdf')
        self.assertFalse(mudou)

    def test_mudanca_de_parser_vai_para_a_auditoria(self):
        self.armaz.atualizar('Oficina Modelo', tipo_arquivo='pdf',
                             layouts=['grade'], parser='pdf')
        perfil, mudou = self.armaz.atualizar(
            'Oficina Modelo', tipo_arquivo='pdf', layouts=['grade'],
            parser='planilha')
        self.assertTrue(mudou)
        self.assertEqual(perfil.parser, 'planilha')
        self.assertTrue(any('Parser mudou' in h for h in perfil.historico))

    def test_listar(self):
        self.armaz.atualizar('Beta', tipo_arquivo='csv', parser='csv')
        self.armaz.atualizar('Alfa', tipo_arquivo='pdf', parser='pdf')
        nomes = [p.fornecedor for p in self.armaz.listar()]
        self.assertEqual(nomes, ['Alfa', 'Beta'])

    def test_nome_de_arquivo_seguro(self):
        caminho = self.armaz.caminho('Oficina Modelo Móveis Ltda.')
        self.assertNotIn(' ', caminho.name)
        self.assertNotIn('ó', caminho.name)
        self.assertTrue(caminho.name.endswith('.json'))


class TestPerfilNoPipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.perfis_dir = Path(self.tmp.name) / 'perfis'
        self.catalogo = Catalogo.de_json(CATALOGO)

    def tearDown(self):
        self.tmp.cleanup()

    def test_processar_duas_vezes_usa_o_perfil(self):
        # primeira: cria o perfil; segunda: usa o perfil guardado
        t1 = processar_arquivo(XLSX_EXEMPLO, catalogo=self.catalogo,
                               perfis_dir=self.perfis_dir)
        self.assertFalse(t1.perfil_usado)
        t2 = processar_arquivo(XLSX_EXEMPLO, catalogo=self.catalogo,
                               perfis_dir=self.perfis_dir)
        self.assertTrue(t2.perfil_usado)
        self.assertEqual(t2.n_linhas, t1.n_linhas)
        perfil = ArmazenamentoPerfis(self.perfis_dir).carregar(
            t1.fornecedor)
        self.assertEqual(perfil.n_tabelas, 2)
        self.assertEqual(perfil.tipo_arquivo, 'planilha')
        self.assertIn('tabela', perfil.layouts)

    def test_correspondencia_do_perfil_sem_catalogo(self):
        # planilha com uma linha sem código: 'Poltrona Juçara' é o JUC-01
        caminho = Path(self.tmp.name) / 'sem-codigo.xlsx'
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.append(['codigo', 'produto', 'variacao', 'preco'])
        ws.append(['', 'Poltrona Juçara', 'Grade 1', 5290.0])
        ws.append(['CAL-01', 'Mesa de centro Calcário', 'Freijó', 3780.0])
        wb.save(caminho)
        # 1ª vez: correspondência pelo catálogo, que o perfil aprende
        t1 = processar_arquivo(caminho, catalogo=self.catalogo,
                               fornecedor='Oficina Modelo',
                               perfis_dir=self.perfis_dir)
        linha = [ln for ln in t1.linhas if ln.produto == 'Poltrona Juçara'][0]
        self.assertEqual(linha.codigo, 'JUC-01')
        # 2ª vez: sem catálogo, o perfil lembra a correspondência
        t2 = processar_arquivo(caminho, catalogo=None,
                               fornecedor='Oficina Modelo',
                               perfis_dir=self.perfis_dir)
        self.assertTrue(t2.perfil_usado)
        linha = [ln for ln in t2.linhas if ln.produto == 'Poltrona Juçara'][0]
        self.assertEqual(linha.codigo, 'JUC-01')
        self.assertTrue(any('perfil do fornecedor' in f
                            for f in linha.flags))

    def test_perfil_json_e_legivel(self):
        processar_arquivo(XLSX_EXEMPLO, catalogo=self.catalogo,
                          perfis_dir=self.perfis_dir)
        arquivos = list(self.perfis_dir.glob('*.json'))
        self.assertEqual(len(arquivos), 1)
        dados = json.loads(arquivos[0].read_text(encoding='utf-8'))
        self.assertIn('fornecedor', dados)
        self.assertIn('layouts', dados)
        self.assertIn('historico', dados)


if __name__ == '__main__':
    unittest.main()
