"""Saída estruturada do planejador (validada com Pydantic)."""
from typing import Literal

from pydantic import BaseModel, Field


class ConsultaSQL(BaseModel):
    objetivo: str = Field(description="Em uma frase, o que esta consulta responde.")
    sql: str = Field(description="Um único SELECT PostgreSQL sobre as tabelas do esquema.")


class PlanoChat(BaseModel):
    tipo: Literal["consulta", "conversa", "fora_do_escopo", "esclarecer"] = Field(
        description=(
            "consulta: precisa de dados das notas; conversa: cumprimento, agradecimento "
            "ou 'quem é você'; fora_do_escopo: assunto que não é compras/gastos; "
            "esclarecer: falta informação essencial para consultar."
        )
    )
    resposta: str | None = Field(
        default=None,
        description="Texto final para tipo conversa ou esclarecer. Null nos demais.",
    )
    consultas: list[ConsultaSQL] = Field(
        default_factory=list,
        description="De 1 a 4 consultas independentes quando tipo=consulta; vazio nos demais.",
    )
