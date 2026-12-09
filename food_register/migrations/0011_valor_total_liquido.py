from django.db import migrations
from django.db.models import F

# "valor_total" da nota passou a ser líquido (soma dos itens − desconto). Notas
# já gravadas com desconto tinham o total bruto: abate o desconto delas.
# Notas sem desconto não mudam.


def abater_desconto(apps, schema_editor):
    NotasFiscais = apps.get_model("food_register", "NotasFiscais")
    NotasFiscais.objects.filter(desconto__gt=0).update(
        valor_total=F("valor_total") - F("desconto")
    )


def devolver_desconto(apps, schema_editor):
    NotasFiscais = apps.get_model("food_register", "NotasFiscais")
    NotasFiscais.objects.filter(desconto__gt=0).update(
        valor_total=F("valor_total") + F("desconto")
    )


class Migration(migrations.Migration):

    dependencies = [
        ("food_register", "0010_categorias_genericas"),
    ]

    operations = [
        migrations.RunPython(abater_desconto, devolver_desconto),
    ]
