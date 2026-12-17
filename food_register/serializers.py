from decimal import Decimal

from django.conf import settings
from django.db.models import Sum
from djoser.serializers import UserCreateSerializer
from django.contrib.auth import get_user_model
from rest_framework import serializers

from .models import Categorias, NotasFiscais, ProdutosNotasFiscais, Subcategorias


User = get_user_model()

class CustomUserCreateSerializer(UserCreateSerializer):
    class Meta(UserCreateSerializer.Meta):
        model = User

        fields = ('id', 'email', 'password', 'nome_completo')


# Serializers do POST /api/produtos/extrair/.
#
# Os nomes seguem os campos de NotasFiscais e ProdutosNotasFiscais.
# Não são ModelSerializers: nesta etapa nada é gravado no banco.
#
# Correspondência com o XML fictício:
#   <numero>          -> chave_acesso
#   <data>            -> data_compra
#   <total>           -> valor_total   (líquido: soma dos itens − desconto)
#   <item>/<produto>  -> descricao   (texto bruto; a LLM gera "nome" e "marca")
#   <quantidade>      -> un
#   <valor_unitario>  -> valor_unitario
#   <valor_total>     -> valor_total

TOLERANCIA = Decimal("0.01")  # arredondamento de centavos


def _erros_do_total(nota, soma):
    """Erros de coerência entre o total da nota, o desconto e a soma dos itens.

    ``valor_total`` é líquido: soma dos itens − desconto. O desconto não pode
    passar da soma dos itens (o total não fica negativo).
    """
    desconto = nota["desconto"]
    if desconto > soma + TOLERANCIA:
        return {
            "desconto": f"O desconto ({desconto}) não pode ser maior que a soma dos itens ({soma})."
        }
    esperado = soma - desconto
    if abs(esperado - nota["valor_total"]) > TOLERANCIA:
        return {
            "valor_total": (
                f"O total da nota ({nota['valor_total']}) deve ser a soma dos itens ({soma}) "
                f"menos o desconto ({desconto}) = {esperado}."
            )
        }
    return None


class ItemNotaSerializer(serializers.Serializer):
    descricao = serializers.CharField(max_length=255)
    un = serializers.DecimalField(max_digits=10, decimal_places=3, min_value=Decimal("0.001"))
    valor_unitario = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0"))
    valor_total = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0"))

    def validate(self, item):
        esperado = item["un"] * item["valor_unitario"]
        if abs(esperado - item["valor_total"]) > TOLERANCIA:
            raise serializers.ValidationError(
                f"'{item['descricao']}': un × valor_unitario = {esperado:.2f}, "
                f"mas valor_total é {item['valor_total']}."
            )
        return item


class NotaBaseSerializer(serializers.Serializer):
    chave_acesso = serializers.RegexField(
        r"^\d{1,44}$", max_length=44,
        error_messages={"invalid": "A chave de acesso deve conter apenas dígitos (até 44)."},
    )
    data_compra = serializers.DateField()
    # Total líquido: soma dos itens − desconto.
    valor_total = serializers.DecimalField(max_digits=10, decimal_places=2, min_value=Decimal("0"))
    # Desconto do cupom (a nota inteira, não um item).
    desconto = serializers.DecimalField(
        max_digits=10, decimal_places=2, min_value=Decimal("0"), required=False, default=Decimal("0")
    )
    # O XML fictício não traz CNPJ nem método de pagamento.
    # CNPJ: 12 posições alfanuméricas + 2 dígitos verificadores (aceita o CNPJ numérico atual).
    cnpj = serializers.RegexField(r"^[0-9]{12}\d{2}$", required=False, allow_blank=True, default="")
    nome_estabelecimento = serializers.CharField(max_length=60, required=False, allow_blank=True, default="")
    metodo_pag = serializers.CharField(max_length=20, required=False, allow_blank=True, default="")


class NotaSerializer(NotaBaseSerializer):
    itens = ItemNotaSerializer(many=True, allow_empty=False)

    def validate(self, nota):
        soma = sum(i["valor_total"] for i in nota["itens"])
        erros = _erros_do_total(nota, soma)
        if erros:
            raise serializers.ValidationError(erros)
        return nota


class ProdutoExtraidoSerializer(serializers.Serializer):
    n_item = serializers.IntegerField()
    descricao = serializers.CharField()
    nome = serializers.CharField(allow_null=True)
    marca = serializers.CharField(allow_null=True)
    categoria_id = serializers.IntegerField(allow_null=True)
    categoria = serializers.CharField(allow_null=True)
    subcategoria_id = serializers.IntegerField(allow_null=True)
    subcategoria = serializers.CharField(allow_null=True)
    # "historico" = reaproveitado de uma compra anterior; "llm" = extraído agora.
    origem = serializers.CharField()
    precisa_revisao = serializers.BooleanField()
    un = serializers.DecimalField(max_digits=10, decimal_places=3)
    valor_unitario = serializers.DecimalField(max_digits=10, decimal_places=2)
    valor_total = serializers.DecimalField(max_digits=10, decimal_places=2)


# Serializers do POST /api/produtos/classificar/.
# O classificador recebe apenas o necessário para classificar; valores
# (un, valor_unitario, valor_total) não passam pelo modelo.

class ProdutoClassificarSerializer(serializers.Serializer):
    n_item = serializers.IntegerField(min_value=1)
    nome = serializers.CharField(max_length=100, allow_null=True, required=False)
    descricao = serializers.CharField(
        max_length=255, allow_blank=True, required=False, default=""
    )
    alimenticio = serializers.BooleanField()

    def validate(self, item):
        if item["alimenticio"] and not (
            (item.get("nome") or "").strip()
            or (item.get("descricao") or "").strip()
        ):
            raise serializers.ValidationError(
                "Item alimentício precisa de 'nome' ou 'descricao'."
            )
        return item


class ClassificarRequestSerializer(serializers.Serializer):
    produtos = ProdutoClassificarSerializer(many=True, allow_empty=False)

    def validate_produtos(self, produtos):
        if len(produtos) > settings.CLASSIFICADOR_MAX_ITENS:
            raise serializers.ValidationError(
                f"No máximo {settings.CLASSIFICADOR_MAX_ITENS} itens por requisição."
            )
        n_itens = [produto["n_item"] for produto in produtos]
        if len(n_itens) != len(set(n_itens)):
            raise serializers.ValidationError(
                "Cada 'n_item' deve aparecer uma única vez."
            )
        return produtos


class ProdutoClassificadoSerializer(serializers.Serializer):
    n_item = serializers.IntegerField()
    grupo = serializers.CharField(allow_null=True)
    categoria_id = serializers.IntegerField(allow_null=True)
    categoria = serializers.CharField(allow_null=True)
    precisa_revisao = serializers.BooleanField()
    motivo = serializers.CharField(allow_null=True)


# Serializers do GET /api/categorias/ e do POST /api/notas/confirmar/.

class SubcategoriaSerializer(serializers.ModelSerializer):
    class Meta:
        model = Subcategorias
        fields = ("id", "subcategoria")


class CategoriaSerializer(serializers.ModelSerializer):
    subcategorias = SubcategoriaSerializer(many=True, read_only=True)

    class Meta:
        model = Categorias
        fields = ("id", "categoria", "subcategorias")


class ProdutoConfirmacaoSerializer(serializers.Serializer):
    n_item = serializers.IntegerField(min_value=1)
    descricao = serializers.CharField(max_length=255)
    nome = serializers.CharField(
        max_length=100, allow_blank=True, allow_null=True, required=False, default=""
    )
    marca = serializers.CharField(
        max_length=50, allow_blank=True, allow_null=True, required=False, default=""
    )
    un = serializers.DecimalField(
        max_digits=10, decimal_places=3, min_value=Decimal("0.001")
    )
    valor_unitario = serializers.DecimalField(
        max_digits=10, decimal_places=2, min_value=Decimal("0")
    )
    valor_total = serializers.DecimalField(
        max_digits=10, decimal_places=2, min_value=Decimal("0")
    )
    subcategoria_id = serializers.IntegerField(
        allow_null=True, required=False, default=None
    )
    # Opcional: a categoria vem da subcategoria. Se vier, tem que bater com ela.
    categoria_id = serializers.IntegerField(
        allow_null=True, required=False, default=None
    )

    def validate(self, item):
        esperado = item["un"] * item["valor_unitario"]
        if abs(esperado - item["valor_total"]) > TOLERANCIA:
            raise serializers.ValidationError(
                f"'{item['descricao']}': un × valor_unitario = {esperado:.2f}, "
                f"mas valor_total é {item['valor_total']}."
            )
        if not (item.get("nome") or "").strip():
            raise serializers.ValidationError("Todo item precisa de 'nome'.")
        if item.get("subcategoria_id") is None:
            raise serializers.ValidationError("Todo item precisa de 'subcategoria_id'.")
        return item


class ConfirmarNotaSerializer(serializers.Serializer):
    nota = NotaBaseSerializer()
    produtos = ProdutoConfirmacaoSerializer(many=True, allow_empty=False)

    def validate(self, dados):
        nota = dados["nota"]
        produtos = dados["produtos"]

        n_itens = [produto["n_item"] for produto in produtos]
        if len(n_itens) != len(set(n_itens)):
            raise serializers.ValidationError(
                {"produtos": "Cada 'n_item' deve aparecer uma única vez."}
            )

        soma = sum(produto["valor_total"] for produto in produtos)
        erros = _erros_do_total(nota, soma)
        if erros:
            raise serializers.ValidationError({"nota": erros})

        subcategoria_ids = {p["subcategoria_id"] for p in produtos}
        categoria_da_sub = dict(
            Subcategorias.objects.filter(id__in=subcategoria_ids).values_list(
                "id", "categoria_fk_id"
            )
        )
        faltando = subcategoria_ids - set(categoria_da_sub)
        if faltando:
            raise serializers.ValidationError({
                "produtos": f"Subcategorias inexistentes: {sorted(faltando)}."
            })

        divergentes = sorted(
            p["n_item"] for p in produtos
            if p.get("categoria_id") is not None
            and p["categoria_id"] != categoria_da_sub[p["subcategoria_id"]]
        )
        if divergentes:
            raise serializers.ValidationError({
                "produtos": (
                    "A subcategoria não pertence à categoria informada "
                    f"(n_item {divergentes})."
                )
            })

        return dados


class ProdutoSalvoSerializer(serializers.ModelSerializer):
    # A categoria do produto é a da subcategoria. Quem usa este serializer deve
    # fazer select_related/prefetch de "subcategoria_fk__categoria_fk".
    categoria_id = serializers.IntegerField(source="subcategoria_fk.categoria_fk_id")
    categoria = serializers.CharField(source="subcategoria_fk.categoria_fk.categoria")
    subcategoria_id = serializers.IntegerField(source="subcategoria_fk_id")
    subcategoria = serializers.CharField(source="subcategoria_fk.subcategoria")

    class Meta:
        model = ProdutosNotasFiscais
        fields = (
            "id",
            "descricao",
            "nome",
            "marca",
            "un",
            "valor_unitario",
            "valor_total",
            "categoria_id",
            "categoria",
            "subcategoria_id",
            "subcategoria",
        )


class ItemPeriodoSerializer(ProdutoSalvoSerializer):
    """Item de GET /api/itens/: o produto com os dados da nota dele, achatado.

    O frontend monta os gráficos de Finanças a partir destes itens.
    """
    chave_acesso = serializers.CharField(source="nota_fk.chave_acesso")
    data_compra = serializers.DateField(source="nota_fk.data_compra")
    cnpj = serializers.CharField(source="nota_fk.cnpj")
    nome_estabelecimento = serializers.CharField(source="nota_fk.nome_estabelecimento")
    metodo_pag = serializers.CharField(source="nota_fk.metodo_pag")

    class Meta(ProdutoSalvoSerializer.Meta):
        fields = (
            "id",
            "chave_acesso",
            "data_compra",
            "cnpj",
            "nome_estabelecimento",
            "metodo_pag",
        ) + ProdutoSalvoSerializer.Meta.fields[1:]


# Serializers da listagem de notas e do dashboard.

class PeriodoQuerySerializer(serializers.Serializer):
    inicio = serializers.DateField(required=False)
    fim = serializers.DateField(required=False)

    def validate(self, dados):
        if (
            dados.get("inicio")
            and dados.get("fim")
            and dados["inicio"] > dados["fim"]
        ):
            raise serializers.ValidationError(
                "'inicio' deve ser anterior ou igual a 'fim'."
            )
        return dados


class NotaListaSerializer(serializers.ModelSerializer):
    qtd_produtos = serializers.SerializerMethodField()
    total_produtos = serializers.SerializerMethodField()

    class Meta:
        model = NotasFiscais
        fields = (
            "chave_acesso",
            "data_compra",
            "valor_total",
            "desconto",
            "cnpj",
            "nome_estabelecimento",
            "metodo_pag",
            "qtd_produtos",
            "total_produtos",
        )

    def get_qtd_produtos(self, obj):
        qtd = getattr(obj, "qtd_produtos", None)
        if qtd is None:
            qtd = obj.produtosnotasfiscais_set.count()
        return qtd

    def get_total_produtos(self, obj):
        total = getattr(obj, "total_produtos", None)
        if total is None:
            total = obj.produtosnotasfiscais_set.aggregate(
                total=Sum("valor_total")
            )["total"]
        return f"{(total or 0):.2f}"


class NotaDetalheSerializer(serializers.ModelSerializer):
    produtos = ProdutoSalvoSerializer(
        many=True, source="produtosnotasfiscais_set"
    )
    qtd_produtos = serializers.SerializerMethodField()
    total_produtos = serializers.SerializerMethodField()

    class Meta:
        model = NotasFiscais
        fields = (
            "chave_acesso",
            "data_compra",
            "valor_total",
            "desconto",
            "cnpj",
            "nome_estabelecimento",
            "metodo_pag",
            "qtd_produtos",
            "total_produtos",
            "produtos",
        )

    def get_qtd_produtos(self, obj):
        return obj.produtosnotasfiscais_set.count()

    def get_total_produtos(self, obj):
        total = obj.produtosnotasfiscais_set.aggregate(
            total=Sum("valor_total")
        )["total"]
        return f"{(total or 0):.2f}"
