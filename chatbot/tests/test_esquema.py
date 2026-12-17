"""Esquema do chatbot sobre os models reais (produto -> subcategoria -> categoria)."""
from datetime import date
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import TestCase

from chatbot.services import esquema
from chatbot.services.executor import ErroConsulta, executar_consulta
from chatbot.services.guarda_sql import SQLInvalido, validar_sql
from food_register.models import NotasFiscais, ProdutosNotasFiscais, Subcategorias


class EsquemaTests(TestCase):
    def setUp(self):
        U = get_user_model()
        self.ana = U.objects.create_user("ana@x.com", "senha123", nome_completo="Ana")
        self.bia = U.objects.create_user("bia@x.com", "senha123", nome_completo="Bia")
        lat = Subcategorias.objects.get(categoria_fk__categoria="Alimentos e bebidas", subcategoria="Laticínios")
        for u, chave, v in [(self.ana, "1", "10.00"), (self.bia, "2", "500.00")]:
            n = NotasFiscais.objects.create(chave_acesso=chave, fk_usuario=u, data_compra=date(2026, 12, 1),
                                            valor_total=Decimal(v), nome_estabelecimento="Mercado X")
            ProdutosNotasFiscais.objects.create(nota_fk=n, descricao="LEITE", un=Decimal("1"), valor_unitario=Decimal(v),
                                                valor_total=Decimal(v), nome="Leite", subcategoria_fk=lat)

    def test_tabelas_e_descricao_seguem_os_models(self):
        self.assertEqual(esquema.tabelas_virtuais(),
                         {"notas_fiscais", "produtos_nota_fiscal", "categorias", "subcategorias"})
        d = esquema.descricao_esquema()
        self.assertIn("subcategoria_fk_id", d)
        self.assertNotIn("FK -> categorias.id\n  subcategoria_fk_id", d)   # o produto não tem categoria_fk
        self.assertIn("subcategorias.categoria_fk_id -> categorias.id", d)

    def test_prefixo_nao_seleciona_coluna_que_nao_existe(self):
        pref = esquema.prefixo_escopo(self.ana.pk)
        self.assertNotIn("AS categoria_fk_id", pref.split("produtos_nota_fiscal AS")[1].split("categorias AS")[0])

    def test_gasto_por_categoria_e_subcategoria_com_isolamento(self):
        sql = ("SELECT c.categoria, s.subcategoria, SUM(p.valor_total) AS total FROM produtos_nota_fiscal p "
               "JOIN subcategorias s ON s.id = p.subcategoria_fk_id JOIN categorias c ON c.id = s.categoria_fk_id "
               "GROUP BY 1, 2")
        self.assertEqual(executar_consulta(sql, self.ana).linhas, [["Alimentos e bebidas", "Laticínios", 10.0]])
        self.assertEqual(executar_consulta(sql, self.bia).linhas, [["Alimentos e bebidas", "Laticínios", 500.0]])

    def test_categorias_e_subcategorias_sao_publicas_mas_tabelas_reais_nao(self):
        r = executar_consulta("SELECT COUNT(*) AS n FROM subcategorias", self.ana)
        self.assertGreater(r.linhas[0][0], 40)
        for sql in ["SELECT * FROM food_register_subcategorias", "SELECT * FROM food_register_produtosnotasfiscais"]:
            with self.subTest(sql=sql), self.assertRaises(ErroConsulta):
                executar_consulta(sql, self.ana)

    def test_contexto_traz_subcategorias_por_categoria(self):
        ctx = esquema.contexto_usuario(self.ana)
        self.assertIn("Laticínios", ctx["subcategorias_por_categoria"]["Alimentos e bebidas"])
        self.assertEqual(len(ctx["categorias"]), 10)   # 9 + Outros

    def test_backend_sem_subcategorias_gera_texto_sem_a_tabela(self):
        """Compatibilidade com versões antigas do backend (só texto; o SQL real depende do schema)."""
        with mock.patch.object(esquema, "_modelo_subcategorias", return_value=None):
            self.assertNotIn("subcategorias", esquema.tabelas_virtuais())
            self.assertNotIn("subcategorias\n", esquema.descricao_esquema())
            with self.assertRaises(SQLInvalido):
                validar_sql("SELECT * FROM subcategorias")
