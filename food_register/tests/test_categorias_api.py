"""Testes do GET /api/categorias/."""
from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from food_register.models import Subcategorias
from food_register.tests.test_categorias import CATEGORIAS

URL = "/api/categorias/"


class CategoriasViewTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            "cat@exemplo.com", "senha123", nome_completo="Teste Categorias"
        )
        self.client.force_authenticate(self.user)

    def test_lista_categorias_com_subcategorias_na_ordem(self):
        resposta = self.client.get(URL)
        self.assertEqual(resposta.status_code, 200)
        dados = resposta.json()
        self.assertEqual([item["categoria"] for item in dados], list(CATEGORIAS))
        for item in dados:
            self.assertEqual(set(item), {"id", "categoria", "subcategorias"})
            self.assertEqual(
                [s["subcategoria"] for s in item["subcategorias"]],
                list(CATEGORIAS[item["categoria"]]),
            )

    def test_ids_das_subcategorias_sao_os_do_banco(self):
        dados = self.client.get(URL).json()
        limpeza = next(item for item in dados if item["categoria"] == "Limpeza")
        louca = next(s for s in limpeza["subcategorias"] if s["subcategoria"] == "Louça")
        sub = Subcategorias.objects.get(id=louca["id"])
        self.assertEqual((sub.subcategoria, sub.categoria_fk_id), ("Louça", limpeza["id"]))

    def test_exige_autenticacao(self):
        self.client.force_authenticate(None)
        self.assertIn(self.client.get(URL).status_code, (401, 403))
