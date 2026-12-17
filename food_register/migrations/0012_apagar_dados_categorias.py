from django.db import migrations

# As categorias passam a ter subcategorias, e o produto passa a apontar para a
# subcategoria. Os produtos antigos dependem das categorias antigas (dados de
# teste, descartados a pedido do usuário). Fica numa migration separada da
# mudança de schema para o Postgres não reclamar de "pending trigger events".


def apagar_dados(apps, schema_editor):
    ProdutosNotasFiscais = apps.get_model("food_register", "ProdutosNotasFiscais")
    NotasFiscais = apps.get_model("food_register", "NotasFiscais")
    Categorias = apps.get_model("food_register", "Categorias")

    ProdutosNotasFiscais.objects.all().delete()
    NotasFiscais.objects.all().delete()
    Categorias.objects.all().delete()


def reverse(apps, schema_editor):
    # Não há como restaurar os dados apagados.
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("food_register", "0011_valor_total_liquido"),
    ]

    operations = [
        migrations.RunPython(apagar_dados, reverse),
    ]
