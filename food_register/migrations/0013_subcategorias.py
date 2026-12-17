import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("food_register", "0012_apagar_dados_categorias"),
    ]

    operations = [
        migrations.CreateModel(
            name="Subcategorias",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("subcategoria", models.CharField(max_length=50)),
                (
                    "categoria_fk",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="subcategorias",
                        to="food_register.categorias",
                    ),
                ),
            ],
            options={
                "constraints": [
                    models.UniqueConstraint(
                        fields=("categoria_fk", "subcategoria"),
                        name="subcategoria_unica_na_categoria",
                    )
                ],
            },
        ),
        migrations.RemoveField(
            model_name="produtosnotasfiscais",
            name="categoria_fk",
        ),
        # A tabela de produtos está vazia (0012), então a coluna nasce NOT NULL.
        migrations.AddField(
            model_name="produtosnotasfiscais",
            name="subcategoria_fk",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT,
                to="food_register.subcategorias",
            ),
            preserve_default=False,
        ),
    ]
