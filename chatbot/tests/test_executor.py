"""Executor: isolamento por usuário, limite de linhas e erros (Postgres)."""
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from chatbot.services.executor import ErroConsulta, executar_consulta
from food_register.models import NotasFiscais, ProdutosNotasFiscais, Subcategorias


def _sub(categoria, subcategoria):
    return Subcategorias.objects.get(categoria_fk__categoria=categoria, subcategoria=subcategoria)


def _nota(chave, usuario, data, total, mercado, itens):
    n = NotasFiscais.objects.create(
        chave_acesso=chave, fk_usuario=usuario, data_compra=data,
        valor_total=Decimal(total), nome_estabelecimento=mercado, metodo_pag="pix",
    )
    for nome, valor, sub in itens:
        ProdutosNotasFiscais.objects.create(
            nota_fk=n, descricao=nome.upper(), un=Decimal("1"), valor_unitario=Decimal(valor),
            valor_total=Decimal(valor), nome=nome, subcategoria_fk=sub,
        )
    return n


class ExecutorTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.ana = U.objects.create_user("ana@x.com", "senha123", nome_completo="Ana Souza")
        self.bia = U.objects.create_user("bia@x.com", "senha123", nome_completo="Bia")
        self.alim = _sub("Alimentos e bebidas", "Laticínios")
        _nota("1", self.ana, date(2026, 12, 1), "30.00", "Mercado A",
              [("Leite integral", "10.00", self.alim), ("Arroz", "20.00", self.alim)])
        _nota("2", self.bia, date(2026, 12, 2), "999.00", "Mercado B",
              [("Picanha", "999.00", self.alim)])

    def test_soma_apenas_do_usuario(self):
        r = executar_consulta("SELECT SUM(valor_total) AS total FROM notas_fiscais", self.ana)
        self.assertEqual(r.colunas, ["total"])
        self.assertEqual(r.linhas, [[30.0]])
        r = executar_consulta("SELECT SUM(valor_total) AS total FROM produtos_nota_fiscal", self.bia)
        self.assertEqual(r.linhas, [[999.0]])

    def test_join_entre_tabelas_virtuais_e_like_com_percentual(self):
        r = executar_consulta(
            "SELECT p.nome, c.categoria, s.subcategoria, n.nome_estabelecimento FROM produtos_nota_fiscal p "
            "JOIN notas_fiscais n ON n.chave_acesso = p.nota_fk_id "
            "JOIN subcategorias s ON s.id = p.subcategoria_fk_id "
            "JOIN categorias c ON c.id = s.categoria_fk_id WHERE p.nome ILIKE '%leite%'",
            self.ana,
        )
        self.assertEqual(r.linhas, [["Leite integral", "Alimentos e bebidas", "Laticínios", "Mercado A"]])

    def test_datas_saem_em_iso(self):
        r = executar_consulta("SELECT data_compra FROM notas_fiscais", self.ana)
        self.assertEqual(r.linhas, [["2026-12-01"]])

    def test_usuario_sem_dados_recebe_vazio(self):
        carla = get_user_model().objects.create_user("c@x.com", "senha123", nome_completo="C")
        r = executar_consulta("SELECT * FROM notas_fiscais", carla)
        self.assertEqual(r.linhas, [])

    def test_nao_acessa_tabela_real_nem_de_outro_usuario(self):
        for sql in [
            "SELECT * FROM food_register_notasfiscais",
            "SELECT email FROM food_register_usuarios",
            "SELECT * FROM public.food_register_notasfiscais",
        ]:
            with self.subTest(sql=sql), self.assertRaises(ErroConsulta):
                executar_consulta(sql, self.ana)

    def test_cte_do_llm_nao_escapa_do_escopo(self):
        r = executar_consulta(
            "WITH x AS (SELECT valor_total FROM notas_fiscais) SELECT SUM(valor_total) FROM x", self.ana
        )
        self.assertEqual(r.linhas, [[30.0]])

    @override_settings(CHAT_MAX_LINHAS=2)
    def test_limite_de_linhas_marca_truncado(self):
        r = executar_consulta("SELECT g FROM generate_series(1, 10) g", self.ana)
        self.assertEqual(len(r.linhas), 2)
        self.assertTrue(r.truncado)

    def test_erro_do_banco_vira_erro_consulta_e_conexao_continua_ok(self):
        with self.assertRaises(ErroConsulta) as ctx:
            executar_consulta("SELECT coluna_inexistente FROM notas_fiscais", self.ana)
        self.assertIn("coluna_inexistente", str(ctx.exception))
        # a transação do teste não ficou quebrada
        self.assertEqual(executar_consulta("SELECT 1 AS x", self.ana).linhas, [[1]])

    def test_banco_fica_somente_leitura_mesmo_sem_a_guarda(self):
        """Defesa em profundidade: com a guarda burlada, o banco ainda recusa escrita."""
        from unittest import mock
        with mock.patch("chatbot.services.executor.validar_sql",
                        return_value="DELETE FROM food_register_notasfiscais"):
            with self.assertRaises(ErroConsulta):
                executar_consulta("qualquer", self.ana)
        self.assertEqual(NotasFiscais.objects.count(), 2)

    @override_settings(CHAT_SQL_TIMEOUT_MS=200)
    def test_timeout_de_consulta_lenta(self):
        with self.assertRaises(ErroConsulta):
            executar_consulta(
                "SELECT COUNT(*) FROM generate_series(1, 50000000) a, generate_series(1, 50000000) b", self.ana
            )


class ConsultasRealistasTests(TestCase):
    """SQL no estilo que o LLM costuma gerar: precisa sobreviver ao parse/regeneração."""

    def setUp(self):
        self.user = get_user_model().objects.create_user("r@x.com", "senha123", nome_completo="R")
        alim = _sub("Alimentos e bebidas", "Mercearia")
        limp = _sub("Limpeza", "Lava-roupas")
        _nota("a1", self.user, date(2026, 10, 5), "12.00", "Mercado A", [("Arroz", "12.00", alim)])
        _nota("a2", self.user, date(2026, 11, 5), "26.00", "Mercado A", [("Arroz", "14.00", alim), ("Detergente", "12.00", limp)])
        _nota("b1", self.user, date(2026, 11, 20), "10.00", "Mercado B", [("Arroz", "10.00", alim)])
        _nota("b2", self.user, date(2026, 12, 2), "9.00", "Mercado B", [("Detergente", "9.00", limp)])

    def _q(self, sql):
        return executar_consulta(sql, self.user)

    def test_serie_mensal_com_meses_sem_compra(self):
        r = self._q("""
            WITH meses AS (SELECT generate_series(date '2026-09-01', date '2026-12-01', interval '1 month')::date AS mes)
            SELECT to_char(m.mes, 'YYYY-MM') AS mes, COALESCE(SUM(n.valor_total), 0) AS total
            FROM meses m LEFT JOIN notas_fiscais n ON date_trunc('month', n.data_compra) = m.mes
            GROUP BY m.mes ORDER BY m.mes""")
        self.assertEqual(r.linhas, [["2026-09", 0.0], ["2026-10", 12.0], ["2026-11", 36.0], ["2026-12", 9.0]])

    def test_preco_medio_por_mercado_e_produto(self):
        r = self._q("""
            SELECT p.nome, n.nome_estabelecimento AS mercado, ROUND(AVG(p.valor_unitario)::numeric, 2) AS preco_medio
            FROM produtos_nota_fiscal p JOIN notas_fiscais n ON n.chave_acesso = p.nota_fk_id
            WHERE p.nome ILIKE '%arroz%' GROUP BY p.nome, n.nome_estabelecimento ORDER BY preco_medio""")
        self.assertEqual(r.linhas, [["Arroz", "Mercado B", 10.0], ["Arroz", "Mercado A", 13.0]])

    def test_janela_filter_having_e_case(self):
        r = self._q("""
            SELECT nome_estabelecimento AS mercado,
                   SUM(valor_total) FILTER (WHERE data_compra >= '2026-11-01') AS desde_nov,
                   RANK() OVER (ORDER BY SUM(valor_total) DESC) AS posicao,
                   CASE WHEN SUM(valor_total) > 30 THEN 'alto' ELSE 'baixo' END AS faixa
            FROM notas_fiscais GROUP BY nome_estabelecimento HAVING COUNT(*) >= 2 ORDER BY posicao""")
        self.assertEqual(r.linhas, [["Mercado A", 26.0, 1, "alto"], ["Mercado B", 19.0, 2, "baixo"]])

    def test_ultimos_30_dias_com_current_date(self):
        r = self._q("SELECT COUNT(*) AS n FROM notas_fiscais WHERE data_compra >= CURRENT_DATE - INTERVAL '30 days'")
        self.assertEqual(len(r.linhas), 1)

    def test_subconsulta_e_distinct(self):
        r = self._q("""
            SELECT DISTINCT nome FROM produtos_nota_fiscal
            WHERE nota_fk_id IN (SELECT chave_acesso FROM notas_fiscais WHERE nome_estabelecimento = 'Mercado B')
            ORDER BY nome""")
        self.assertEqual(r.linhas, [["Arroz"], ["Detergente"]])
