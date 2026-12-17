"""Testes do POST /api/produtos/extrair/ com a LLM simulada (sem custo, sem rede).

A nota de teste é o XML fictício nº 1 já convertido em JSON.
"""
from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APITestCase

from food_register.models import NotasFiscais, ProdutosNotasFiscais, Subcategorias
from food_register.services.extracao import ExtracaoError, extrair_produtos
from food_register.services.schemas import ProdutoExtraido
from food_register.tests.test_categorias import CATEGORIAS, subcategoria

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

ALIMENTOS = "Alimentos e bebidas"
LATICINIOS = (ALIMENTOS, "Laticínios")

RESPOSTA_LLM = [
    ProdutoExtraido(n_item=1, nome="Leite integral", marca=None,
                    categoria=ALIMENTOS, subcategoria="Laticínios"),
    ProdutoExtraido(n_item=2, nome="Pimentão verde", marca=None,
                    categoria=ALIMENTOS, subcategoria="Hortifruti"),
    ProdutoExtraido(n_item=3, nome="Caldo de galinha", marca=None,
                    categoria=ALIMENTOS, subcategoria="Mercearia"),
]


def campos_categoria(categoria, sub):
    s = subcategoria(categoria, sub)
    return {"categoria_id": s.categoria_fk_id, "categoria": categoria,
            "subcategoria_id": s.id, "subcategoria": sub}


def criar_usuario(email="pedro@exemplo.com", nome="Pedro Teste"):
    return get_user_model().objects.create_user(email, "senha123", nome_completo=nome)


def cadastrar_compra(usuario, chave, descricao, nome, marca, par=LATICINIOS, valor_unitario="4.99",
                     data=date(2026, 3, 1)):
    """Grava uma compra anterior do usuário, a fonte do cache por descrição."""
    nota = NotasFiscais.objects.create(chave_acesso=chave, fk_usuario=usuario, data_compra=data,
                                       valor_total=valor_unitario)
    return ProdutosNotasFiscais.objects.create(
        nota_fk=nota, descricao=descricao, nome=nome, marca=marca or "nao_identificada", un="1.000",
        valor_unitario=valor_unitario, valor_total=valor_unitario,
        subcategoria_fk=subcategoria(*par),
    )


class ExtrairProdutosViewTests(APITestCase):
    def setUp(self):
        self.user = criar_usuario()
        self.client.force_authenticate(self.user)

    @patch(ALVO_LLM, return_value=RESPOSTA_LLM)
    def test_resposta_completa(self, _):
        resp = self.client.post(URL, NOTA, format="json")
        self.assertEqual(resp.status_code, 200)
        comum = {"marca": None, "origem": "llm", "precisa_revisao": False}
        self.assertEqual(resp.json(), {
            "nota": {"chave_acesso": "1", "data_compra": "2026-03-23", "valor_total": "30.58",
                     "desconto": "0.00", "cnpj": "", "nome_estabelecimento": "", "metodo_pag": ""},
            "produtos": [
                {"n_item": 1, "descricao": "Leite Integral 1L", "nome": "Leite integral",
                 "un": "2.000", "valor_unitario": "4.99", "valor_total": "9.98", **comum,
                 **campos_categoria(ALIMENTOS, "Laticínios")},
                {"n_item": 2, "descricao": "Pimentão Verde 1kg", "nome": "Pimentão verde",
                 "un": "2.000", "valor_unitario": "8.90", "valor_total": "17.80", **comum,
                 **campos_categoria(ALIMENTOS, "Hortifruti")},
                {"n_item": 3, "descricao": "Caldo de Galinha (6 cubos)", "nome": "Caldo de galinha",
                 "un": "1.000", "valor_unitario": "2.80", "valor_total": "2.80", **comum,
                 **campos_categoria(ALIMENTOS, "Mercearia")},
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
        cadastrar_compra(self.user, "10", "leite integral 1l", "Leite integral", "Italac")
        mock_llm.return_value = RESPOSTA_LLM[1:]
        resp = self.client.post(URL, NOTA, format="json")
        self.assertEqual(resp.status_code, 200)
        leite = resp.json()["produtos"][0]
        self.assertEqual((leite["origem"], leite["nome"], leite["marca"]),
                         ("historico", "Leite integral", "Italac"))
        self.assertEqual({k: leite[k] for k in ("categoria_id", "categoria", "subcategoria_id", "subcategoria")},
                         campos_categoria(*LATICINIOS))
        self.assertFalse(leite["precisa_revisao"])
        # a LLM só recebe os itens que não estão no histórico
        self.assertEqual([i["n_item"] for i in mock_llm.call_args.args[0]], [2, 3])

    @patch(ALVO_LLM)
    def test_todos_no_historico_nao_chama_llm(self, mock_llm):
        for k, i in enumerate(NOTA["itens"]):
            cadastrar_compra(self.user, f"2{k}", i["descricao"], f"Produto {k}", None)
        resp = self.client.post(URL, NOTA, format="json")
        self.assertEqual(resp.status_code, 200)
        mock_llm.assert_not_called()

    @patch(ALVO_LLM, return_value=RESPOSTA_LLM)
    def test_historico_de_outro_usuario_nao_vale(self, mock_llm):
        outro = criar_usuario("outro@ex.com", "Outro")
        cadastrar_compra(outro, "10", "Leite Integral 1L", "Leite do outro", "X")
        resp = self.client.post(URL, NOTA, format="json")
        self.assertEqual(resp.json()["produtos"][0]["origem"], "llm")
        self.assertEqual(len(mock_llm.call_args.args[0]), 3)

    @patch(ALVO_LLM, return_value=RESPOSTA_LLM[1:])
    def test_preco_diferente_nao_altera_a_compra_antiga(self, _):
        antigo = cadastrar_compra(self.user, "10", "Leite Integral 1L", "Leite integral", None,
                                  valor_unitario="3.00")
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
            ProdutoExtraido(n_item=1, nome="L" * 150, marca="M" * 80,
                            categoria=ALIMENTOS, subcategoria="Laticínios"),
            RESPOSTA_LLM[1],
            RESPOSTA_LLM[2],
            ProdutoExtraido(n_item=99, nome="Inventado", categoria=ALIMENTOS, subcategoria="Mercearia"),
        ]
        produtos = extrair_produtos(self.ITENS, self.user)
        self.assertEqual([p["n_item"] for p in produtos], [1, 2, 3])
        self.assertEqual((len(produtos[0]["nome"]), len(produtos[0]["marca"])), (100, 50))

    def _extrair_com(self, mock_llm, categoria, sub):
        mock_llm.return_value = [
            ProdutoExtraido(n_item=1, nome="Leite integral", categoria=categoria, subcategoria=sub),
            *RESPOSTA_LLM[1:],
        ]
        return extrair_produtos(self.ITENS, self.user)[0]

    @patch(ALVO_LLM)
    def test_par_com_outra_grafia_e_aceito(self, mock_llm):
        leite = self._extrair_com(mock_llm, "alimentos E BEBIDAS", "laticinios")
        self.assertEqual({k: leite[k] for k in ("categoria_id", "categoria", "subcategoria_id", "subcategoria")},
                         campos_categoria(*LATICINIOS))
        self.assertFalse(leite["precisa_revisao"])

    @patch(ALVO_LLM)
    def test_subcategoria_unica_corrige_a_categoria(self, mock_llm):
        # "Laticínios" só existe em Alimentos e bebidas: a categoria errada é corrigida
        leite = self._extrair_com(mock_llm, "Limpeza", "Laticínios")
        self.assertEqual((leite["categoria"], leite["subcategoria"]), LATICINIOS)
        self.assertFalse(leite["precisa_revisao"])

    @patch(ALVO_LLM)
    def test_subcategoria_ambigua_com_categoria_errada_vai_para_revisao(self, mock_llm):
        # o mesmo nome em duas categorias não identifica o par sozinho
        pet = subcategoria("Pet", "Ração").categoria_fk
        Subcategorias.objects.create(categoria_fk=pet, subcategoria="Laticínios")
        leite = self._extrair_com(mock_llm, "Limpeza", "Laticínios")
        self.assertEqual((leite["categoria"], leite["subcategoria"]), ("Limpeza", None))
        self.assertTrue(leite["precisa_revisao"])

    @patch(ALVO_LLM)
    def test_subcategoria_fora_da_lista_devolve_so_a_categoria(self, mock_llm):
        leite = self._extrair_com(mock_llm, ALIMENTOS, "Frios")
        self.assertEqual((leite["categoria"], leite["subcategoria_id"], leite["subcategoria"]),
                         (ALIMENTOS, None, None))
        self.assertIsNotNone(leite["categoria_id"])
        self.assertTrue(leite["precisa_revisao"])

    @patch(ALVO_LLM)
    def test_categoria_e_subcategoria_fora_da_lista_vao_para_revisao(self, mock_llm):
        leite = self._extrair_com(mock_llm, "Bebidas lácteas", "Frios")
        self.assertEqual((leite["categoria_id"], leite["subcategoria_id"]), (None, None))
        self.assertTrue(leite["precisa_revisao"])

    @patch(ALVO_LLM)
    def test_sem_subcategoria_vai_para_revisao(self, mock_llm):
        leite = self._extrair_com(mock_llm, ALIMENTOS, None)
        self.assertEqual(leite["categoria"], ALIMENTOS)
        self.assertTrue(leite["precisa_revisao"])

    @patch(ALVO_LLM)
    def test_outros_e_aceito(self, mock_llm):
        leite = self._extrair_com(mock_llm, "Outros", "Outros")
        self.assertEqual((leite["categoria"], leite["subcategoria"]), ("Outros", "Outros"))
        self.assertFalse(leite["precisa_revisao"])

    @patch(ALVO_LLM, return_value=RESPOSTA_LLM)
    def test_prompt_lista_categorias_e_subcategorias_do_banco(self, mock_llm):
        extrair_produtos(self.ITENS, self.user)
        prompt = mock_llm.call_args.args[1]
        for categoria, subs in CATEGORIAS.items():
            self.assertIn(f"- {categoria}: {', '.join(subs)}", prompt)

    @patch(ALVO_LLM)
    def test_historico_traz_a_subcategoria_da_compra_antiga(self, mock_llm):
        cadastrar_compra(self.user, "10", "Leite Integral 1L", "Leite integral", None,
                         par=("Outros", "Outros"))
        mock_llm.return_value = RESPOSTA_LLM[1:]
        leite = extrair_produtos(self.ITENS, self.user)[0]
        self.assertEqual((leite["origem"], leite["categoria"], leite["subcategoria"]),
                         ("historico", "Outros", "Outros"))

    @patch(ALVO_LLM)
    def test_descricao_do_historico_ignora_caixa_e_espacos_nas_pontas(self, mock_llm):
        cadastrar_compra(self.user, "10", "  LEITE integral 1l ", "Leite integral", "Italac")
        mock_llm.return_value = RESPOSTA_LLM[1:]
        produtos = extrair_produtos(self.ITENS, self.user)
        self.assertEqual(produtos[0]["origem"], "historico")

    @patch(ALVO_LLM)
    def test_historico_usa_a_compra_mais_recente(self, mock_llm):
        cadastrar_compra(self.user, "10", "Leite Integral 1L", "Leite velho", None,
                         data=date(2026, 1, 1))
        cadastrar_compra(self.user, "11", "Leite Integral 1L", "Leite novo", None,
                         data=date(2026, 2, 1))
        mock_llm.return_value = RESPOSTA_LLM[1:]
        produtos = extrair_produtos(self.ITENS, self.user)
        self.assertEqual(produtos[0]["nome"], "Leite novo")

    @patch(ALVO_LLM)
    def test_marca_padrao_do_historico_vira_nula(self, mock_llm):
        cadastrar_compra(self.user, "10", "Leite Integral 1L", "Leite integral", "nao_identificada")
        mock_llm.return_value = RESPOSTA_LLM[1:]
        self.assertIsNone(extrair_produtos(self.ITENS, self.user)[0]["marca"])
