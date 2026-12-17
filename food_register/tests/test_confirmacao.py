"""Testes do POST /api/notas/confirmar/.

Todos os itens da nota são gravados (o app cobre qualquer tipo de produto);
cada item precisa de nome e subcategoria (a categoria vem dela).
"""
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db.models import ProtectedError
from rest_framework.test import APITestCase

from food_register.models import NotasFiscais, ProdutosNotasFiscais
from food_register.tests.test_categorias import subcategoria

URL = "/api/notas/confirmar/"


class ConfirmarNotaViewTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            "nota@exemplo.com", "senha123", nome_completo="Teste Nota"
        )
        self.client.force_authenticate(self.user)
        self.mercearia = subcategoria("Alimentos e bebidas", "Mercearia")
        self.louca = subcategoria("Limpeza", "Louça")

    def payload(self):
        return {
            "nota": {
                "chave_acesso": "1",
                "data_compra": "2026-11-03",
                "valor_total": "27.50",  # líquido: 30,00 dos itens − 2,50 de desconto
                "desconto": "2.50",
                "cnpj": "",
                "nome_estabelecimento": "Mercado Teste",
                "metodo_pag": "pix",
            },
            "produtos": [
                {
                    "n_item": 1,
                    "descricao": "ARROZ INTEGRAL 1KG",
                    "nome": "Arroz integral",
                    "marca": "",
                    "un": "1.000",
                    "valor_unitario": "10.00",
                    "valor_total": "10.00",
                    "subcategoria_id": self.mercearia.id,
                },
                {
                    "n_item": 2,
                    "descricao": "FEIJAO CARIOCA 1KG",
                    "nome": "Feijão carioca",
                    "marca": None,
                    "un": "1.000",
                    "valor_unitario": "15.00",
                    "valor_total": "15.00",
                    "subcategoria_id": self.mercearia.id,
                },
                {
                    "n_item": 3,
                    "descricao": "DETERGENTE 500ML",
                    "nome": "Detergente líquido",
                    "marca": "Ypê",
                    "un": "1.000",
                    "valor_unitario": "5.00",
                    "valor_total": "5.00",
                    "subcategoria_id": self.louca.id,
                },
            ],
        }

    def test_grava_nota_e_todos_os_produtos(self):
        resposta = self.client.post(URL, self.payload(), format="json")

        self.assertEqual(resposta.status_code, 201)
        corpo = resposta.json()
        self.assertEqual(corpo["nota"]["chave_acesso"], "1")
        self.assertEqual(corpo["nota"]["valor_total"], "27.50")
        self.assertEqual(corpo["nota"]["desconto"], "2.50")
        self.assertEqual(len(corpo["produtos"]), 3)
        self.assertEqual(
            [
                (p["categoria_id"], p["categoria"], p["subcategoria_id"], p["subcategoria"])
                for p in corpo["produtos"]
            ],
            [
                (self.mercearia.categoria_fk_id, "Alimentos e bebidas", self.mercearia.id, "Mercearia"),
                (self.mercearia.categoria_fk_id, "Alimentos e bebidas", self.mercearia.id, "Mercearia"),
                (self.louca.categoria_fk_id, "Limpeza", self.louca.id, "Louça"),
            ],
        )
        self.assertEqual(
            {produto["marca"] for produto in corpo["produtos"]},
            {"nao_identificada", "Ypê"},
        )

        nota = NotasFiscais.objects.get(chave_acesso="1")
        self.assertEqual(nota.fk_usuario, self.user)
        self.assertEqual(nota.valor_total, Decimal("27.50"))
        self.assertEqual(nota.desconto, Decimal("2.50"))
        self.assertEqual(ProdutosNotasFiscais.objects.count(), 3)
        self.assertEqual(
            ProdutosNotasFiscais.objects.get(descricao="DETERGENTE 500ML").subcategoria_fk,
            self.louca,
        )
        self.assertEqual(
            sum(p.valor_total for p in ProdutosNotasFiscais.objects.all()),
            Decimal("30.00"),
        )

    def test_guarda_a_descricao_bruta_da_nota(self):
        self.client.post(URL, self.payload(), format="json")
        self.assertEqual(
            set(ProdutosNotasFiscais.objects.values_list("descricao", flat=True)),
            {"ARROZ INTEGRAL 1KG", "FEIJAO CARIOCA 1KG", "DETERGENTE 500ML"},
        )

    def test_total_da_nota_e_liquido(self):
        self.client.post(URL, self.payload(), format="json")
        nota = NotasFiscais.objects.get()
        soma = sum(p.valor_total for p in ProdutosNotasFiscais.objects.all())
        self.assertEqual(soma, Decimal("30.00"))  # bruto = soma dos itens
        self.assertEqual(nota.valor_total, soma - nota.desconto)

    def test_desconto_e_opcional(self):
        dados = self.payload()
        del dados["nota"]["desconto"]
        dados["nota"]["valor_total"] = "30.00"  # sem desconto, líquido = bruto
        resposta = self.client.post(URL, dados, format="json")
        self.assertEqual(resposta.status_code, 201)
        self.assertEqual(NotasFiscais.objects.get().desconto, Decimal("0"))

    def test_total_bruto_com_desconto_retorna_400(self):
        # O total enviado precisa já ter o desconto aplicado.
        dados = self.payload()
        dados["nota"]["valor_total"] = "30.00"  # bruto, com desconto de 2,50
        resposta = self.client.post(URL, dados, format="json")
        self.assertEqual(resposta.status_code, 400)
        self.assertIn("valor_total", resposta.json()["nota"])
        self.assertEqual(NotasFiscais.objects.count(), 0)

    def test_desconto_maior_que_a_soma_dos_itens_retorna_400(self):
        dados = self.payload()
        dados["nota"]["desconto"] = "31.00"
        dados["nota"]["valor_total"] = "0.00"
        resposta = self.client.post(URL, dados, format="json")
        self.assertEqual(resposta.status_code, 400)
        self.assertIn("desconto", resposta.json()["nota"])
        self.assertEqual(NotasFiscais.objects.count(), 0)

    def test_desconto_igual_a_soma_dos_itens_zera_o_total(self):
        dados = self.payload()
        dados["nota"]["desconto"] = "30.00"
        dados["nota"]["valor_total"] = "0.00"
        resposta = self.client.post(URL, dados, format="json")
        self.assertEqual(resposta.status_code, 201)
        self.assertEqual(NotasFiscais.objects.get().valor_total, Decimal("0"))

    def test_chave_duplicada_retorna_409(self):
        self.assertEqual(
            self.client.post(URL, self.payload(), format="json").status_code, 201
        )
        resposta = self.client.post(URL, self.payload(), format="json")
        self.assertEqual(resposta.status_code, 409)
        self.assertEqual(NotasFiscais.objects.count(), 1)
        self.assertEqual(ProdutosNotasFiscais.objects.count(), 3)

    def test_total_incoerente_retorna_400(self):
        dados = self.payload()
        dados["nota"]["valor_total"] = "99.00"
        resposta = self.client.post(URL, dados, format="json")
        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(NotasFiscais.objects.count(), 0)

    def test_item_sem_subcategoria_retorna_400(self):
        dados = self.payload()
        dados["produtos"][2]["subcategoria_id"] = None
        resposta = self.client.post(URL, dados, format="json")
        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(NotasFiscais.objects.count(), 0)

    def test_item_so_com_categoria_retorna_400(self):
        dados = self.payload()
        del dados["produtos"][2]["subcategoria_id"]
        dados["produtos"][2]["categoria_id"] = self.louca.categoria_fk_id
        resposta = self.client.post(URL, dados, format="json")
        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(NotasFiscais.objects.count(), 0)

    def test_categoria_coerente_com_a_subcategoria_e_aceita(self):
        dados = self.payload()
        dados["produtos"][2]["categoria_id"] = self.louca.categoria_fk_id
        resposta = self.client.post(URL, dados, format="json")
        self.assertEqual(resposta.status_code, 201)

    def test_categoria_divergente_da_subcategoria_retorna_400(self):
        dados = self.payload()
        dados["produtos"][2]["categoria_id"] = self.mercearia.categoria_fk_id
        resposta = self.client.post(URL, dados, format="json")
        self.assertEqual(resposta.status_code, 400)
        self.assertIn("produtos", resposta.json())
        self.assertEqual(NotasFiscais.objects.count(), 0)

    def test_item_sem_nome_retorna_400(self):
        dados = self.payload()
        dados["produtos"][2]["nome"] = ""
        resposta = self.client.post(URL, dados, format="json")
        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(NotasFiscais.objects.count(), 0)

    def test_subcategoria_inexistente_retorna_400(self):
        dados = self.payload()
        dados["produtos"][0]["subcategoria_id"] = 999999
        resposta = self.client.post(URL, dados, format="json")
        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(NotasFiscais.objects.count(), 0)

    def test_n_item_duplicado_retorna_400(self):
        dados = self.payload()
        dados["produtos"][1]["n_item"] = 1
        resposta = self.client.post(URL, dados, format="json")
        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(NotasFiscais.objects.count(), 0)

    def test_valor_do_item_incoerente_retorna_400(self):
        dados = self.payload()
        dados["produtos"][0]["valor_total"] = "11.00"
        resposta = self.client.post(URL, dados, format="json")
        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(NotasFiscais.objects.count(), 0)

    def test_chave_invalida_retorna_400(self):
        dados = self.payload()
        dados["nota"]["chave_acesso"] = "abc"
        resposta = self.client.post(URL, dados, format="json")
        self.assertEqual(resposta.status_code, 400)
        self.assertEqual(NotasFiscais.objects.count(), 0)

    def test_exige_autenticacao(self):
        self.client.force_authenticate(None)
        resposta = self.client.post(URL, self.payload(), format="json")
        self.assertIn(resposta.status_code, (401, 403))
        self.assertEqual(NotasFiscais.objects.count(), 0)

    def test_subcategoria_com_produtos_nao_pode_ser_apagada(self):
        self.client.post(URL, self.payload(), format="json")
        with self.assertRaises(ProtectedError):
            self.mercearia.delete()

    def test_categoria_com_subcategorias_nao_pode_ser_apagada(self):
        with self.assertRaises(ProtectedError):
            self.louca.categoria_fk.delete()
