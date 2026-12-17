from django.db import migrations

# Categorias e subcategorias do app, na mesma ordem do frontend
# (frontend/src/data/seed.js), mais "Outros › Outros" para o que não couber em
# nenhuma. A LLM de extração recebe estes nomes no prompt e devolve um par.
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


def criar_categorias(apps, schema_editor):
    Categorias = apps.get_model("food_register", "Categorias")
    Subcategorias = apps.get_model("food_register", "Subcategorias")

    # Uma a uma (não bulk_create) para os ids seguirem a ordem da lista.
    for nome, subs in CATEGORIAS.items():
        categoria = Categorias.objects.create(categoria=nome)
        for sub in subs:
            Subcategorias.objects.create(categoria_fk=categoria, subcategoria=sub)


def apagar_categorias(apps, schema_editor):
    Subcategorias = apps.get_model("food_register", "Subcategorias")
    Categorias = apps.get_model("food_register", "Categorias")
    Subcategorias.objects.all().delete()
    Categorias.objects.all().delete()


class Migration(migrations.Migration):

    dependencies = [
        ("food_register", "0013_subcategorias"),
    ]

    operations = [
        migrations.RunPython(criar_categorias, apagar_categorias),
    ]
