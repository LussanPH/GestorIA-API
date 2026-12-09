"""Testes das categorias genéricas semeadas pela migration 0010."""
from django.db import IntegrityError, transaction
from django.test import TestCase

from food_register.models import Categorias

CATEGORIAS = (
    "Alimentos",
    "Bebidas não alcoólicas",
    "Bebidas alcoólicas e tabaco",
    "Restaurante e lanchonete",
    "Higiene e Cuidados Pessoais",
    "Saúde e Farmácia",
    "Limpeza doméstica",
    "Casa e utilidades",
    "Eletrônicos e eletrodomésticos",
    "Vestuário, calçados e acessórios",
    "Pets",
    "Lazer, esporte e cultura",
    "Papelaria e escritório",
    "Ferramentas e construção",
    "Automotivo e combustível",
    "Taxas e serviços",
    "Outros",
)


class CategoriasSeedTests(TestCase):
    def test_seed_cria_as_17_categorias(self):
        self.assertEqual(Categorias.objects.count(), 17)
        self.assertEqual(
            set(Categorias.objects.values_list("categoria", flat=True)),
            set(CATEGORIAS),
        )

    def test_categoria_e_unica(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Categorias.objects.create(categoria="Alimentos")
