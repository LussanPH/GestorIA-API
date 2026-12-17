"""Testes da listagem de notas, detalhe e dashboard."""
from datetime import date
from decimal import Decimal

from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from food_register.models import NotasFiscais, ProdutosNotasFiscais
from food_register.tests.test_categorias import subcategoria

NOTAS_URL = "/api/notas/"
DASHBOARD_URL = "/api/dashboard/"
ITENS_URL = "/api/itens/"


class ListagemDashboardTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            "lista@exemplo.com", "senha123", nome_completo="Lista"
        )
        self.outro = get_user_model().objects.create_user(
            "outro@exemplo.com", "senha123", nome_completo="Outro"
        )
        self.client.force_authenticate(self.user)

        self.mercearia = subcategoria("Alimentos e bebidas", "Mercearia")
        self.bebidas = subcategoria("Alimentos e bebidas", "Bebidas")
        self.louca = subcategoria("Limpeza", "Louça")

        # valor_total é líquido: 25,00 dos produtos − 2,50 de desconto.
        self.nota1 = self._criar_nota(
            "1", self.user, date(2026, 11, 1), "22.50", desconto="2.50"
        )
        self._criar_produto(self.nota1, "Arroz", "10.00", self.mercearia)
        self._criar_produto(self.nota1, "Detergente", "15.00", self.louca)

        self.nota2 = self._criar_nota("2", self.user, date(2026, 10, 15), "8.00")
        self._criar_produto(self.nota2, "Café", "8.00", self.bebidas)

        self.nota_outro = self._criar_nota(
            "3", self.outro, date(2026, 11, 2), "99.00"
        )
        self._criar_produto(
            self.nota_outro, "Picanha", "99.00", self.mercearia
        )

    def _criar_nota(self, chave, usuario, data, total, desconto="0"):
        return NotasFiscais.objects.create(
            chave_acesso=chave,
            fk_usuario=usuario,
            data_compra=data,
            valor_total=Decimal(total),
            desconto=Decimal(desconto),
            cnpj="",
            nome_estabelecimento="Mercado Teste",
            metodo_pag="pix",
        )

    def _criar_produto(self, nota, nome, total, sub):
        return ProdutosNotasFiscais.objects.create(
            nota_fk=nota,
            un=Decimal("1.000"),
            valor_unitario=Decimal(total),
            valor_total=Decimal(total),
            descricao=nome.upper(),
            nome=nome,
            marca="nao_identificada",
            subcategoria_fk=sub,
        )

    def test_lista_somente_notas_do_usuario(self):
        resposta = self.client.get(NOTAS_URL)

        self.assertEqual(resposta.status_code, 200)
        dados = resposta.json()
        self.assertEqual([nota["chave_acesso"] for nota in dados], ["1", "2"])

        nota1 = dados[0]
        self.assertEqual(nota1["valor_total"], "22.50")  # com o desconto aplicado
        self.assertEqual(nota1["desconto"], "2.50")
        self.assertEqual(nota1["total_produtos"], "25.00")  # bruto: soma dos produtos
        self.assertEqual(nota1["qtd_produtos"], 2)

        nota2 = dados[1]
        self.assertEqual(nota2["total_produtos"], "8.00")
        self.assertEqual(nota2["qtd_produtos"], 1)

    def test_lista_filtra_por_periodo(self):
        resposta = self.client.get(
            NOTAS_URL, {"inicio": "2026-11-01", "fim": "2026-11-30"}
        )

        self.assertEqual(resposta.status_code, 200)
        dados = resposta.json()
        self.assertEqual(len(dados), 1)
        self.assertEqual(dados[0]["chave_acesso"], "1")

    def test_lista_periodo_invalido_retorna_400(self):
        resposta = self.client.get(
            NOTAS_URL, {"inicio": "2026-11-02", "fim": "2026-11-01"}
        )
        self.assertEqual(resposta.status_code, 400)

    def test_detalhe_da_nota(self):
        resposta = self.client.get(f"{NOTAS_URL}1/")

        self.assertEqual(resposta.status_code, 200)
        dados = resposta.json()
        self.assertEqual(dados["chave_acesso"], "1")
        self.assertEqual(dados["qtd_produtos"], 2)
        self.assertEqual(dados["total_produtos"], "25.00")
        self.assertEqual(dados["desconto"], "2.50")
        self.assertEqual(len(dados["produtos"]), 2)
        self.assertEqual(
            {
                (p["categoria"], p["subcategoria_id"], p["subcategoria"])
                for p in dados["produtos"]
            },
            {
                ("Alimentos e bebidas", self.mercearia.id, "Mercearia"),
                ("Limpeza", self.louca.id, "Louça"),
            },
        )
        self.assertEqual(
            {produto["descricao"] for produto in dados["produtos"]},
            {"ARROZ", "DETERGENTE"},
        )

    def test_detalhe_de_outro_usuario_retorna_404(self):
        self.assertEqual(self.client.get(f"{NOTAS_URL}3/").status_code, 404)

    def test_detalhe_inexistente_retorna_404(self):
        self.assertEqual(self.client.get(f"{NOTAS_URL}999/").status_code, 404)

    def test_exclui_nota_do_usuario(self):
        resposta = self.client.delete(f"{NOTAS_URL}1/")

        self.assertEqual(resposta.status_code, 204)
        self.assertFalse(NotasFiscais.objects.filter(chave_acesso="1").exists())
        # Os produtos saem junto com a nota; os das outras notas ficam.
        self.assertFalse(
            ProdutosNotasFiscais.objects.filter(nota_fk_id="1").exists()
        )
        self.assertTrue(NotasFiscais.objects.filter(chave_acesso="2").exists())
        self.assertEqual(
            ProdutosNotasFiscais.objects.filter(nota_fk_id="2").count(), 1
        )
        self.assertEqual(self.client.get(f"{NOTAS_URL}1/").status_code, 404)

    def test_excluir_nota_de_outro_usuario_retorna_404(self):
        resposta = self.client.delete(f"{NOTAS_URL}3/")

        self.assertEqual(resposta.status_code, 404)
        self.assertTrue(NotasFiscais.objects.filter(chave_acesso="3").exists())
        self.assertEqual(
            ProdutosNotasFiscais.objects.filter(nota_fk_id="3").count(), 1
        )

    def test_excluir_nota_inexistente_retorna_404(self):
        self.assertEqual(self.client.delete(f"{NOTAS_URL}999/").status_code, 404)

    def test_excluir_exige_autenticacao(self):
        self.client.force_authenticate(None)

        resposta = self.client.delete(f"{NOTAS_URL}1/")

        self.assertIn(resposta.status_code, (401, 403))
        self.assertTrue(NotasFiscais.objects.filter(chave_acesso="1").exists())

    def test_dashboard_apos_excluir(self):
        self.client.delete(f"{NOTAS_URL}1/")

        dados = self.client.get(DASHBOARD_URL).json()

        # Sobra só a nota 2 (Café, R$ 8,00).
        self.assertEqual(dados["qtd_notas"], 1)
        self.assertEqual(dados["qtd_produtos"], 1)
        self.assertEqual(dados["total_produtos"], "8.00")
        self.assertEqual(dados["total_descontos"], "0.00")
        self.assertEqual(dados["total_liquido"], "8.00")
        self.assertEqual(dados["total_cupons"], "8.00")
        self.assertEqual(
            dados["por_categoria"],
            [
                {
                    "categoria_id": self.bebidas.categoria_fk_id,
                    "categoria": "Alimentos e bebidas",
                    "total": "8.00",
                    "quantidade": 1,
                    "subcategorias": [
                        {
                            "subcategoria_id": self.bebidas.id,
                            "subcategoria": "Bebidas",
                            "total": "8.00",
                            "quantidade": 1,
                        },
                    ],
                },
            ],
        )

    def test_dashboard_geral(self):
        resposta = self.client.get(DASHBOARD_URL)

        self.assertEqual(resposta.status_code, 200)
        dados = resposta.json()
        # Bruto: 10 + 15 + 8. Líquido: 33,00 − 2,50 de desconto da nota 1.
        self.assertEqual(dados["total_produtos"], "33.00")
        self.assertEqual(dados["total_descontos"], "2.50")
        self.assertEqual(dados["total_liquido"], "30.50")
        self.assertEqual(dados["total_cupons"], "30.50")
        self.assertEqual(dados["qtd_notas"], 2)
        self.assertEqual(dados["qtd_produtos"], 3)
        self.assertIsNone(dados["periodo"]["inicio"])
        self.assertIsNone(dados["periodo"]["fim"])

        # Por categoria fica bruto: o desconto é do cupom e não é rateado.
        # Categorias e subcategorias vêm da maior para a menor.
        self.assertEqual(
            [
                (c["categoria"], c["total"], c["quantidade"],
                 [(s["subcategoria"], s["total"], s["quantidade"]) for s in c["subcategorias"]])
                for c in dados["por_categoria"]
            ],
            [
                ("Alimentos e bebidas", "18.00", 2, [("Mercearia", "10.00", 1), ("Bebidas", "8.00", 1)]),
                ("Limpeza", "15.00", 1, [("Louça", "15.00", 1)]),
            ],
        )
        # Por mês usa o total das notas, com o desconto aplicado.
        self.assertEqual(
            dados["por_mes"],
            [
                {"mes": "2026-10", "total": "8.00", "desconto": "0.00", "bruto": "8.00"},
                {"mes": "2026-11", "total": "22.50", "desconto": "2.50", "bruto": "25.00"},
            ],
        )

    def test_dashboard_filtra_por_periodo(self):
        resposta = self.client.get(
            DASHBOARD_URL, {"inicio": "2026-11-01", "fim": "2026-11-30"}
        )

        self.assertEqual(resposta.status_code, 200)
        dados = resposta.json()
        self.assertEqual(dados["total_produtos"], "25.00")
        self.assertEqual(dados["total_descontos"], "2.50")
        self.assertEqual(dados["total_liquido"], "22.50")
        self.assertEqual(dados["total_cupons"], "22.50")
        self.assertEqual(dados["qtd_notas"], 1)
        self.assertEqual(dados["qtd_produtos"], 2)
        self.assertEqual(
            [(c["categoria"], c["total"]) for c in dados["por_categoria"]],
            [("Limpeza", "15.00"), ("Alimentos e bebidas", "10.00")],
        )

    def test_dashboard_periodo_vazio(self):
        resposta = self.client.get(
            DASHBOARD_URL, {"inicio": "2027-01-01", "fim": "2027-01-31"}
        )

        self.assertEqual(resposta.status_code, 200)
        dados = resposta.json()
        self.assertEqual(dados["total_produtos"], "0.00")
        self.assertEqual(dados["total_descontos"], "0.00")
        self.assertEqual(dados["total_liquido"], "0.00")
        self.assertEqual(dados["total_cupons"], "0.00")
        self.assertEqual(dados["qtd_notas"], 0)
        self.assertEqual(dados["qtd_produtos"], 0)
        self.assertEqual(dados["por_categoria"], [])
        self.assertEqual(dados["por_mes"], [])

    def test_dashboard_periodo_invalido_retorna_400(self):
        resposta = self.client.get(
            DASHBOARD_URL, {"inicio": "2026-11-02", "fim": "2026-11-01"}
        )
        self.assertEqual(resposta.status_code, 400)

    def test_exige_autenticacao(self):
        self.client.force_authenticate(None)
        for url in (NOTAS_URL, f"{NOTAS_URL}1/", DASHBOARD_URL, ITENS_URL):
            with self.subTest(url=url):
                self.assertIn(self.client.get(url).status_code, (401, 403))

    def test_itens_do_usuario_com_dados_da_nota(self):
        resposta = self.client.get(ITENS_URL)

        self.assertEqual(resposta.status_code, 200)
        dados = resposta.json()
        # Só os itens do usuário, da compra mais recente para a mais antiga.
        self.assertEqual([i["nome"] for i in dados], ["Arroz", "Detergente", "Café"])
        self.assertEqual(
            dados[1],
            {
                "id": dados[1]["id"],
                "chave_acesso": "1",
                "data_compra": "2026-11-01",
                "cnpj": "",
                "nome_estabelecimento": "Mercado Teste",
                "metodo_pag": "pix",
                "descricao": "DETERGENTE",
                "nome": "Detergente",
                "marca": "nao_identificada",
                "un": "1.000",
                "valor_unitario": "15.00",
                "valor_total": "15.00",
                "categoria_id": self.louca.categoria_fk_id,
                "categoria": "Limpeza",
                "subcategoria_id": self.louca.id,
                "subcategoria": "Louça",
            },
        )

    def test_itens_filtra_por_periodo(self):
        resposta = self.client.get(ITENS_URL, {"inicio": "2026-10-01", "fim": "2026-10-31"})

        self.assertEqual(resposta.status_code, 200)
        self.assertEqual([i["nome"] for i in resposta.json()], ["Café"])

    def test_itens_periodo_invalido_retorna_400(self):
        resposta = self.client.get(ITENS_URL, {"inicio": "2026-11-02", "fim": "2026-11-01"})
        self.assertEqual(resposta.status_code, 400)
