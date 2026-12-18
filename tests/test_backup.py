"""Testes de backup e restauração da base SQLite."""
import sqlite3
import tempfile
import unittest
from pathlib import Path

from case_novo_ambiente.backup import eh_base_valida, fazer_backup, restaurar
from case_novo_ambiente.base_precos import (conectar, listar_versoes,
                                            publicar_versao, reverter,
                                            ultima_versao)
from case_novo_ambiente.modelos import LinhaPreco


def _linhas(preco_base=1000.0):
    return [LinhaPreco(codigo=f'T-{i:02d}', produto=f'Produto {i}',
                       variacao='Grade 1 — A', preco=preco_base + i * 100.0,
                       vigencia_de='04/01/2027')
            for i in range(1, 4)]


class TestBackup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.base = self.dir / 'precos.db'
        self.conn = conectar(self.base)
        publicar_versao(self.conn, _linhas(1000.0), tabela_n='27')
        publicar_versao(self.conn, _linhas(2000.0), tabela_n='27')

    def tearDown(self):
        self.conn.close()
        self.tmp.cleanup()

    def test_backup_e_restaurar(self):
        bak = self.dir / 'backup.db'
        fazer_backup(self.base, bak)
        self.assertTrue(bak.exists())
        self.assertTrue(eh_base_valida(bak))
        # publica v3 e depois restaura o backup (só v1 e v2)
        publicar_versao(self.conn, _linhas(3000.0), tabela_n='27')
        self.assertEqual(ultima_versao(self.conn), 3)
        self.conn.close()
        destino, preservado = restaurar(bak, self.base)
        self.assertTrue(preservado.exists())  # a base atual virou .bak
        conn2 = conectar(self.base)
        try:
            self.assertEqual(ultima_versao(conn2), 2)
            self.assertEqual(len(listar_versoes(conn2)), 2)
            # a reversão continua funcionando depois da restauração
            nova = reverter(conn2, 1, criado_por='eric')
            self.assertEqual(nova, 3)
            self.assertEqual(ultima_versao(conn2), 3)
        finally:
            conn2.close()
        # o .bak tem as 3 versões (a base que foi substituída)
        conn3 = conectar(preservado)
        try:
            self.assertEqual(ultima_versao(conn3), 3)
        finally:
            conn3.close()

    def test_backup_de_base_inexistente_erro(self):
        with self.assertRaises(FileNotFoundError):
            fazer_backup(self.dir / 'nao-existe.db', self.dir / 'b.db')

    def test_backup_de_arquivo_invalido_erro(self):
        ruim = self.dir / 'ruim.db'
        ruim.write_text('não é sqlite', encoding='utf-8')
        self.assertFalse(eh_base_valida(ruim))
        with self.assertRaises(ValueError):
            fazer_backup(ruim, self.dir / 'b.db')

    def test_restaurar_backup_invalido_nao_altera_nada(self):
        ruim = self.dir / 'ruim.db'
        ruim.write_text('não é sqlite', encoding='utf-8')
        with self.assertRaises(ValueError):
            restaurar(ruim, self.base)
        # a base continua intacta, com 2 versões
        self.assertEqual(ultima_versao(self.conn), 2)
        self.assertFalse(Path(str(self.base) + '.bak').exists())

    def test_restaurar_backup_inexistente_erro(self):
        with self.assertRaises(FileNotFoundError):
            restaurar(self.dir / 'nao-existe.db', self.base)

    def test_restaurar_sem_base_atual_nao_cria_bak(self):
        bak = self.dir / 'backup.db'
        fazer_backup(self.base, bak)
        destino_novo = self.dir / 'nova.db'
        _, preservado = restaurar(bak, destino_novo)
        self.assertIsNone(preservado)
        self.assertTrue(eh_base_valida(destino_novo))


if __name__ == '__main__':
    unittest.main()
