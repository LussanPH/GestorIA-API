"""Testes do POST /api/produtos/extrair/ com a LLM simulada (sem custo, sem rede).

A nota de teste é o XML fictício nº 1 já convertido em JSON.
"""
from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APITestCase

from food_register.models import Categorias, NotasFiscais, ProdutosNotasFiscais
from food_register.services.extracao import ExtracaoError, extrair_produtos
from food_register.services.schemas import ProdutoExtraido

URL = "/api/produtos/extrair/"
ALVO_LLM = "food_register.services.extracao._invocar_llm"

# <numero>1</numero> -> chave_acesso "1"; sem cnpj e metodo_pag (não existem no XML)
NOTA = {
    "chave_acesso": "1",
    "data_compra": "2026-03-23",
    "valor_total": "30.58",
    "itens": [
        {"descricao": "Leite Integral 1L", "un": "2", "valor_unitario": "4.99", "valor_total": "9.98"},
        {"descricao": "Pimentão Verde 1kg", "un": "2", "valor_unitario": "8.90", "valor_total": "17.80"},
        {"descricao": "Caldo de Galinha (6 cubos)", "un": "1", "valor_unitario": "2.80", "valor_total": "2.80"},
    ],
}

RESPOSTA_LLM = [
    ProdutoExtraido(n_item=1, nome="Leite integral", marca=None, categoria="Alimentos"),
    ProdutoExtraido(n_item=2, nome="Pimentão verde", marca=None, categoria="Alimentos"),
    ProdutoExtraido(n_item=3, nome="Caldo de galinha", marca=None, categoria="Alimentos"),
]


def criar_usuario(email="pedro@exemplo.com", nome="Pedro Teste"):
    return get_user_model().objects.create_user(email, "senha123", nome_completo=nome)


def cadastrar_compra(usuario, chave, descricao, nome, marca, categoria, valor_unitario="4.99",
                     data=date(2026, 3, 1)):
    """Grava uma compra anterior do usuário, a fonte do cache por descrição."""
    nota = NotasFiscais.objects.create(chave_acesso=chave, fk_usuario=usuario, data_compra=data,
                                       valor_total=valor_unitario)
    return ProdutosNotasFiscais.objects.create(
        nota_fk=nota, descricao=descricao, nome=nome, marca=marca or "nao_identificada", un="1.000",
        valor_unitario=valor_unitario, valor_total=valor_unitario,
        categoria_fk=Categorias.objects.get(categoria=categoria),
    )


class ExtrairProdutosViewTests(APITestCase):
    def setUp(self):
        self.user = criar_usuario()
        self.client.force_authenticate(self.user)

    @patch(ALVO_LLM, return_value=RESPOSTA_LLM)
    def test_resposta_completa(self, _):
        resp = self.client.post(URL, NOTA, format="json")
        self.assertEqual(resp.status_code, 200)
        cat = Categorias.objects.get(categoria="Alimentos")
        comum = {"marca": None, "categoria_id": cat.id, "categoria": "Alimentos",
                 "origem": "llm", "precisa_revisao": False}
        self.assertEqual(resp.json(), {
            "nota": {"chave_acesso": "1", "data_compra": "2026-03-23", "valor_total": "30.58",
                     "desconto": "0.00", "cnpj": "", "nome_estabelecimento": "", "metodo_pag": ""},
            "produtos": [
                {"n_item": 1, "descricao": "Leite Integral 1L", "nome": "Leite integral",
                 "un": "2.000", "valor_unitario": "4.99", "valor_total": "9.98", **comum},
                {"n_item": 2, "descricao": "Pimentão Verde 1kg", "nome": "Pimentão verde",
                 "un": "2.000", "valor_unitario": "8.90", "valor_total": "17.80", **comum},
                {"n_item": 3, "descricao": "Caldo de Galinha (6 cubos)", "nome": "Caldo de galinha",
                 "un": "1.000", "valor_unitario": "2.80", "valor_total": "2.80", **comum},
            ],
        })

    @patch(ALVO_LLM, return_value=RESPOSTA_LLM)
    def test_llm_recebe_apenas_n_item_e_descricao(self, mock_llm):
        self.client.post(URL, NOTA, format="json")
        self.assertEqual(mock_llm.call_args.args[0], [
            {"n_item": 1, "descricao": "Leite Integral 1L"},
            {"n_item": 2, "descricao": "Pimentão Verde 1kg"},
            {"n_item": 3, "descricao": "Caldo de Galinha (6 cubos)"},
        ])

    @patch(ALVO_LLM, return_value=RESPOSTA_LLM)
    def test_desconto_e_total_liquido_sao_devolvidos_na_nota(self, _):
        # valor_total é líquido: 30,58 dos itens − 1,50 de desconto
        resp = self.client.post(URL, {**NOTA, "desconto": "1.50", "valor_total": "29.08"}, format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["nota"]["desconto"], "1.50")
        self.assertEqual(resp.json()["nota"]["valor_total"], "29.08")

    def test_total_bruto_com_desconto_e_rejeitado(self):
        resp = self.client.post(URL, {**NOTA, "desconto": "1.50"}, format="json")  # total ainda bruto
        self.assertEqual(resp.status_code, 400)
        self.assertIn("valor_total", resp.json())

    def test_desconto_maior_que_a_soma_dos_itens_e_rejeitado(self):
        resp = self.client.post(URL, {**NOTA, "desconto": "99.00", "valor_total": "0.00"}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("desconto", resp.json())

    @patch(ALVO_LLM)
    def test_historico_do_usuario_nao_chama_llm(self, mock_llm):
        cadastrar_compra(self.user, "10", "leite integral 1l", "Leite integral", "Italac", "Alimentos")
        mock_llm.return_value = RESPOSTA_LLM[1:]
        resp = self.client.post(URL, NOTA, format="json")
        self.assertEqual(resp.status_code, 200)
        leite = resp.json()["produtos"][0]
        self.assertEqual((leite["origem"], leite["nome"], leite["marca"], leite["categoria"]),
                         ("historico", "Leite integral", "Italac", "Alimentos"))
        self.assertFalse(leite["precisa_revisao"])
        # a LLM só recebe os itens que não estão no histórico
        self.assertEqual([i["n_item"] for i in mock_llm.call_args.args[0]], [2, 3])

    @patch(ALVO_LLM)
    def test_todos_no_historico_nao_chama_llm(self, mock_llm):
        for k, i in enumerate(NOTA["itens"]):
            cadastrar_compra(self.user, f"2{k}", i["descricao"], f"Produto {k}", None, "Alimentos")
        resp = self.client.post(URL, NOTA, format="json")
        self.assertEqual(resp.status_code, 200)
        mock_llm.assert_not_called()

    @patch(ALVO_LLM, return_value=RESPOSTA_LLM)
    def test_historico_de_outro_usuario_nao_vale(self, mock_llm):
        outro = criar_usuario("outro@ex.com", "Outro")
        cadastrar_compra(outro, "10", "Leite Integral 1L", "Leite do outro", "X", "Alimentos")
        resp = self.client.post(URL, NOTA, format="json")
        self.assertEqual(resp.json()["produtos"][0]["origem"], "llm")
        self.assertEqual(len(mock_llm.call_args.args[0]), 3)

    @patch(ALVO_LLM, return_value=RESPOSTA_LLM[1:])
    def test_preco_diferente_nao_altera_a_compra_antiga(self, _):
        antigo = cadastrar_compra(self.user, "10", "Leite Integral 1L", "Leite integral", None,
                                  "Alimentos", valor_unitario="3.00")
        resp = self.client.post(URL, NOTA, format="json")
        leite = resp.json()["produtos"][0]
        self.assertEqual((leite["origem"], leite["valor_unitario"]), ("historico", "4.99"))
        antigo.refresh_from_db()
        self.assertEqual(str(antigo.valor_unitario), "3.00")
        self.assertEqual(ProdutosNotasFiscais.objects.count(), 1)

    def test_total_incoerente(self):
        resp = self.client.post(URL, {**NOTA, "valor_total": "99.00"}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("valor_total", resp.json())

    def test_item_incoerente(self):
        itens = [dict(NOTA["itens"][0], valor_total="12.00")]
        resp = self.client.post(URL, {**NOTA, "itens": itens, "valor_total": "12.00"}, format="json")
        self.assertEqual(resp.status_code, 400)

    def test_chave_com_letras_e_rejeitada(self):
        resp = self.client.post(URL, {**NOTA, "chave_acesso": "abc"}, format="json")
        self.assertEqual(resp.status_code, 400)

    def test_aceita_chave_real_de_44_digitos_e_cnpj(self):
        with patch(ALVO_LLM, return_value=RESPOSTA_LLM):
            resp = self.client.post(URL, {**NOTA, "chave_acesso": "3" * 44,
                                          "cnpj": "01234567000189", "metodo_pag": "pix",
                                          "nome_estabelecimento": "Supermercado Exemplo"},
                                    format="json")
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp.json()["nota"]["cnpj"], "01234567000189")
        self.assertEqual(resp.json()["nota"]["nome_estabelecimento"], "Supermercado Exemplo")

    def test_nome_estabelecimento_longo_e_rejeitado(self):
        resp = self.client.post(URL, {**NOTA, "nome_estabelecimento": "X" * 61}, format="json")
        self.assertEqual(resp.status_code, 400)
        self.assertIn("nome_estabelecimento", resp.json())

    @patch(ALVO_LLM, return_value=RESPOSTA_LLM)
    def test_chave_ja_cadastrada_nao_chama_llm(self, mock_llm):
        NotasFiscais.objects.create(chave_acesso="1", fk_usuario=criar_usuario("ana@ex.com", "Ana"),
                                    data_compra=date(2026, 3, 23), valor_total="30.58")
        resp = self.client.post(URL, NOTA, format="json")
        self.assertEqual(resp.status_code, 409)
        mock_llm.assert_not_called()

    @patch(ALVO_LLM, side_effect=ExtracaoError("timeout"))
    def test_falha_da_llm_retorna_502(self, _):
        self.assertEqual(self.client.post(URL, NOTA, format="json").status_code, 502)

    def test_exige_autenticacao(self):
        self.client.force_authenticate(None)
        self.assertIn(self.client.post(URL, NOTA, format="json").status_code, (401, 403))


class ExtrairProdutosServiceTests(TestCase):
    def setUp(self):
        self.user = criar_usuario("svc@ex.com", "Svc")

    ITENS = [{"descricao": i["descricao"], "un": i["un"], "valor_unitario": i["valor_unitario"],
              "valor_total": i["valor_total"]} for i in NOTA["itens"]]

    @patch(ALVO_LLM)
    def test_reenvia_apenas_itens_omitidos(self, mock_llm):
        mock_llm.side_effect = [RESPOSTA_LLM[:2], [RESPOSTA_LLM[2]]]
        produtos = extrair_produtos(self.ITENS, self.user)
        self.assertEqual(mock_llm.call_count, 2)
        self.assertEqual(mock_llm.call_args.args[0], [{"n_item": 3, "descricao": "Caldo de Galinha (6 cubos)"}])
        self.assertFalse(any(p["precisa_revisao"] for p in produtos))

    @patch(ALVO_LLM)
    def test_item_omitido_duas_vezes_vai_para_revisao(self, mock_llm):
        mock_llm.side_effect = [RESPOSTA_LLM[:2], []]
        produtos = extrair_produtos(self.ITENS, self.user)
        self.assertTrue(produtos[2]["precisa_revisao"])
        self.assertIsNone(produtos[2]["nome"])

    @patch(ALVO_LLM)
    def test_ignora_inventado_e_corta_tamanho(self, mock_llm):
        mock_llm.return_value = [
            ProdutoExtraido(n_item=1, nome="L" * 150, marca="M" * 80, categoria="Alimentos"),
            RESPOSTA_LLM[1],
            RESPOSTA_LLM[2],
            ProdutoExtraido(n_item=99, nome="Inventado", categoria="Alimentos"),
        ]
        produtos = extrair_produtos(self.ITENS, self.user)
        self.assertEqual([p["n_item"] for p in produtos], [1, 2, 3])
        self.assertEqual((len(produtos[0]["nome"]), len(produtos[0]["marca"])), (100, 50))

    @patch(ALVO_LLM)
    def test_categoria_fora_da_lista_vai_para_revisao(self, mock_llm):
        mock_llm.return_value = [
            ProdutoExtraido(n_item=1, nome="Leite integral", categoria="Laticínios"),
            RESPOSTA_LLM[1],
            ProdutoExtraido(n_item=3, nome="Caldo de galinha", categoria="alimentos"),
        ]
        produtos = extrair_produtos(self.ITENS, self.user)
        self.assertIsNone(produtos[0]["categoria_id"])
        self.assertTrue(produtos[0]["precisa_revisao"])
        # grafia diferente (caixa) ainda casa com a categoria cadastrada
        self.assertEqual(produtos[2]["categoria"], "Alimentos")
        self.assertFalse(produtos[2]["precisa_revisao"])

    @patch(ALVO_LLM, return_value=RESPOSTA_LLM)
    def test_prompt_lista_as_categorias_do_banco(self, mock_llm):
        extrair_produtos(self.ITENS, self.user)
        prompt = mock_llm.call_args.args[1]
        for categoria in Categorias.objects.values_list("categoria", flat=True):
            self.assertIn(f"- {categoria}", prompt)

    @patch(ALVO_LLM)
    def test_descricao_do_historico_ignora_caixa_e_espacos_nas_pontas(self, mock_llm):
        cadastrar_compra(self.user, "10", "  LEITE integral 1l ", "Leite integral", "Italac", "Alimentos")
        mock_llm.return_value = RESPOSTA_LLM[1:]
        produtos = extrair_produtos(self.ITENS, self.user)
        self.assertEqual(produtos[0]["origem"], "historico")

    @patch(ALVO_LLM)
    def test_historico_usa_a_compra_mais_recente(self, mock_llm):
        cadastrar_compra(self.user, "10", "Leite Integral 1L", "Leite velho", None, "Alimentos",
                         data=date(2026, 1, 1))
        cadastrar_compra(self.user, "11", "Leite Integral 1L", "Leite novo", None, "Alimentos",
                         data=date(2026, 2, 1))
        mock_llm.return_value = RESPOSTA_LLM[1:]
        produtos = extrair_produtos(self.ITENS, self.user)
        self.assertEqual(produtos[0]["nome"], "Leite novo")

    @patch(ALVO_LLM)
    def test_marca_padrao_do_historico_vira_nula(self, mock_llm):
        cadastrar_compra(self.user, "10", "Leite Integral 1L", "Leite integral", "nao_identificada",
                         "Alimentos")
        mock_llm.return_value = RESPOSTA_LLM[1:]
        self.assertIsNone(extrair_produtos(self.ITENS, self.user)[0]["marca"])
