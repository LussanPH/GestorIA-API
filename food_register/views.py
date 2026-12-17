from decimal import Decimal

from django.db import IntegrityError, transaction
from django.db.models import Count, Prefetch, Sum
from django.db.models.functions import ExtractMonth, ExtractYear
from django.shortcuts import render
from rest_framework import status
from rest_framework.generics import ListAPIView, RetrieveDestroyAPIView
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Categorias, NotasFiscais, ProdutosNotasFiscais, Subcategorias
from .serializers import (
    CategoriaSerializer,
    ClassificarRequestSerializer,
    ConfirmarNotaSerializer,
    ItemPeriodoSerializer,
    NotaBaseSerializer,
    NotaDetalheSerializer,
    NotaListaSerializer,
    NotaSerializer,
    PeriodoQuerySerializer,
    ProdutoClassificadoSerializer,
    ProdutoExtraidoSerializer,
    ProdutoSalvoSerializer,
)
from .services.classificacao import ClassificacaoError, classificar_produtos
from .services.extracao import ExtracaoError, extrair_produtos

# Create your views here.


class ExtrairProdutosView(APIView):
    """POST /api/produtos/extrair/  (JSON da nota confirmado pelo usuário)

    200: {"nota": {... sem itens}, "produtos": [...]}
    400: JSON inválido ou valores incoerentes
    409: chave de acesso já cadastrada
    502: falha na LLM
    Produtos já cadastrados pelo usuário (mesma descrição) voltam com
    ``origem="historico"``; os demais passam pela LLM (``origem="llm"``).
    Nada é gravado no banco; a gravação acontece em /notas/confirmar/.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        entrada = NotaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        nota = entrada.validated_data

        # chave_acesso é a primary key: não pode se repetir no banco inteiro
        if NotasFiscais.objects.filter(chave_acesso=nota["chave_acesso"]).exists():
            return Response(
                {"detail": "Esta nota fiscal já foi cadastrada."},
                status=status.HTTP_409_CONFLICT,
            )

        try:
            produtos = extrair_produtos(nota["itens"], request.user)
        except ExtracaoError:
            return Response(
                {"detail": "Não foi possível processar os produtos agora. Tente novamente."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        dados_nota = NotaSerializer(nota).data
        dados_nota.pop("itens")  # os itens voltam enriquecidos em "produtos"
        return Response({
            "nota": dados_nota,
            "produtos": ProdutoExtraidoSerializer(produtos, many=True).data,
        })


class ClassificarProdutosView(APIView):
    """POST /api/produtos/classificar/  (DESLIGADO: sem rota em urls.py)

    A classificação agora é feita na própria extração. A view fica no código
    só para o caso de a SLM local voltar a ser usada.

    200: {"produtos": [...], "resumo": {...}}
    400: payload inválido (lista vazia, n_item duplicado, item sem nome)
    502: classificador indisponível
    Nada é gravado no banco; a gravação acontece em /notas/confirmar/.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        entrada = ClassificarRequestSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)

        try:
            resultado = classificar_produtos(entrada.validated_data["produtos"])
        except ClassificacaoError:
            return Response(
                {"detail": "Classificador indisponível. Selecione as categorias manualmente."},
                status=status.HTTP_502_BAD_GATEWAY,
            )

        return Response({
            "produtos": ProdutoClassificadoSerializer(
                resultado["produtos"], many=True
            ).data,
            "resumo": resultado["resumo"],
        })


class CategoriasView(ListAPIView):
    """GET /api/categorias/ — categorias com as subcategorias de cada uma.

    Na ordem de cadastro (a mesma do frontend), com "Outros" por último.
    """
    permission_classes = [IsAuthenticated]
    serializer_class = CategoriaSerializer
    queryset = Categorias.objects.order_by("id").prefetch_related(
        Prefetch("subcategorias", queryset=Subcategorias.objects.order_by("id"))
    )


class ConfirmarNotaView(APIView):
    """POST /api/notas/confirmar/  (nota revisada + categorias escolhidas)

    201: nota e produtos gravados
    400: payload inválido, total incoerente, item sem nome ou subcategoria,
         subcategoria inexistente ou que não pertence ao ``categoria_id``
    409: chave de acesso já cadastrada

    Todos os itens da nota são persistidos. ``nota.valor_total`` é líquido:
    soma dos itens − ``nota.desconto``.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        entrada = ConfirmarNotaSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)

        nota_dados = entrada.validated_data["nota"]
        produtos = entrada.validated_data["produtos"]

        if NotasFiscais.objects.filter(
            chave_acesso=nota_dados["chave_acesso"]
        ).exists():
            return Response(
                {"detail": "Esta nota fiscal já foi cadastrada."},
                status=status.HTTP_409_CONFLICT,
            )

        try:
            with transaction.atomic():
                nota = NotasFiscais.objects.create(
                    fk_usuario=request.user,
                    **nota_dados,
                )
                ProdutosNotasFiscais.objects.bulk_create([
                    ProdutosNotasFiscais(
                        nota_fk=nota,
                        descricao=produto["descricao"],
                        un=produto["un"],
                        valor_unitario=produto["valor_unitario"],
                        valor_total=produto["valor_total"],
                        nome=produto["nome"],
                        marca=(produto.get("marca") or "nao_identificada"),
                        subcategoria_fk_id=produto["subcategoria_id"],
                    )
                    for produto in produtos
                ])
        except IntegrityError:
            return Response(
                {"detail": "Esta nota fiscal já foi cadastrada."},
                status=status.HTTP_409_CONFLICT,
            )

        produtos_salvos = ProdutosNotasFiscais.objects.filter(
            nota_fk=nota
        ).select_related("subcategoria_fk__categoria_fk")
        return Response(
            {
                "nota": NotaBaseSerializer(nota).data,
                "produtos": ProdutoSalvoSerializer(
                    produtos_salvos, many=True
                ).data,
            },
            status=status.HTTP_201_CREATED,
        )


class NotasListView(ListAPIView):
    """GET /api/notas/ — lista as notas do usuário autenticado.

    Aceita ``?inicio=YYYY-MM-DD`` e ``?fim=YYYY-MM-DD``. ``valor_total`` é o
    total com o desconto aplicado; ``total_produtos`` é a soma dos produtos
    (bruto, antes do desconto).
    """
    permission_classes = [IsAuthenticated]
    serializer_class = NotaListaSerializer

    def get_queryset(self):
        parametros = PeriodoQuerySerializer(data=self.request.query_params)
        parametros.is_valid(raise_exception=True)

        queryset = (
            NotasFiscais.objects.filter(fk_usuario=self.request.user)
            .annotate(
                qtd_produtos=Count("produtosnotasfiscais"),
                total_produtos=Sum(
                    "produtosnotasfiscais__valor_total"
                ),
            )
            .order_by("-data_compra")
        )

        inicio = parametros.validated_data.get("inicio")
        fim = parametros.validated_data.get("fim")
        if inicio:
            queryset = queryset.filter(data_compra__gte=inicio)
        if fim:
            queryset = queryset.filter(data_compra__lte=fim)
        return queryset


class ItensPeriodoView(ListAPIView):
    """GET /api/itens/ — itens das notas do usuário, com os dados da nota.

    Aceita ``?inicio=YYYY-MM-DD`` e ``?fim=YYYY-MM-DD`` (pela data da compra).
    Cada item traz data, estabelecimento, pagamento, valores, categoria e
    subcategoria: é a base dos gráficos de Finanças do frontend. Os valores são
    os dos produtos (brutos); o desconto fica na nota.
    """
    permission_classes = [IsAuthenticated]
    serializer_class = ItemPeriodoSerializer

    def get_queryset(self):
        parametros = PeriodoQuerySerializer(data=self.request.query_params)
        parametros.is_valid(raise_exception=True)

        queryset = (
            ProdutosNotasFiscais.objects.filter(nota_fk__fk_usuario=self.request.user)
            .select_related("nota_fk", "subcategoria_fk__categoria_fk")
            .order_by("-nota_fk__data_compra", "nota_fk_id", "id")
        )

        inicio = parametros.validated_data.get("inicio")
        fim = parametros.validated_data.get("fim")
        if inicio:
            queryset = queryset.filter(nota_fk__data_compra__gte=inicio)
        if fim:
            queryset = queryset.filter(nota_fk__data_compra__lte=fim)
        return queryset


class NotaDetailView(RetrieveDestroyAPIView):
    """GET /api/notas/<chave_acesso>/ — detalhe de uma nota do usuário.

    DELETE /api/notas/<chave_acesso>/ — exclui a nota (204). Os produtos saem
    junto (``on_delete=CASCADE``). Nota de outro usuário ou inexistente → 404.
    """
    permission_classes = [IsAuthenticated]
    serializer_class = NotaDetalheSerializer
    lookup_field = "chave_acesso"

    def get_queryset(self):
        return (
            NotasFiscais.objects.filter(fk_usuario=self.request.user)
            .prefetch_related("produtosnotasfiscais_set__subcategoria_fk__categoria_fk")
        )


class DashboardView(APIView):
    """GET /api/dashboard/ — resumo dos gastos.

    Aceita ``?inicio=YYYY-MM-DD`` e ``?fim=YYYY-MM-DD``.

    - ``total_produtos``: soma dos produtos persistidos (bruto, antes do desconto).
    - ``total_descontos``: soma dos descontos dos cupons.
    - ``total_liquido``: soma do ``valor_total`` das notas (com o desconto
      aplicado) = ``total_produtos`` − ``total_descontos``. ``total_cupons`` é o
      mesmo valor.
    - ``por_categoria``: soma dos produtos (bruto): o desconto é do cupom
      inteiro e não é rateado entre as categorias. Cada categoria traz as
      ``subcategorias`` dela com gasto no período, também da maior para a menor.
    - ``por_mes``: por nota, com o desconto aplicado (``total``), mais ``bruto``
      e ``desconto``.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        parametros = PeriodoQuerySerializer(data=request.query_params)
        parametros.is_valid(raise_exception=True)
        inicio = parametros.validated_data.get("inicio")
        fim = parametros.validated_data.get("fim")

        notas = NotasFiscais.objects.filter(fk_usuario=request.user)
        if inicio:
            notas = notas.filter(data_compra__gte=inicio)
        if fim:
            notas = notas.filter(data_compra__lte=fim)

        produtos = ProdutosNotasFiscais.objects.filter(nota_fk__in=notas)
        total_produtos = (
            produtos.aggregate(total=Sum("valor_total"))["total"]
            or Decimal("0")
        )
        totais_notas = notas.aggregate(
            liquido=Sum("valor_total"), descontos=Sum("desconto")
        )
        total_liquido = totais_notas["liquido"] or Decimal("0")
        total_descontos = totais_notas["descontos"] or Decimal("0")

        por_subcategoria = (
            produtos.values(
                "subcategoria_fk_id",
                "subcategoria_fk__subcategoria",
                "subcategoria_fk__categoria_fk_id",
                "subcategoria_fk__categoria_fk__categoria",
            )
            .annotate(
                total=Sum("valor_total"),
                quantidade=Count("id"),
            )
            .order_by("-total", "subcategoria_fk_id")
        )
        por_categoria: dict[int, dict] = {}
        for item in por_subcategoria:
            categoria = por_categoria.setdefault(
                item["subcategoria_fk__categoria_fk_id"],
                {
                    "categoria_id": item["subcategoria_fk__categoria_fk_id"],
                    "categoria": item["subcategoria_fk__categoria_fk__categoria"],
                    "total": Decimal("0"),
                    "quantidade": 0,
                    "subcategorias": [],
                },
            )
            categoria["total"] += item["total"]
            categoria["quantidade"] += item["quantidade"]
            categoria["subcategorias"].append({
                "subcategoria_id": item["subcategoria_fk_id"],
                "subcategoria": item["subcategoria_fk__subcategoria"],
                "total": f"{item['total']:.2f}",
                "quantidade": item["quantidade"],
            })
        por_mes = (
            notas.annotate(
                ano=ExtractYear("data_compra"),
                mes=ExtractMonth("data_compra"),
            )
            .values("ano", "mes")
            .annotate(total=Sum("valor_total"), desconto=Sum("desconto"))
            .order_by("ano", "mes")
        )

        return Response({
            "periodo": {
                "inicio": inicio.isoformat() if inicio else None,
                "fim": fim.isoformat() if fim else None,
            },
            "total_produtos": f"{total_produtos:.2f}",
            "total_descontos": f"{total_descontos:.2f}",
            "total_liquido": f"{total_liquido:.2f}",
            "total_cupons": f"{total_liquido:.2f}",
            "qtd_notas": notas.count(),
            "qtd_produtos": produtos.count(),
            "por_categoria": [
                {**item, "total": f"{item['total']:.2f}"}
                for item in sorted(
                    por_categoria.values(),
                    key=lambda c: (-c["total"], c["categoria_id"]),
                )
            ],
            "por_mes": [
                {
                    "mes": f"{item['ano']:04d}-{item['mes']:02d}",
                    "total": f"{item['total']:.2f}",
                    "desconto": f"{item['desconto']:.2f}",
                    "bruto": f"{item['total'] + item['desconto']:.2f}",
                }
                for item in por_mes
            ],
        })
