"""Pipeline RAG sobre SQL do chatbot.

pergunta ─► filtro de escopo ─► contexto do usuário ─► planejador (Gemini) ─► SQL
        ─► guarda + execução com escopo de usuário ─► (erro? volta ao planejador)
        ─► redator (Gemini) com as linhas recuperadas ─► resposta
"""
import json
import logging
from dataclasses import dataclass, field

from django.conf import settings

from . import llm
from .esquema import contexto_usuario
from .escopo import fora_do_escopo
from .executor import ErroConsulta, ResultadoConsulta, executar_consulta
from .prompts import AJUDA, REDATOR, RESPOSTA_FORA, planejador

logger = logging.getLogger(__name__)

HISTORICO_MAX = 12          # mensagens anteriores usadas como memória
HISTORICO_REDATOR = 4       # mensagens repassadas ao redator
CHARS_MENSAGEM = 800
CHARS_RESULTADO = 6000
MAX_CONSULTAS = 4


@dataclass
class RespostaChat:
    resposta: str
    tipo: str
    consultas: list[dict] = field(default_factory=list)


def _mensagens_historico(historico: list[dict]) -> list[tuple[str, str]]:
    papel = {"user": "human", "assistant": "ai"}
    recentes = [m for m in historico if m.get("text")][-HISTORICO_MAX:]
    return [(papel[m["role"]], m["text"][:CHARS_MENSAGEM]) for m in recentes]


def _contexto_texto(ctx: dict) -> str:
    return "Contexto do usuário (metadados, não são resultados):\n" + json.dumps(ctx, ensure_ascii=False)


def _formatar_resultado(i: int, objetivo: str, res: ResultadoConsulta | None, erro: str | None) -> str:
    if erro or res is None:
        return f'<resultado consulta="{i}" objetivo="{objetivo}" status="erro"/>'
    corpo = "\n".join(json.dumps(l, ensure_ascii=False) for l in res.linhas)
    if len(corpo) > CHARS_RESULTADO:
        corpo, truncado = corpo[:CHARS_RESULTADO] + "\n…", True
    else:
        truncado = res.truncado
    vazio = ' status="vazio"' if not res.linhas else ""
    return (
        f'<resultado consulta="{i}" objetivo="{objetivo}" linhas="{len(res.linhas)}" '
        f'truncado="{str(truncado).lower()}"{vazio}>\n'
        f"colunas: {json.dumps(res.colunas, ensure_ascii=False)}\n{corpo}\n</resultado>"
    )


def _executar_plano(plano, usuario):
    """Executa as consultas do plano. Devolve (execucoes, erros)."""
    execucoes, erros = [], []
    for i, c in enumerate(plano.consultas[:MAX_CONSULTAS], start=1):
        try:
            res = executar_consulta(c.sql, usuario)
            execucoes.append((i, c, res, None))
        except ErroConsulta as exc:
            erros.append(f"consulta {i} ({c.objetivo}): {exc}")
            execucoes.append((i, c, None, str(exc)))
    return execucoes, erros


def responder(usuario, pergunta: str, historico: list[dict] | None = None) -> RespostaChat:
    pergunta = (pergunta or "").strip()
    historico = historico or []
    if not pergunta:
        return RespostaChat(AJUDA, "conversa")
    if fora_do_escopo(pergunta):  # sem gastar cota do Gemini
        return RespostaChat(RESPOSTA_FORA, "fora_do_escopo")

    ctx = contexto_usuario(usuario)
    mensagens = [
        ("system", planejador()),
        ("system", _contexto_texto(ctx)),
        *_mensagens_historico(historico),
        ("human", pergunta),
    ]

    execucoes, erros, plano = [], [], None
    for tentativa in range(1, settings.CHAT_MAX_TENTATIVAS + 1):
        plano = llm.planejar(mensagens)
        if plano.tipo == "fora_do_escopo":
            return RespostaChat(RESPOSTA_FORA, "fora_do_escopo")
        if plano.tipo in ("conversa", "esclarecer") or not plano.consultas:
            texto = (plano.resposta or "").strip() or AJUDA
            return RespostaChat(texto, plano.tipo if plano.tipo != "consulta" else "esclarecer")

        execucoes, erros = _executar_plano(plano, usuario)
        if not erros:
            break
        logger.info("chat: tentativa %d com erros SQL: %s", tentativa, erros)
        mensagens += [
            ("ai", plano.model_dump_json()),
            ("human", "Algumas consultas falharam:\n" + "\n".join(erros)
             + "\nCorrija e devolva o plano completo de novo."),
        ]

    if all(res is None for _, _, res, _ in execucoes):
        return RespostaChat(
            "Não consegui consultar seus dados para responder isso agora. Tente reformular a pergunta.",
            "erro_consulta",
        )

    blocos = "\n".join(_formatar_resultado(i, c.objetivo, res, err) for i, c, res, err in execucoes)
    redator = [
        ("system", REDATOR),
        ("system", _contexto_texto(ctx)),
        *_mensagens_historico(historico)[-HISTORICO_REDATOR:],
        ("human", f"Pergunta do usuário: {pergunta}\n\nResultados recuperados:\n{blocos}"),
    ]
    texto = llm.redigir(redator)
    return RespostaChat(
        texto,
        "consulta",
        [
            {"objetivo": c.objetivo, "sql": c.sql, "linhas": len(res.linhas) if res else None, "erro": err}
            for _, c, res, err in execucoes
        ],
    )


def gerar_titulo(pergunta: str) -> str | None:
    from .prompts import TITULO

    texto = llm.redigir([("system", TITULO), ("human", pergunta[:300])])
    titulo = texto.replace('"', "").replace("*", "").replace("#", "").strip().splitlines()[0].strip(" .")
    return titulo[:48] or None
