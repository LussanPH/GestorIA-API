"""Execução do SQL do LLM com isolamento por usuário."""
import datetime
import logging
from dataclasses import dataclass, field
from decimal import Decimal

from django.conf import settings
from django.db import DatabaseError, connection, transaction

from .esquema import prefixo_escopo
from .guarda_sql import SQLInvalido, validar_sql

logger = logging.getLogger(__name__)


class ErroConsulta(Exception):
    """A consulta falhou (validação ou banco). A mensagem pode voltar ao LLM."""


@dataclass
class ResultadoConsulta:
    colunas: list[str]
    linhas: list[list] = field(default_factory=list)
    truncado: bool = False


def _valor(v):
    if isinstance(v, Decimal):
        return float(round(v, 4))
    if isinstance(v, (datetime.date, datetime.datetime)):
        return v.isoformat()
    return v


def executar_consulta(sql: str, usuario) -> ResultadoConsulta:
    try:
        sql_ok = validar_sql(sql)
    except SQLInvalido as exc:
        raise ErroConsulta(str(exc)) from exc

    limite = settings.CHAT_MAX_LINHAS
    consulta = (
        f"{prefixo_escopo(usuario.pk)}"
        f"SELECT * FROM ({sql_ok}) AS resultado LIMIT {int(limite) + 1}"
    )
    logger.info("chat sql usuario=%s sql=%s", usuario.pk, sql_ok)

    try:
        with transaction.atomic():
            with connection.cursor() as cur:
                if connection.vendor == "postgresql":
                    cur.execute("SET LOCAL transaction_read_only = on")
                    cur.execute(f"SET LOCAL statement_timeout = {int(settings.CHAT_SQL_TIMEOUT_MS)}")
                cur.execute(consulta)
                colunas = [d[0] for d in cur.description]
                linhas = cur.fetchmany(int(limite) + 1)
    except DatabaseError as exc:
        # só a primeira linha: sem eco do SQL completo nem de detalhes internos
        raise ErroConsulta(f"Erro do banco: {str(exc).splitlines()[0][:200]}") from exc

    truncado = len(linhas) > limite
    return ResultadoConsulta(
        colunas=colunas,
        linhas=[[_valor(v) for v in linha] for linha in linhas[:limite]],
        truncado=truncado,
    )
