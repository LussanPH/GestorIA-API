"""Testes das categorias e subcategorias semeadas pela migration 0014."""
from django.db import IntegrityError, transaction
from django.test import TestCase

from food_register.models import Categorias, Subcategorias

# Mesma lista e ordem do frontend (frontend/src/data/seed.js), mais "Outros".
CATEGORIAS = {
    "Alimentos e bebidas": (
        "Mercearia", "Laticínios", "Carnes", "Hortifruti", "Padaria",
        "Congelados", "Bebidas",
    ),
    "Limpeza": (
        "Lava-roupas", "Louça", "Desinfetantes", "Banheiro",
        "Cozinha e superfícies", "Utensílios de limpeza",
    ),
    "Higiene e beleza": (
        "Higiene pessoal", "Papel higiênico", "Cabelos", "Saúde bucal",
        "Desodorantes", "Barbear", "Cuidados com a pele", "Unhas e maquiagem",
    ),
    "Casa e utilidades": (
        "Pilhas", "Lâmpadas", "Descartáveis", "Utensílios de cozinha",
        "Utilidades domésticas", "Inseticidas e repelentes",
    ),
    "Pet": ("Ração", "Petiscos", "Higiene pet", "Acessórios pet"),
    "Bebê": (
        "Fraldas", "Lenços e cuidados", "Alimentação infantil",
        "Acessórios do bebê",
    ),
    "Farmácia e saúde": (
        "Primeiros socorros", "Antissépticos e álcool",
        "Vitaminas e suplementos", "Proteção solar e repelente",
    ),
    "Papelaria": ("Material escolar", "Escritório e embalagens"),
    "Automotivo": (
        "Limpeza automotiva", "Óleos e fluidos", "Acessórios automotivos",
    ),
    "Outros": ("Outros",),
}


def subcategoria(categoria: str, sub: str) -> Subcategorias:
    """Subcategoria semeada, pelo par de nomes."""
    return Subcategorias.objects.select_related("categoria_fk").get(
        categoria_fk__categoria=categoria, subcategoria=sub
    )


class CategoriasSeedTests(TestCase):
    def test_seed_cria_10_categorias_na_ordem(self):
        self.assertEqual(
            list(Categorias.objects.order_by("id").values_list("categoria", flat=True)),
            list(CATEGORIAS),
        )

    def test_seed_cria_45_subcategorias_em_cada_categoria(self):
        self.assertEqual(Subcategorias.objects.count(), 45)  # 44 da lista + "Outros"
        for categoria, subs in CATEGORIAS.items():
            self.assertEqual(
                list(
                    Subcategorias.objects.filter(categoria_fk__categoria=categoria)
                    .order_by("id")
                    .values_list("subcategoria", flat=True)
                ),
                list(subs),
                categoria,
            )

    def test_outros_existe(self):
        self.assertEqual(subcategoria("Outros", "Outros").categoria_fk.categoria, "Outros")

    def test_categoria_e_unica(self):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Categorias.objects.create(categoria="Limpeza")

    def test_subcategoria_e_unica_na_categoria(self):
        limpeza = Categorias.objects.get(categoria="Limpeza")
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Subcategorias.objects.create(categoria_fk=limpeza, subcategoria="Louça")

    def test_mesmo_nome_de_subcategoria_em_outra_categoria(self):
        pet = Categorias.objects.get(categoria="Pet")
        Subcategorias.objects.create(categoria_fk=pet, subcategoria="Louça")
        self.assertEqual(Subcategorias.objects.filter(subcategoria="Louça").count(), 2)
