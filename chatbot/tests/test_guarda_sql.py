"""Validação do SQL do LLM (sem banco)."""
from django.test import SimpleTestCase

from chatbot.services.guarda_sql import SQLInvalido, validar_sql


class GuardaSQLTests(SimpleTestCase):
    def test_aceita_selects_normais(self):
        casos = [
            "SELECT SUM(valor_total) AS total FROM notas_fiscais WHERE data_compra >= '2026-12-01'",
            "SELECT nome_estabelecimento, ROUND(SUM(valor_total),2) t FROM notas_fiscais GROUP BY 1 ORDER BY 2 DESC LIMIT 5",
            "SELECT c.categoria, SUM(p.valor_total) FROM produtos_nota_fiscal p JOIN categorias c ON c.id = p.categoria_fk_id GROUP BY 1",
            "SELECT nome FROM produtos_nota_fiscal WHERE nome ILIKE '%leite%'",
            "WITH m AS (SELECT date_trunc('month', data_compra) mes, SUM(valor_total) t FROM notas_fiscais GROUP BY 1) SELECT * FROM m",
            "SELECT to_char(data_compra,'YYYY-MM'), EXTRACT(month FROM data_compra), CURRENT_DATE - INTERVAL '30 days' FROM notas_fiscais",
            "SELECT d::date FROM generate_series('2026-01-01'::date, '2026-03-01'::date, '1 month') d",
            "SELECT 1 UNION ALL SELECT 2",
        ]
        for sql in casos:
            with self.subTest(sql=sql):
                self.assertTrue(validar_sql(sql).upper().startswith(("SELECT", "WITH")))

    def test_preserva_curinga_do_like(self):
        self.assertIn("'%leite%'", validar_sql("SELECT 1 FROM produtos_nota_fiscal WHERE nome ILIKE '%leite%'"))

    def test_rejeita_comandos_que_nao_sao_select(self):
        for sql in [
            "DELETE FROM notas_fiscais",
            "UPDATE notas_fiscais SET valor_total = 0",
            "INSERT INTO categorias (categoria) VALUES ('x')",
            "DROP TABLE food_register_notasfiscais",
            "TRUNCATE notas_fiscais",
            "ALTER TABLE notas_fiscais ADD COLUMN x int",
            "SET ROLE postgres",
            "COPY notas_fiscais TO '/tmp/x'",
        ]:
            with self.subTest(sql=sql), self.assertRaises(SQLInvalido):
                validar_sql(sql)

    def test_rejeita_multiplas_instrucoes_e_injecao(self):
        for sql in [
            "SELECT 1; DROP TABLE x",
            "SELECT 1 FROM notas_fiscais; SELECT 2",
            "SELECT 1) AS r; DELETE FROM notas_fiscais; --",
        ]:
            with self.subTest(sql=sql), self.assertRaises(SQLInvalido):
                validar_sql(sql)

    def test_rejeita_cte_que_modifica_dados(self):
        with self.assertRaises(SQLInvalido):
            validar_sql("WITH x AS (DELETE FROM notas_fiscais RETURNING *) SELECT * FROM x")

    def test_rejeita_tabelas_fora_do_esquema(self):
        for sql in [
            "SELECT * FROM food_register_usuarios",
            "SELECT * FROM food_register_notasfiscais",
            "SELECT * FROM pg_catalog.pg_user",
            "SELECT * FROM information_schema.tables",
            "SELECT * FROM public.notas_fiscais",
            'SELECT * FROM "food_register_usuarios"',
            "SELECT * FROM notas_fiscais n JOIN auth_user u ON true",
            "SELECT * FROM pg_stat_activity",
        ]:
            with self.subTest(sql=sql), self.assertRaises(SQLInvalido):
                validar_sql(sql)

    def test_rejeita_cte_com_nome_de_tabela_virtual(self):
        with self.assertRaises(SQLInvalido):
            validar_sql("WITH notas_fiscais AS (SELECT 1) SELECT * FROM notas_fiscais")

    def test_rejeita_funcoes_perigosas(self):
        for sql in [
            "SELECT pg_read_file('/etc/passwd')",
            "SELECT set_config('transaction_read_only','off',false)",
            "SELECT current_setting('server_version')",
            "SELECT pg_sleep(100)",
            "SELECT * FROM dblink('x','select 1') AS t(a int)",
            "SELECT lo_import('/etc/passwd')",
            "SELECT * FROM pg_ls_dir('/')",
        ]:
            with self.subTest(sql=sql), self.assertRaises(SQLInvalido):
                validar_sql(sql)

    def test_rejeita_select_into_e_lock(self):
        for sql in ["SELECT * INTO novo FROM notas_fiscais", "SELECT * FROM notas_fiscais FOR UPDATE"]:
            with self.subTest(sql=sql), self.assertRaises(SQLInvalido):
                validar_sql(sql)

    def test_rejeita_vazio_sintaxe_e_tamanho(self):
        for sql in ["", "   ", "SELEC FROM", "SELECT " + "1," * 3000 + "1"]:
            with self.subTest(sql=sql[:20]), self.assertRaises(SQLInvalido):
                validar_sql(sql)
