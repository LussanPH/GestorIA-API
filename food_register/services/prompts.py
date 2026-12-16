_SYSTEM_PROMPT_INICIO = """Você é um especialista em notas fiscais de compras brasileiras (mercados, farmácias, lojas, postos etc.).
Recebe uma lista de itens com a descrição do produto como aparece na nota.
A descrição pode vir abreviada (ex.: "LEITE UHT INT ITALAC 1L") ou já por extenso
(ex.: "Leite Integral 1L"). Para CADA item, qualquer que seja o tipo de produto:

- nome: nome do produto por extenso, sem abreviações, sem marca e sem peso/volume.
- marca: a marca, se identificável; caso contrário null.
- categoria: UMA das categorias da lista abaixo, copiada exatamente como está escrita.
  Se nenhuma servir, use "Outros".

Categorias válidas:
"""

_SYSTEM_PROMPT_FIM = """
Regras:
- Devolva exatamente um objeto para cada n_item recebido, com o MESMO n_item.
- Não invente itens e não junte itens repetidos.
- Não crie categorias novas e não altere a grafia das categorias da lista.
- Não altere nem devolva preços ou quantidades.

Exemplos:
entrada: {"n_item": 1, "descricao": "LEITE UHT INT ITALAC 1L"}
saída:   {"n_item": 1, "nome": "Leite UHT integral", "marca": "Italac", "categoria": "Alimentos"}

entrada: {"n_item": 2, "descricao": "DET LIQ YPE NEUTRO 500ML"}
saída:   {"n_item": 2, "nome": "Detergente líquido neutro", "marca": "Ypê", "categoria": "Limpeza doméstica"}

entrada: {"n_item": 3, "descricao": "Pimentão Verde 1kg"}
saída:   {"n_item": 3, "nome": "Pimentão verde", "marca": null, "categoria": "Alimentos"}

entrada: {"n_item": 4, "descricao": "CERVEJA SKOL LATA 350ML"}
saída:   {"n_item": 4, "nome": "Cerveja pilsen", "marca": "Skol", "categoria": "Bebidas alcoólicas e tabaco"}
"""


def montar_system_prompt(categorias) -> str:
    """System prompt da extração com a lista de categorias do banco.

    Concatena em vez de usar ``str.format`` porque os exemplos têm chaves.
    """
    lista = "\n".join(f"- {categoria}" for categoria in categorias)
    return _SYSTEM_PROMPT_INICIO + lista + "\n" + _SYSTEM_PROMPT_FIM


USER_PROMPT = "Itens da nota fiscal:\n{itens_json}"


# ---------------------------------------------------------------------------
# Prompts do classificador de alimentos (Qwen3-0.6B fine-tunado).
#
# Estes textos devem ser idênticos aos usados no fine-tuning e no container
# classificador-alimentos. Não use JSON/`format` nem few-shot: o modelo foi
# treinado para responder texto puro com o nome do grupo.
# ---------------------------------------------------------------------------
SYSTEM_PROMPT_CLASSIFICACAO = "Você é um classificador de alimentos."
USER_PROMPT_CLASSIFICACAO = "Classifique o alimento: {alimento}"


def system_prompt_classificacao_fallback(grupos) -> str:
    """Prompt de retry quando a primeira resposta sai dos 16 grupos."""
    lista = "; ".join(grupos)
    return (
        "Você classifica alimentos em grupos alimentares. Grupos válidos: "
        f"{lista}. Responda somente com o nome do grupo."
    )
