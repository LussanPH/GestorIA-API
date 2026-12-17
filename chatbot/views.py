import logging

from django.conf import settings
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from .serializers import ChatRequestSerializer, TituloRequestSerializer
from .services import pipeline
from .services.llm import ErroChatbot

logger = logging.getLogger(__name__)

STATUS_POR_CODIGO = {
    "sem_chave": status.HTTP_503_SERVICE_UNAVAILABLE,
    "cota": status.HTTP_429_TOO_MANY_REQUESTS,
    "tempo": status.HTTP_504_GATEWAY_TIMEOUT,
}


def _erro(exc: ErroChatbot) -> Response:
    # "erro" usa os mesmos códigos de motivoLocal() no app (sem_chave, cota, tempo...)
    return Response(
        {"erro": exc.codigo, "detalhe": exc.detalhe},
        status=STATUS_POR_CODIGO.get(exc.codigo, status.HTTP_502_BAD_GATEWAY),
    )


class ChatView(APIView):
    """POST /api/chat/  {"pergunta": "...", "historico": [{"role": "user|assistant", "text": "..."}]}

    200: {"resposta": "...", "tipo": "consulta|conversa|fora_do_escopo|esclarecer|erro_consulta"}
         (com DEBUG=True também traz "consultas": SQL executado, para depuração)
    400: payload inválido · 401: sem JWT · 429: cota do Gemini ou limite de uso
    502/503/504: falha, chave ausente/inválida ou tempo esgotado no Gemini
    Só lê dados do usuário autenticado.
    """
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "chat"

    def post(self, request):
        entrada = ChatRequestSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        dados = entrada.validated_data
        try:
            r = pipeline.responder(request.user, dados["pergunta"], dados["historico"])
        except ErroChatbot as exc:
            return _erro(exc)
        corpo = {"resposta": r.resposta, "tipo": r.tipo}
        if settings.DEBUG:
            corpo["consultas"] = r.consultas
        return Response(corpo)


class TituloView(APIView):
    """POST /api/chat/titulo/  {"pergunta": "..."} → {"titulo": "..." | null}"""
    permission_classes = [IsAuthenticated]
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "chat"

    def post(self, request):
        entrada = TituloRequestSerializer(data=request.data)
        entrada.is_valid(raise_exception=True)
        try:
            titulo = pipeline.gerar_titulo(entrada.validated_data["pergunta"])
        except ErroChatbot as exc:
            return _erro(exc)
        return Response({"titulo": titulo})
