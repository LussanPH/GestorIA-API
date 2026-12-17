"""Filtro de escopo barato (sem LLM), portado de src/lib/chat.js (foraDoEscopo)."""
import re
import unicodedata

DOMINIO = re.compile(
    r"gast|compr|mercad|supermerc|nota|preco|custo|custa|barat|caro|paguei|valor|categor|aliment|"
    r"produt|item|itens|econom|relatorio|resumo|total|dinheiro|reais|orcamento|despesa|consumo|"
    r"poupar|meta|limpeza|higiene|pet\b|bebe|fralda|racao|sabao|detergente|farmacia|saude|"
    r"papelaria|automotiv|carro"
)
FORA = re.compile(
    r"piada|futebol|politic|eleic|receita de|como (fazer|preparar|cozinhar)|programa(r|cao)|codigo|"
    r"clima|previsao do tempo|filme|serie|musica|cancao|poema|poesia|redacao|traduz|horoscopo|"
    r"namor|jogo|noticia|capital d|quem (ganhou|descobriu|inventou)"
)


def normalizar(texto: str) -> str:
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFKD", texto or "") if not unicodedata.combining(c)
    )
    return " ".join(sem_acento.lower().split())


def fora_do_escopo(pergunta: str) -> bool:
    n = normalizar(pergunta)
    return bool(FORA.search(n)) and not DOMINIO.search(n)
