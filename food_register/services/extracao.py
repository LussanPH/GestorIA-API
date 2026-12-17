"""Serviço de extração de produtos.

Fluxo:
1. Recebe os itens da nota (com valores) e numera cada um com n_item (1, 2, 3...).
2. Procura no histórico do usuário (ProdutosNotasFiscais das notas dele) itens
   com a mesma descrição. Quem for encontrado reaproveita nome, marca e
   subcategoria (e com ela a categoria) do banco e não passa pela LLM. Nada é
   gravado nem atualizado.
3. Envia à LLM somente {n_item, descricao} dos demais, em lotes. A LLM devolve
   nome, marca, categoria e subcategoria (um par cadastrado em
   Categorias/Subcategorias, listado no prompt).
4. Valida a saída: todo n_item enviado precisa voltar, uma única vez.
5. Itens que faltarem são reenviados uma vez; se ainda faltarem,
   voltam marcados com precisa_revisao=True para o usuário preencher.
6. Junta a saída aos valores originais pelo n_item.
"""
import json
import logging
import unicodedata
from collections import defaultdict

from django.db.models.functions import Lower, Trim

from ..models import Categorias, ProdutosNotasFiscais, Subcategorias
from .prompts import USER_PROMPT, montar_system_prompt
from geladeira_virtual.settings import LLM_MODEL
from .schemas import ProdutoExtraido, RespostaExtracao

logger = logging.getLogger(__name__)

MAX_NOME, MAX_MARCA = 100, 50
MARCA_PADRAO = "nao_identificada"

TAMANHO_LOTE = 30

ORIGEM_HISTORICO = "historico"
ORIGEM_LLM = "llm"


class ExtracaoError(Exception):
    """Falha ao se comunicar com a LLM."""


def get_llm():
    from langchain.chat_models import init_chat_model

    modelo = init_chat_model(LLM_MODEL, temperature=0)
    return modelo.with_structured_output(RespostaExtracao)


def _chave_descricao(texto: str | None) -> str:
    """Chave de comparação da descrição: minúscula e com espaços únicos."""
    return " ".join((texto or "").lower().split())


def _chave_categoria(texto: str | None) -> str:
    """Chave de comparação de categoria e subcategoria: sem acento, minúscula,
    espaços únicos."""
    decomposto = unicodedata.normalize("NFKD", texto or "")
    sem_acento = "".join(c for c in decomposto if not unicodedata.combining(c))
    return " ".join(sem_acento.casefold().split())


class _Catalogo:
    """Categorias e subcategorias do banco, para o prompt e para validar a LLM."""

    def __init__(self, subcategorias: list[Subcategorias]):
        self.por_par: dict[tuple[str, str], Subcategorias] = {}
        self.categorias: dict[str, Categorias] = {}
        self.lista: dict[str, list[str]] = {}
        por_nome: dict[str, list[Subcategorias]] = defaultdict(list)
        for sub in subcategorias:
            categoria = sub.categoria_fk
            chave_cat = _chave_categoria(categoria.categoria)
            chave_sub = _chave_categoria(sub.subcategoria)
            self.por_par[(chave_cat, chave_sub)] = sub
            self.categorias[chave_cat] = categoria
            self.lista.setdefault(categoria.categoria, []).append(sub.subcategoria)
            por_nome[chave_sub].append(sub)
        # Subcategoria cujo nome só existe numa categoria: identifica o par sozinha.
        self.sub_unica = {k: v[0] for k, v in por_nome.items() if len(v) == 1}

    def pares_do_prompt(self):
        return self.lista.items()

    def resolver(
        self, categoria: str | None, subcategoria: str | None
    ) -> tuple[Categorias | None, Subcategorias | None]:
        """Par devolvido pela LLM -> (categoria, subcategoria) do banco.

        1. Par exato (sem acento e caixa).
        2. Subcategoria com nome único na lista, mesmo com a categoria errada.
        3. Só a categoria, se for válida (subcategoria fica None).
        """
        chave_cat = _chave_categoria(categoria)
        chave_sub = _chave_categoria(subcategoria)
        sub = self.por_par.get((chave_cat, chave_sub)) or self.sub_unica.get(chave_sub)
        if sub is not None:
            return sub.categoria_fk, sub
        return self.categorias.get(chave_cat), None


def _campos_categoria(categoria: Categorias | None, sub: Subcategorias | None) -> dict:
    return {
        "categoria_id": categoria.id if categoria else None,
        "categoria": categoria.categoria if categoria else None,
        "subcategoria_id": sub.id if sub else None,
        "subcategoria": sub.subcategoria if sub else None,
    }


def _buscar_historico(itens: list[dict], usuario) -> dict[str, ProdutosNotasFiscais]:
    """Produtos já cadastrados pelo usuário, por descrição normalizada.

    Só olha notas do próprio usuário. Se a mesma descrição aparece mais de uma
    vez, vale a compra mais recente.
    """
    chaves = {_chave_descricao(i["descricao"]) for i in itens} - {""}
    if usuario is None or not chaves:
        return {}

    candidatos = (
        ProdutosNotasFiscais.objects.filter(nota_fk__fk_usuario=usuario)
        .annotate(descricao_baixa=Lower(Trim("descricao")))
        .filter(descricao_baixa__in=chaves | {i["descricao"].lower().strip() for i in itens})
        .select_related("subcategoria_fk__categoria_fk")
        .order_by("-nota_fk__data_compra", "-id")
    )
    encontrados: dict[str, ProdutosNotasFiscais] = {}
    for produto in candidatos:
        encontrados.setdefault(_chave_descricao(produto.descricao), produto)
    return {chave: p for chave, p in encontrados.items() if chave in chaves}


def _invocar_llm(entrada: list[dict], system_prompt: str) -> list[ProdutoExtraido]:
    mensagens = [
        ("system", system_prompt),
        ("human", USER_PROMPT.format(itens_json=json.dumps(entrada, ensure_ascii=False))),
    ]
    try:
        resposta: RespostaExtracao = get_llm().invoke(mensagens)
    except Exception as exc:  # erro de rede, de parsing ou de validação do schema
        raise ExtracaoError(f"Falha na chamada à LLM: {exc}") from exc
    return resposta.produtos


def _extrair_lote(itens: list[dict], system_prompt: str) -> dict[int, ProdutoExtraido]:
    esperados = {i["n_item"] for i in itens}
    resultado: dict[int, ProdutoExtraido] = {}

    pendentes = itens
    for tentativa in range(2):
        # só n_item e descrição saem do backend; valores ficam aqui
        entrada = [{"n_item": i["n_item"], "descricao": i["descricao"]} for i in pendentes]
        for p in _invocar_llm(entrada, system_prompt):
            # descarta n_item inventado ou duplicado
            if p.n_item in esperados and p.n_item not in resultado:
                resultado[p.n_item] = p
        pendentes = [i for i in itens if i["n_item"] not in resultado]
        if not pendentes:
            break
        logger.warning(
            "LLM omitiu itens %s (tentativa %d)",
            [i["n_item"] for i in pendentes], tentativa + 1,
        )
    return resultado


def _produto_do_historico(item: dict, antigo: ProdutosNotasFiscais) -> dict:
    marca = antigo.marca
    sub = antigo.subcategoria_fk
    return {
        **item,  # valores vêm da nota atual, nunca do produto antigo
        "nome": antigo.nome,
        "marca": None if not marca or marca == MARCA_PADRAO else marca,
        **_campos_categoria(sub.categoria_fk, sub),
        "precisa_revisao": False,
        "origem": ORIGEM_HISTORICO,
    }


def _produto_da_llm(item: dict, llm: ProdutoExtraido | None, catalogo: _Catalogo) -> dict:
    if llm is None:
        # LLM falhou duas vezes nesse item: usuário preenche na tela de revisão
        return {**item, "nome": None, "marca": None, **_campos_categoria(None, None),
                "precisa_revisao": True, "origem": ORIGEM_LLM}

    nome = llm.nome.strip()[:MAX_NOME] if llm.nome else None
    marca = llm.marca.strip()[:MAX_MARCA] if llm.marca else None
    categoria, sub = catalogo.resolver(llm.categoria, llm.subcategoria)
    return {
        **item,
        "nome": nome or None,
        "marca": marca or None,
        **_campos_categoria(categoria, sub),
        # subcategoria fora da lista ou nome vazio: o usuário confere na revisão
        "precisa_revisao": not nome or sub is None,
        "origem": ORIGEM_LLM,
    }


def extrair_produtos(itens: list[dict], usuario=None) -> list[dict]:
    numerados = [{"n_item": n, **item} for n, item in enumerate(itens, start=1)]

    historico = _buscar_historico(numerados, usuario)
    por_item: dict[int, dict] = {}
    faltantes = []
    for item in numerados:
        antigo = historico.get(_chave_descricao(item["descricao"]))
        if antigo is not None:
            por_item[item["n_item"]] = _produto_do_historico(item, antigo)
        else:
            faltantes.append(item)

    if faltantes:
        subcategorias = list(
            Subcategorias.objects.select_related("categoria_fk")
            .order_by("categoria_fk_id", "id")
        )
        if not subcategorias:
            raise ExtracaoError("Nenhuma subcategoria cadastrada. Rode as migrations.")
        catalogo = _Catalogo(subcategorias)
        system_prompt = montar_system_prompt(catalogo.pares_do_prompt())

        extraidos: dict[int, ProdutoExtraido] = {}
        for inicio in range(0, len(faltantes), TAMANHO_LOTE):
            extraidos.update(
                _extrair_lote(faltantes[inicio:inicio + TAMANHO_LOTE], system_prompt)
            )
        for item in faltantes:
            por_item[item["n_item"]] = _produto_da_llm(item, extraidos.get(item["n_item"]), catalogo)

    return [por_item[item["n_item"]] for item in numerados]
