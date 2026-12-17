"""Chamadas ao Gemini (via LangChain, provedor definido em LLM_MODEL).

A chave gratuita do Google AI Studio vem de GOOGLE_API_KEY (.env).
"""
import logging
import os

from django.conf import settings

from .schemas import PlanoChat

logger = logging.getLogger(__name__)


class ErroChatbot(Exception):
    """Falha de infraestrutura do chatbot. ``codigo`` casa com motivoLocal() do app."""

    def __init__(self, codigo: str, detalhe: str = ""):
        super().__init__(detalhe or codigo)
        self.codigo = codigo
        self.detalhe = detalhe


def _chave_configurada() -> bool:
    if not settings.LLM_MODEL.startswith("google_genai:"):
        return True  # outro provedor: ele mesmo reclama se faltar credencial
    return bool(os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY"))


def get_llm():
    if not _chave_configurada():
        raise ErroChatbot("sem_chave", "Defina GOOGLE_API_KEY no .env do backend.")
    from langchain.chat_models import init_chat_model

    return init_chat_model(
        settings.LLM_MODEL,
        temperature=0,
        timeout=settings.CHAT_LLM_TIMEOUT,
        max_retries=1,
    )


def _traduzir(exc: Exception) -> ErroChatbot:
    texto = str(exc)
    baixo = texto.lower()
    if "429" in texto or "resource_exhausted" in baixo or "quota" in baixo:
        return ErroChatbot("cota", "Limite gratuito do Gemini atingido.")
    if "timeout" in baixo or "timed out" in baixo or "deadline" in baixo:
        return ErroChatbot("tempo", "O Gemini demorou demais.")
    if "api key" in baixo or "api_key" in baixo or "permission_denied" in baixo or "401" in texto or "403" in texto:
        return ErroChatbot("sem_chave", "Chave do Gemini inválida ou sem permissão.")
    return ErroChatbot("falha", texto[:200])


def texto_da_mensagem(msg) -> str:
    """Texto de uma AIMessage (content pode ser str ou lista de blocos)."""
    conteudo = getattr(msg, "content", msg)
    if isinstance(conteudo, str):
        return conteudo.strip()
    partes = []
    for bloco in conteudo or []:
        if isinstance(bloco, str):
            partes.append(bloco)
        elif isinstance(bloco, dict) and bloco.get("type") == "text":
            partes.append(bloco.get("text", ""))
    return "".join(partes).strip()


def planejar(mensagens: list) -> PlanoChat:
    try:
        plano = get_llm().with_structured_output(PlanoChat).invoke(mensagens)
    except ErroChatbot:
        raise
    except Exception as exc:
        logger.warning("Falha no planejador: %s", exc)
        raise _traduzir(exc) from exc
    if plano is None:
        raise ErroChatbot("falha", "O Gemini não devolveu um plano válido.")
    return plano


def redigir(mensagens: list) -> str:
    try:
        texto = texto_da_mensagem(get_llm().invoke(mensagens))
    except ErroChatbot:
        raise
    except Exception as exc:
        logger.warning("Falha no redator: %s", exc)
        raise _traduzir(exc) from exc
    if not texto:
        raise ErroChatbot("vazia", "Resposta vazia do Gemini.")
    return texto
