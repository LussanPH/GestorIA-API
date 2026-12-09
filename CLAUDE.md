# GestorIA

Você é um assistente para ajudar na construção do GestorIA, um aplicativo de gestão de gastos com compras de qualquer tipo de produto (mercado, farmácia, lojas etc.).
O repositório se chama `geladeira_virtual` (nome antigo); o produto se chama GestorIA.

## Funcionalidades (visão do produto)
1. **Leitura de QR Code da NFC-e**: o usuário cadastra uma compra lendo o QR Code da nota fiscal. O backend faz scraping da nota fiscal eletrônica (incluindo o desconto do cupom).
2. **Extração e classificação**: para cada item, uma LLM devolve nome por extenso, marca e a categoria (uma das pré-cadastradas em `Categorias`, listadas no prompt). Produtos que o usuário já comprou antes (mesma descrição) são reaproveitados do histórico, sem chamar a LLM.
3. **Dashboard de gastos**: o usuário analisa os gastos num período escolhido por ele (total, por categoria, etc.).

Fluxo: QR Code → scraping da NFC-e → histórico do usuário ou LLM de extração (nome, marca, categoria) → revisão do usuário → persistência → dashboard.

## Stack
- Python 3.13, gerenciado com **uv** (`pyproject.toml` + `uv.lock`)
- Django 6.1 + Django REST Framework
- Autenticação: djoser + SimpleJWT (com blacklist de refresh token)
- PostgreSQL 16 via `docker-compose.yml`
- Frontend separado (Vite) em `localhost:5173`, já liberado no CORS e usado como `DOMAIN` nos links de e-mail do djoser

## Comandos
```bash
docker compose up -d                 # sobe o Postgres (lê .env)
uv sync                              # instala dependências
uv run python manage.py migrate
uv run python manage.py runserver    # API em localhost:8000
uv run python manage.py makemigrations food_register
uv run python manage.py test
```
`.env` (não versionado) precisa de `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`.

## Estrutura
- `geladeira_virtual/`: projeto Django (settings, urls raiz)
- `food_register/`: app principal
  - `models.py`: `Usuarios` (login por e-mail, `username = None`, exige `nome_completo`), `NotasFiscais` (PK = `chave_acesso` de 44 dígitos; `cnpj` + `nome_estabelecimento` do mercado; `desconto` do cupom; `valor_total` é líquido, soma dos itens − desconto), `Categorias` (`categoria` única, é o nome que a LLM devolve), `ProdutosNotasFiscais` (`descricao` = texto bruto da nota, chave do cache do histórico; `categoria_fk` com `PROTECT`)
  - `serializers.py`: `CustomUserCreateSerializer` (djoser) + serializers da nota (`NotaBaseSerializer`, `NotaSerializer`, `ItemNotaSerializer`, `ProdutoExtraidoSerializer`), da classificação via SLM, hoje desligada (`ProdutoClassificarSerializer`, `ClassificarRequestSerializer`, `ProdutoClassificadoSerializer`), da confirmação (`CategoriaSerializer`, `ProdutoConfirmacaoSerializer`, `ConfirmarNotaSerializer`, `ProdutoSalvoSerializer`) e da listagem (`PeriodoQuerySerializer`, `NotaListaSerializer`, `NotaDetalheSerializer`)
  - `views.py`: `ExtrairProdutosView`, `ClassificarProdutosView` (sem rota), `CategoriasView`, `ConfirmarNotaView`, `NotasListView`, `NotaDetailView`, `DashboardView`
  - `urls.py`: `POST /api/produtos/extrair/`, `GET /api/categorias/`, `POST /api/notas/confirmar/`, `GET /api/notas/`, `GET /api/notas/<chave_acesso>/`, `DELETE /api/notas/<chave_acesso>/` e `GET /api/dashboard/` (incluídos em `api/` no `urls.py` raiz)
  - `services/`: extração via LLM com cache do histórico (`extracao.py`, `prompts.py`, `schemas.py`); `classificacao.py` (SLM local) está desligado, sem rota, e fica só no repositório. O tamanho do lote da extração é `TAMANHO_LOTE` em `extracao.py`.
  - `tests/`: testes de extração (LLM mockada), classificação (SLM, pulados), confirmação, listagem/dashboard, categorias e models
- `request_tests.py`: script manual com `requests` para testar os endpoints de auth

## Autenticação (rotas atuais)
- `POST /auth/users/`: cadastro (`email`, `password`, `re_password`, `nome_completo`)
- `POST /auth/jwt/create/`: login (retorna access e refresh)
- `GET /auth/users/me/`: usuário logado (`Authorization: Bearer <access>`)
- `POST /auth/jwt/logout/`: invalida o refresh token
- Recuperação de senha pelo fluxo `reset_password` do djoser. Em dev o e-mail sai no console.

## Extração e classificação (`POST /api/produtos/extrair/`)
- Recebe a nota (com `desconto` opcional, `valor_total` = soma dos itens − `desconto`, ou seja, líquido) e `itens`. Devolve `{"nota": {...}, "produtos": [...]}`. Não grava nada no banco.
- Cada produto volta com `n_item`, `descricao`, `nome`, `marca`, `categoria_id`, `categoria`, `origem` (`historico` ou `llm`), `precisa_revisao` e os valores da nota. Não há campo `alimenticio`: o app cobre qualquer produto.
- **Histórico primeiro:** antes da LLM, busca em `ProdutosNotasFiscais` das notas do usuário logado a mesma `descricao` (sem diferença de caixa e espaços nas pontas; vale a compra mais recente). Achou: reaproveita `nome`, `marca` e `categoria`; o valor vem sempre da nota atual e **nada é atualizado no banco**. Não achou: vai para a LLM.
- A LLM recebe `n_item` + `descricao` e a lista de `Categorias` no prompt (`montar_system_prompt`). Categoria fora da lista (comparada sem acento e caixa) volta `categoria_id=None` e `precisa_revisao=True`; a LLM não cria categorias.
- Configuração da LLM: `LLM_MODEL`. A SLM local (Ollama, `OLLAMA_URL`...) não é mais usada.

## Confirmação da nota
- `POST /api/notas/confirmar/`: grava `NotasFiscais` + `ProdutosNotasFiscais` em `transaction.atomic()`, com `fk_usuario=request.user`.
- **Todos** os itens são persistidos, cada um com `descricao`, `nome` e `categoria_id` obrigatórios.
- `nota.valor_total` é **líquido**: soma dos itens − `nota.desconto`. O bruto é a soma dos produtos (`total_produtos`). Total que não bate com soma − desconto → 400; desconto maior que a soma dos itens → 400. A migration `0011_valor_total_liquido` converte notas antigas com desconto.
- `chave_acesso` duplicada → 409. Item sem nome ou categoria, categoria inexistente, `n_item` duplicado ou total incoerente → 400.
- `GET /api/categorias/`: lista `id` e `categoria` (17 categorias genéricas, migration `0010_categorias_genericas`) para o seletor do front.

## Listagem e dashboard
- `GET /api/notas/`: lista as notas do usuário autenticado. Filtros opcionais `inicio`/`fim` (`YYYY-MM-DD`). Cada item traz `valor_total`, `desconto`, `total_produtos` (soma dos produtos persistidos, bruto) e `qtd_produtos`.
- `GET /api/notas/<chave_acesso>/`: detalhe da nota com produtos e categorias. Nota de outro usuário → 404.
- `DELETE /api/notas/<chave_acesso>/`: exclui a nota do usuário e, em cascata, os produtos dela (204). Nota de outro usuário ou inexistente → 404.
- `GET /api/dashboard/?inicio=&fim=`: `total_produtos`, `total_descontos`, `total_liquido` (= `total_cupons`), `qtd_notas`, `qtd_produtos`, `por_categoria` e `por_mes`.
- `total_produtos` é a soma dos produtos persistidos (bruto, antes do desconto); `total_descontos` é a soma dos descontos; `total_liquido` (e `total_cupons`) é a soma dos `valor_total` das notas, já com o desconto. `por_categoria` soma os produtos (bruto): o desconto é do cupom inteiro e não é rateado. `por_mes` vem das notas, com o desconto aplicado (`total`), mais `bruto` e `desconto`.
- Todas as consultas filtram por `fk_usuario=request.user`.

## Convenções
- Nomes de models, campos, variáveis e mensagens em **português** (`NotasFiscais`, `valor_total`, `fk_usuario`, `nota_fk`).
- Valores monetários sempre em `DecimalField` (2 casas); quantidade `un` com 3 casas.
- Use `settings.AUTH_USER_MODEL` / `get_user_model()`, nunca importe `Usuarios` direto em FKs.
- Novas rotas da API devem exigir JWT por padrão (`JWTAuthentication` já é o padrão do DRF).

## Regras para a LLM de extração
- A LLM recebe só o texto necessário (`n_item` + `descricao`). **Valores (`un`, `valor_unitario`, `valor_total`) nunca passam pela LLM**; eles vêm do scraping e são juntados de volta pelo `n_item`.
- Saída estruturada validada com Pydantic. Todo item enviado tem que voltar exatamente uma vez. Itens faltantes são reenviados uma vez e, se ainda faltarem, voltam com `precisa_revisao=True`.
- Todo produto recebe nome, marca (ou nulo) e categoria; não existe distinção entre alimento e não alimento.
- O provedor é configurável via `LLM_MODEL` no formato `provedor:modelo` (LangChain `init_chat_model`). Não fixe um provedor no código.
- Respeite os limites dos campos do model (`nome` ≤ 100, `marca` ≤ 50).
- Nos testes, substitua a chamada à LLM por mock; os testes não devem chamar APIs externas.
- A categoria só pode ser uma já existente em `Categorias` (nome exato, listado no prompt); a LLM não cria categorias novas.
- Nada é gravado no banco antes de o usuário confirmar os itens.
