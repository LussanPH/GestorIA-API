"""Esquema que o LLM enxerga e escopo por usuário.

O LLM nunca consulta as tabelas reais. Ele escreve SQL sobre "tabelas virtuais"
(nomes do diagrama relacional) que são CTEs já filtradas pelo usuário logado,
montadas aqui por ``prefixo_escopo``. Assim o isolamento entre usuários não
depende do que o modelo escreve.

    notas_fiscais        <- NotasFiscais              (só as do usuário)
    produtos_nota_fiscal <- ProdutosNotasFiscais      (só as do usuário)
    categorias           <- Categorias
    subcategorias        <- Subcategorias             (só se o backend tiver)

O esquema se adapta aos models do backend: o diagrama relacional traz
Subcategorias (produto -> subcategoria -> categoria), enquanto versões mais
antigas ligam o produto direto à categoria. As colunas são descobertas pelos
models, então as duas versões funcionam sem mudar o código.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

from django.apps import apps
from django.conf import settings
from django.core.exceptions import FieldDoesNotExist
from django.db import connection
from django.db.models import Count, Max, Min

from food_register.models import Categorias, NotasFiscais, ProdutosNotasFiscais


def _modelo_subcategorias():
    """Model Subcategorias, se existir e estiver ligado a Categorias e aos produtos."""
    try:
        sub = apps.get_model("food_register", "Subcategorias")
        sub._meta.get_field("subcategoria")
        sub._meta.get_field("categoria_fk")
        ProdutosNotasFiscais._meta.get_field("subcategoria_fk")
        return sub
    except (LookupError, FieldDoesNotExist):
        return None


def _col(modelo, campo):
    """Nome da coluna de um campo do model, ou None se o campo não existe."""
    try:
        return modelo._meta.get_field(campo).column
    except FieldDoesNotExist:
        return None


def tabelas_virtuais() -> frozenset:
    base = {"notas_fiscais", "produtos_nota_fiscal", "categorias"}
    if _modelo_subcategorias() is not None:
        base.add("subcategorias")
    return frozenset(base)


def descricao_esquema() -> str:
    """Descrição colocada no prompt do planejador (segue as regras do CLAUDE.md:
    valor_total da nota é líquido; o desconto é do cupom e não é rateado por item)."""
    tem_sub = _modelo_subcategorias() is not None
    tem_cat_prod = _col(ProdutosNotasFiscais, "categoria_fk") is not None
    nome_marca = _col(ProdutosNotasFiscais, "nome") and _col(ProdutosNotasFiscais, "marca")

    produtos = [
        "  id                   bigint    PK",
        "  nota_fk_id           text      FK -> notas_fiscais.chave_acesso",
        "  descricao            text      texto bruto do item na nota",
    ]
    if nome_marca:
        produtos += [
            "  nome                 text      nome do produto por extenso",
            "  marca                text      'nao_identificada' quando desconhecida",
        ]
    produtos += [
        "  un                   numeric   quantidade comprada",
        "  valor_unitario       numeric   preço por unidade",
        "  valor_total          numeric   valor BRUTO do item (un * valor_unitario)",
    ]
    if tem_cat_prod:
        produtos.append("  categoria_fk_id      bigint    FK -> categorias.id")
    if tem_sub:
        produtos.append("  subcategoria_fk_id   bigint    FK -> subcategorias.id")

    blocos = [
        "Banco PostgreSQL (já filtrado para o usuário atual; NÃO filtre por usuário). Tabelas:",
        "",
        "notas_fiscais  -- uma linha por nota/cupom fiscal",
        "  chave_acesso         text      PK",
        "  data_compra          date",
        "  valor_total          numeric   total LÍQUIDO da nota (soma dos itens - desconto)",
        "  desconto             numeric   desconto do cupom inteiro",
        "  cnpj                 text",
        "  nome_estabelecimento text      nome do mercado/loja",
        "  metodo_pag           text      forma de pagamento",
        "",
        "produtos_nota_fiscal  -- uma linha por item comprado",
        *produtos,
        "",
        "categorias",
        "  id                   bigint    PK",
        "  categoria            text      nome da categoria",
    ]
    if tem_sub:
        blocos += [
            "",
            "subcategorias",
            "  id                   bigint    PK",
            "  subcategoria         text      nome da subcategoria",
            "  categoria_fk_id      bigint    FK -> categorias.id",
        ]
    ligacao = (
        "Categoria de um item: produtos_nota_fiscal.subcategoria_fk_id -> subcategorias.id -> "
        "subcategorias.categoria_fk_id -> categorias.id."
        if tem_sub
        else "Categoria de um item: produtos_nota_fiscal.categoria_fk_id -> categorias.id."
    )
    blocos += [
        "",
        "Regras de negócio:",
        "- Gasto total / por mercado / por mês / por dia: SUM(notas_fiscais.valor_total) (líquido).",
        "- Gasto por categoria"
        + (", subcategoria" if tem_sub else "")
        + " ou produto: SUM(produtos_nota_fiscal.valor_total) (bruto; o desconto não é rateado por item).",
        f"- {ligacao}",
        "- Comparar preços entre mercados: AVG(valor_unitario) do mesmo produto em notas_fiscais.nome_estabelecimento diferentes.",
        "- Valores monetários estão em reais.",
    ]
    return "\n".join(blocos) + "\n"


def prefixo_escopo(usuario_id: int) -> str:
    """CTEs que expõem só os dados do usuário, com os nomes das tabelas virtuais."""
    q = connection.ops.quote_name
    uid = int(usuario_id)  # int(): nunca interpola texto vindo de fora
    t_nota = q(NotasFiscais._meta.db_table)
    t_prod = q(ProdutosNotasFiscais._meta.db_table)
    t_cat = q(Categorias._meta.db_table)
    c_user = q(_col(NotasFiscais, "fk_usuario"))

    # colunas de produtos: as obrigatórias e as que o backend tiver
    campos = [("id", "id"), ("nota_fk_id", "nota_fk"), ("descricao", "descricao"), ("nome", "nome"),
              ("marca", "marca"), ("un", "un"), ("valor_unitario", "valor_unitario"),
              ("valor_total", "valor_total"), ("categoria_fk_id", "categoria_fk"),
              ("subcategoria_fk_id", "subcategoria_fk")]
    sel = ", ".join(
        f"p.{q(col)} AS {alias}" for alias, campo in campos if (col := _col(ProdutosNotasFiscais, campo))
    )
    chave_nota = q(NotasFiscais._meta.pk.column)

    ctes = [
        "notas_fiscais AS (SELECT chave_acesso, data_compra, valor_total, desconto, cnpj, "
        f"nome_estabelecimento, metodo_pag FROM {t_nota} WHERE {c_user} = {uid})",
        f"produtos_nota_fiscal AS (SELECT {sel} FROM {t_prod} p "
        f"INNER JOIN {t_nota} n ON n.{chave_nota} = p.{q(_col(ProdutosNotasFiscais, 'nota_fk'))} "
        f"WHERE n.{c_user} = {uid})",
        f"categorias AS (SELECT {q(Categorias._meta.pk.column)} AS id, {q(_col(Categorias, 'categoria'))} AS categoria FROM {t_cat})",
    ]
    sub = _modelo_subcategorias()
    if sub is not None:
        ctes.append(
            f"subcategorias AS (SELECT {q(sub._meta.pk.column)} AS id, {q(_col(sub, 'subcategoria'))} AS subcategoria, "
            f"{q(_col(sub, 'categoria_fk'))} AS categoria_fk_id FROM {q(sub._meta.db_table)})"
        )
    return "WITH " + ", ".join(ctes) + " "


def hoje():
    return datetime.now(ZoneInfo(settings.CHAT_TIMEZONE)).date()


def contexto_usuario(usuario) -> dict:
    """Metadados baratos (sem valores de gasto) que ajudam o LLM a escrever o SQL.

    Parte "R" do RAG: o planejador recebe o que existe nos dados do usuário
    (período coberto, mercados, categorias e subcategorias reais) para casar nomes e datas.
    """
    notas = NotasFiscais.objects.filter(fk_usuario=usuario)
    agg = notas.aggregate(n=Count("pk"), primeira=Min("data_compra"), ultima=Max("data_compra"))
    mercados = list(
        notas.exclude(nome_estabelecimento="")
        .order_by("nome_estabelecimento")
        .values_list("nome_estabelecimento", flat=True)
        .distinct()[:25]
    )
    categorias = list(Categorias.objects.order_by("categoria").values_list("categoria", flat=True))
    ctx = {
        "hoje": hoje().isoformat(),
        "usuario": (getattr(usuario, "nome_completo", "") or "").split(" ")[0],
        "qtd_notas": agg["n"],
        "primeira_compra": agg["primeira"].isoformat() if agg["primeira"] else None,
        "ultima_compra": agg["ultima"].isoformat() if agg["ultima"] else None,
        "mercados": mercados,
        "categorias": categorias,
    }
    sub = _modelo_subcategorias()
    if sub is not None:
        por_cat: dict = {}
        for c, s in sub.objects.order_by("categoria_fk__categoria", "subcategoria").values_list(
            "categoria_fk__categoria", "subcategoria"
        ):
            por_cat.setdefault(c, []).append(s)
        ctx["subcategorias_por_categoria"] = por_cat
    return ctx
