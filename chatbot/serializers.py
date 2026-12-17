from rest_framework import serializers


class MensagemSerializer(serializers.Serializer):
    role = serializers.ChoiceField(choices=["user", "assistant"])
    text = serializers.CharField(max_length=4000, allow_blank=True)


class ChatRequestSerializer(serializers.Serializer):
    pergunta = serializers.CharField(max_length=500, trim_whitespace=True)
    # mensagens anteriores da conversa (sem a pergunta atual)
    historico = MensagemSerializer(many=True, required=False, default=list, max_length=50)


class TituloRequestSerializer(serializers.Serializer):
    pergunta = serializers.CharField(max_length=500, trim_whitespace=True)
