"""Schema Pydantic da saída da LLM de extração.

A LLM recebe apenas {n_item, descricao} e devolve estes campos.
Valores (un, valor_unitario, valor_total) NUNCA passam pela LLM.
Os nomes "nome" e "marca" são os mesmos de ProdutosNotasFiscais; "categoria"
é o texto de uma linha de Categorias.
"""
from pydantic import BaseModel, Field


class ProdutoExtraido(BaseModel):
    n_item: int = Field(description="Mesmo n_item recebido na entrada, sem alterar.")
    nome: str | None = Field(
        default=None,
        description=(
            "Nome do produto por extenso, sem abreviações, sem marca e sem "
            "peso/volume."
        ),
    )
    marca: str | None = Field(
        default=None,
        description="Marca do produto, se identificável. Null se não houver.",
    )
    categoria: str | None = Field(
        default=None,
        description=(
            "Exatamente um dos nomes da lista de categorias do prompt, "
            "sem alterar a grafia."
        ),
    )


class RespostaExtracao(BaseModel):
    produtos: list[ProdutoExtraido]
