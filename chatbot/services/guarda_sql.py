"""Validação do SQL gerado pelo LLM.

O texto do modelo NUNCA é executado como veio: ele é interpretado (sqlglot),
validado pela árvore sintática e regenerado a partir dela. O que roda é
exatamente o que foi validado, então truques como ``; DROP ...`` ou comentários
não passam. Camadas seguintes (executor): CTEs com escopo de usuário,
transação somente leitura, timeout e limite de linhas.
"""
import sqlglot
from sqlglot import exp

from .esquema import tabelas_virtuais

MAX_CHARS = 4000

# Funções que o sqlglot não reconhece (viram exp.Anonymous) só passam se
# estiverem aqui. Funções comuns (SUM, AVG, ROUND, COALESCE, DATE_TRUNC,
# EXTRACT, TO_CHAR...) já são tipadas e inofensivas. Perigosas como
# pg_read_file, set_config, dblink e lo_import caem em Anonymous e são barradas.
FUNCOES_ANONIMAS_PERMITIDAS = frozenset({
    "date_part", "initcap", "btrim", "greatest", "least", "div", "mod",
    "trunc", "to_char", "nullif", "age", "string_agg", "mode",
})

# Nós que nunca podem aparecer (DML, DDL, comandos). Cobre também CTEs que
# modificam dados (WITH x AS (DELETE ... RETURNING *)).
_PROIBIDOS = tuple(
    getattr(exp, nome)
    for nome in (
        "Insert", "Update", "Delete", "Merge", "Drop", "Create", "Alter",
        "AlterTable", "Command", "TruncateTable", "Copy", "Set", "Use",
        "Into", "Lock", "Grant", "Transaction", "Commit", "Rollback",
        "Analyze", "Describe", "Pragma", "Kill", "Execute",
    )
    if hasattr(exp, nome)
)


class SQLInvalido(Exception):
    """O SQL do modelo não passou na validação (a mensagem vai de volta ao LLM)."""


def validar_sql(sql: str) -> str:
    """Devolve o SQL regenerado e seguro, ou levanta ``SQLInvalido``."""
    if not sql or not sql.strip():
        raise SQLInvalido("SQL vazio.")
    if len(sql) > MAX_CHARS:
        raise SQLInvalido("SQL grande demais; simplifique a consulta.")

    try:
        arvores = [a for a in sqlglot.parse(sql, dialect="postgres") if a is not None]
    except sqlglot.errors.SqlglotError as exc:
        raise SQLInvalido(f"SQL com erro de sintaxe: {str(exc).splitlines()[0][:200]}")
    if len(arvores) != 1:
        raise SQLInvalido("Envie uma única instrução SELECT, sem ponto e vírgula extra.")

    arvore = arvores[0]
    if not isinstance(arvore, exp.Query):
        raise SQLInvalido("Só é permitido SELECT.")

    for no in arvore.walk():
        if isinstance(no, _PROIBIDOS):
            raise SQLInvalido(f"Comando não permitido: {type(no).__name__}. Só SELECT.")
        if isinstance(no, exp.Select) and (no.args.get("into") or no.args.get("locks")):
            raise SQLInvalido("SELECT INTO e FOR UPDATE não são permitidos.")

    permitidas = tabelas_virtuais()
    ctes = set()
    for cte in arvore.find_all(exp.CTE):
        nome = cte.alias_or_name.lower()
        if nome in permitidas:
            raise SQLInvalido(f"Não use '{nome}' como nome de CTE.")
        ctes.add(nome)

    for tabela in arvore.find_all(exp.Table):
        if isinstance(tabela.this, exp.Func):  # função de tabela: FROM generate_series(...)
            if not isinstance(tabela.this, exp.GenerateSeries):
                raise SQLInvalido("Função de tabela não permitida (só generate_series).")
            continue
        if tabela.args.get("db") or tabela.args.get("catalog"):
            raise SQLInvalido("Não use esquema.tabela; use apenas as tabelas do esquema informado.")
        nome = tabela.name.lower()
        if nome not in permitidas and nome not in ctes:
            raise SQLInvalido(
                f"Tabela '{tabela.name}' não existe. Use só: {', '.join(sorted(permitidas))}."
            )

    for func in arvore.find_all(exp.Anonymous):
        if func.name.lower() not in FUNCOES_ANONIMAS_PERMITIDAS:
            raise SQLInvalido(f"Função '{func.name}' não permitida.")

    return arvore.sql(dialect="postgres")
