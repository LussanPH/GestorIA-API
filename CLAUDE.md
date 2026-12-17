# GestorIA

Você é um assistente para ajudar na construção do GestorIA, um aplicativo de gestão de gastos com compras de qualquer tipo de produto (mercado, farmácia, lojas etc.).
O repositório se chama `geladeira_virtual` (nome antigo); o produto se chama GestorIA.

## Funcionalidades (visão do produto)
1. **Leitura de QR Code da NFC-e**: o usuário cadastra uma compra lendo o QR Code da nota fiscal. O backend faz scraping da nota fiscal eletrônica (incluindo o desconto do cupom).
2. **Extração e classificação**: para cada item, uma LLM devolve nome por extenso, marca, categoria e subcategoria (um par pré-cadastrado em `Categorias`/`Subcategorias`, listado no prompt). Produtos que o usuário já comprou antes (mesma descrição) são reaproveitados do histórico, sem chamar a LLM.
3. **Dashboard de gastos**: o usuário analisa os gastos num período escolhido por ele (total, por categoria, etc.).

Fluxo: QR Code → scraping da NFC-e → histórico do usuário ou LLM de extração (nome, marca, categoria, subcategoria) → revisão do usuário → persistência → dashboard.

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
  - `models.py`: `Usuarios` (login por e-mail, `username = None`, exige `nome_completo`), `NotasFiscais` (PK = `chave_acesso` de 44 dígitos; `cnpj` + `nome_estabelecimento` do mercado; `desconto` do cupom; `valor_total` é líquido, soma dos itens − desconto), `Categorias` (`categoria` única), `Subcategorias` (`subcategoria` + `categoria_fk` com `PROTECT`, `related_name="subcategorias"`; nome único dentro da categoria), `ProdutosNotasFiscais` (`descricao` = texto bruto da nota, chave do cache do histórico; `subcategoria_fk` com `PROTECT`; a categoria do produto é `subcategoria_fk.categoria_fk`, sem campo próprio)
  - `serializers.py`: `CustomUserCreateSerializer` (djoser) + serializers da nota (`NotaBaseSerializer`, `NotaSerializer`, `ItemNotaSerializer`, `ProdutoExtraidoSerializer`), da classificação via SLM, hoje desligada (`ProdutoClassificarSerializer`, `ClassificarRequestSerializer`, `ProdutoClassificadoSerializer`), da confirmação (`SubcategoriaSerializer`, `CategoriaSerializer`, `ProdutoConfirmacaoSerializer`, `ConfirmarNotaSerializer`, `ProdutoSalvoSerializer`) e da listagem (`PeriodoQuerySerializer`, `NotaListaSerializer`, `NotaDetalheSerializer`, `ItemPeriodoSerializer`)
  - `views.py`: `ExtrairProdutosView`, `ClassificarProdutosView` (sem rota), `CategoriasView`, `ConfirmarNotaView`, `NotasListView`, `NotaDetailView`, `ItensPeriodoView`, `DashboardView`
  - `urls.py`: `POST /api/produtos/extrair/`, `GET /api/categorias/`, `POST /api/notas/confirmar/`, `GET /api/notas/`, `GET /api/notas/<chave_acesso>/`, `DELETE /api/notas/<chave_acesso>/`, `GET /api/itens/` e `GET /api/dashboard/` (incluídos em `api/` no `urls.py` raiz)
  - `services/`: extração via LLM com cache do histórico (`extracao.py`, `prompts.py`, `schemas.py`); `classificacao.py` (SLM local) está desligado, sem rota, e fica só no repositório. O tamanho do lote da extração é `TAMANHO_LOTE` em `extracao.py`.
  - `tests/`: testes de extração (LLM mockada), classificação (SLM, pulados), confirmação, listagem/dashboard, categorias e models
- `chatbot/`: chatbot RAG sobre SQL (ver seção "Chatbot")
- `request_tests.py`: script manual com `requests` para testar os endpoints de auth

## Autenticação (rotas atuais)
- `POST /auth/users/`: cadastro (`email`, `password`, `re_password`, `nome_completo`)
- `POST /auth/jwt/create/`: login (retorna access e refresh)
- `GET /auth/users/me/`: usuário logado (`Authorization: Bearer <access>`)
- `POST /auth/jwt/logout/`: invalida o refresh token
- Recuperação de senha pelo fluxo `reset_password` do djoser. Em dev o e-mail sai no console.

## Extração e classificação (`POST /api/produtos/extrair/`)
- Recebe a nota (com `desconto` opcional, `valor_total` = soma dos itens − `desconto`, ou seja, líquido) e `itens`. Devolve `{"nota": {...}, "produtos": [...]}`. Não grava nada no banco.
- Cada produto volta com `n_item`, `descricao`, `nome`, `marca`, `categoria_id`, `categoria`, `subcategoria_id`, `subcategoria`, `origem` (`historico` ou `llm`), `precisa_revisao` e os valores da nota. Não há campo `alimenticio`: o app cobre qualquer produto.
- **Histórico primeiro:** antes da LLM, busca em `ProdutosNotasFiscais` das notas do usuário logado a mesma `descricao` (sem diferença de caixa e espaços nas pontas; vale a compra mais recente). Achou: reaproveita `nome`, `marca` e a subcategoria (com a categoria dela); o valor vem sempre da nota atual e **nada é atualizado no banco**. Não achou: vai para a LLM.
- A LLM recebe `n_item` + `descricao` e, no prompt (`montar_system_prompt`), cada categoria com as subcategorias dela (`- Categoria: Sub1, Sub2...`). Devolve `categoria` + `subcategoria`, resolvidos em `_Catalogo.resolver` (sem acento e caixa): par exato; senão, uma subcategoria de nome único na lista vale sozinha (corrige a categoria); senão, só a categoria (se válida) com `subcategoria_id=None`. Sem subcategoria válida → `precisa_revisao=True`. A LLM não cria categorias nem subcategorias; o que não couber vai para "Outros › Outros".
- Configuração da LLM: `LLM_MODEL`. A SLM local (Ollama, `OLLAMA_URL`...) não é mais usada.

## Confirmação da nota
- `POST /api/notas/confirmar/`: grava `NotasFiscais` + `ProdutosNotasFiscais` em `transaction.atomic()`, com `fk_usuario=request.user`.
- **Todos** os itens são persistidos, cada um com `descricao`, `nome` e `subcategoria_id` obrigatórios. `categoria_id` é opcional; se vier, tem que ser a categoria da subcategoria (senão 400).
- `nota.valor_total` é **líquido**: soma dos itens − `nota.desconto`. O bruto é a soma dos produtos (`total_produtos`). Total que não bate com soma − desconto → 400; desconto maior que a soma dos itens → 400. A migration `0011_valor_total_liquido` converte notas antigas com desconto.
- `chave_acesso` duplicada → 409. Item sem nome ou subcategoria, subcategoria inexistente ou de outra categoria, `n_item` duplicado ou total incoerente → 400.
- `GET /api/categorias/`: lista `id`, `categoria` e `subcategorias` (`id`, `subcategoria`) na ordem do frontend (`frontend/src/data/seed.js`): 9 categorias e 44 subcategorias, mais "Outros › Outros" (10 e 45 no banco; migration `0014_seed_categorias_subcategorias`). As migrations `0012`–`0014` apagaram as notas antigas, que usavam as 17 categorias genéricas.
- Categorias criadas pelo usuário (o front já permite, só no navegador) ainda não existem no backend.

## Listagem e dashboard
- `GET /api/notas/`: lista as notas do usuário autenticado. Filtros opcionais `inicio`/`fim` (`YYYY-MM-DD`). Cada item traz `valor_total`, `desconto`, `total_produtos` (soma dos produtos persistidos, bruto) e `qtd_produtos`.
- `GET /api/notas/<chave_acesso>/`: detalhe da nota com produtos e categorias. Nota de outro usuário → 404.
- `DELETE /api/notas/<chave_acesso>/`: exclui a nota do usuário e, em cascata, os produtos dela (204). Nota de outro usuário ou inexistente → 404.
- `GET /api/itens/?inicio=&fim=`: os produtos das notas do usuário, achatados com os dados da nota (`chave_acesso`, `data_compra`, `cnpj`, `nome_estabelecimento`, `metodo_pag`), valores (brutos), `categoria`/`subcategoria` e ids. Da compra mais recente para a mais antiga, sem paginação. É a base dos gráficos de Finanças do frontend, que calcula os cartões no navegador.
- `GET /api/dashboard/?inicio=&fim=`: `total_produtos`, `total_descontos`, `total_liquido` (= `total_cupons`), `qtd_notas`, `qtd_produtos`, `por_categoria` e `por_mes`.
- `total_produtos` é a soma dos produtos persistidos (bruto, antes do desconto); `total_descontos` é a soma dos descontos; `total_liquido` (e `total_cupons`) é a soma dos `valor_total` das notas, já com o desconto. `por_categoria` soma os produtos (bruto): o desconto é do cupom inteiro e não é rateado. Cada categoria traz `categoria_id`, `categoria`, `total`, `quantidade` e `subcategorias` (`subcategoria_id`, `subcategoria`, `total`, `quantidade`), tudo da maior para a menor. `por_mes` vem das notas, com o desconto aplicado (`total`), mais `bruto` e `desconto`.
- Todas as consultas filtram por `fk_usuario=request.user`.

## Chatbot (RAG sobre SQL) — app `chatbot`
- `POST /api/chat/` (JWT): `{"pergunta", "historico": [{"role": "user|assistant", "text"}]}` → `{"resposta", "tipo"}` (com `DEBUG=True` também `consultas`, o SQL executado). `POST /api/chat/titulo/` → `{"titulo"}`. Limite de uso por usuário: `CHAT_RATE` (padrão `20/min`).
- Erros do LLM voltam como `{"erro": codigo, "detalhe"}`: `sem_chave` (503), `cota` (429), `tempo` (504), `falha` (502). São os códigos que `motivoLocal()` dos frontends traduz.
- **Pipeline** (`chatbot/services/pipeline.py`): filtro de escopo sem LLM (`escopo.py`) → contexto do usuário (período, mercados, categorias e subcategorias; `esquema.py`) → **planejador** (Gemini, saída estruturada `PlanoChat`, até 4 SQLs) → guarda + execução → se o SQL falhar, o erro volta ao planejador (até `CHAT_MAX_TENTATIVAS`) → **redator** (Gemini) escreve a resposta só com as linhas recuperadas, no formato de marcação do chat (`###`, `-`, `>`, `**`, `^^▲^^`).
- **O LLM não consulta as tabelas reais.** Ele escreve SQL sobre tabelas virtuais com os nomes do diagrama (`notas_fiscais`, `produtos_nota_fiscal`, `categorias`, `subcategorias`), que são CTEs montadas em `esquema.prefixo_escopo()` já filtradas por `fk_usuario`. O isolamento entre usuários não depende do modelo.
- O esquema se adapta aos models (`esquema.py`): hoje o produto liga à categoria por `subcategoria_fk` → `subcategorias.categoria_fk`. Sem o model `Subcategorias`, a tabela some do prompt e do escopo; colunas ausentes são omitidas sozinhas. Se mudar `models.py`, rode os testes de `chatbot/tests/test_esquema.py`.
- **Segurança do SQL** (`guarda_sql.py`, `executor.py`): o SQL é interpretado com sqlglot, só passa `SELECT` (sem DML/DDL, `INTO`, `FOR UPDATE`, várias instruções), só as tabelas virtuais (ou CTEs do próprio SQL), sem `esquema.tabela` e só com funções conhecidas (`pg_*`, `set_config`, `dblink` etc. caem). O que roda é o SQL **regenerado da árvore**, nunca o texto do modelo. Execução em `transaction_read_only`, com `statement_timeout` (`CHAT_SQL_TIMEOUT_MS`) e no máximo `CHAT_MAX_LINHAS` linhas.
- Texto de notas fiscais (nomes de produtos) é dado não confiável: os prompts mandam ignorar instruções vindas dos resultados.
- Configuração: chave gratuita do Gemini em `GOOGLE_API_KEY` (`.env`, veja `.env.example`); modelo em `LLM_MODEL`; `CHAT_TIMEZONE` define o "hoje" (padrão `America/Sao_Paulo`). Para o app no celular acessar a API pelo IP da rede, liste o IP em `ALLOWED_HOSTS` (env, separado por vírgula).
- Regras de negócio no prompt (`esquema.descricao_esquema()`): total/mercado/mês usam `notas_fiscais.valor_total` (líquido); categoria/subcategoria/produto usam `produtos_nota_fiscal.valor_total` (bruto, desconto não rateado).
- Testes (`chatbot/tests/`): guarda de SQL, executor (isolamento, limite, timeout, somente leitura; exigem Postgres), esquema, pipeline e API com o LLM mockado, e um fluxo real (nota gravada por `/api/notas/confirmar/` e consultada pelo chat).

## Convenções
- Nomes de models, campos, variáveis e mensagens em **português** (`NotasFiscais`, `valor_total`, `fk_usuario`, `nota_fk`).
- Valores monetários sempre em `DecimalField` (2 casas); quantidade `un` com 3 casas.
- Use `settings.AUTH_USER_MODEL` / `get_user_model()`, nunca importe `Usuarios` direto em FKs.
- Novas rotas da API devem exigir JWT por padrão (`JWTAuthentication` já é o padrão do DRF).

## Regras para a LLM de extração
- A LLM recebe só o texto necessário (`n_item` + `descricao`). **Valores (`un`, `valor_unitario`, `valor_total`) nunca passam pela LLM**; eles vêm do scraping e são juntados de volta pelo `n_item`.
- Saída estruturada validada com Pydantic. Todo item enviado tem que voltar exatamente uma vez. Itens faltantes são reenviados uma vez e, se ainda faltarem, voltam com `precisa_revisao=True`.
- Todo produto recebe nome, marca (ou nulo), categoria e subcategoria; não existe distinção entre alimento e não alimento.
- O provedor é configurável via `LLM_MODEL` no formato `provedor:modelo` (LangChain `init_chat_model`). Não fixe um provedor no código.
- Respeite os limites dos campos do model (`nome` ≤ 100, `marca` ≤ 50).
- Nos testes, substitua a chamada à LLM por mock; os testes não devem chamar APIs externas.
- Categoria e subcategoria só podem ser um par já existente em `Categorias`/`Subcategorias` (nomes exatos, listados no prompt); a LLM não cria categorias nem subcategorias.
- Nada é gravado no banco antes de o usuário confirmar os itens.
