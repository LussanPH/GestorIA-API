from django.db import migrations

# O app passou a cobrir qualquer produto: as 16 categorias de alimentos saem e
# entram categorias de gasto genéricas. A LLM de extração recebe estes nomes no
# prompt e devolve um deles.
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


def trocar_categorias(apps, schema_editor):
    ProdutosNotasFiscais = apps.get_model("food_register", "ProdutosNotasFiscais")
    NotasFiscais = apps.get_model("food_register", "NotasFiscais")
    Categorias = apps.get_model("food_register", "Categorias")

    # Os produtos antigos dependem das categorias antigas (dados de teste,
    # descartados a pedido do usuário).
    ProdutosNotasFiscais.objects.all().delete()
    NotasFiscais.objects.all().delete()
    Categorias.objects.all().delete()
    Categorias.objects.bulk_create([Categorias(categoria=nome) for nome in CATEGORIAS])


def reverse(apps, schema_editor):
    # Não há como restaurar os dados apagados.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("food_register", "0009_desconto_descricao_categorias"),
    ]

    operations = [
        migrations.RunPython(trocar_categorias, reverse),
    ]
