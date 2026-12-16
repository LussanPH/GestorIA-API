"""Testes do GET /api/categorias/."""
from django.contrib.auth import get_user_model
from rest_framework.test import APITestCase

from food_register.tests.test_categorias import CATEGORIAS

URL = "/api/categorias/"


class CategoriasViewTests(APITestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            "cat@exemplo.com", "senha123", nome_completo="Teste Categorias"
        )
        self.client.force_authenticate(self.user)

    def test_lista_as_17_categorias(self):
        resposta = self.client.get(URL)
        self.assertEqual(resposta.status_code, 200)
        dados = resposta.json()
        self.assertEqual(len(dados), 17)
        self.assertEqual({item["categoria"] for item in dados}, set(CATEGORIAS))
        self.assertEqual(set(dados[0]), {"id", "categoria"})

    def test_exige_autenticacao(self):
        self.client.force_authenticate(None)
        self.assertIn(self.client.get(URL).status_code, (401, 403))
