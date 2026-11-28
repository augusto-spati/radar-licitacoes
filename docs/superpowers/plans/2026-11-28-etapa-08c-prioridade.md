# Etapa 08c: prioridade — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Prioridade dos critérios (Prazo, Aderência, Valor, Local) configurável por usuário num toque, guardada no servidor e aplicada pela própria API (`ordem=`) por faixas, dentro de cada seção do Painel e na Lista.

**Architecture:** `radar.editais` ganha a tabela `preferencia_usuario` (modelo `PreferenciaUsuario`, chave `sub`), `editais/preferencia.py` (ler e gravar a ordem do usuário) e `editais/prioridade.py` (o tipo `Prioridade`, os critérios disponíveis e a validação da `ordem`); `filtro.py` monta o `ORDER BY` a partir de um dicionário fixo de expressões `CASE` (uma por critério, com `uf_sede` e `valor_maximo_obra` como parâmetros ligados), antes do `LIMIT`, e `separar_painel` mantém a ordem da entrada. A migração 0017 cria a tabela e dá a `radar_api` só `SELECT, INSERT, UPDATE` nela. A API expõe `GET/PUT /api/preferencias` sob a identidade do token (como a triagem) e aceita `ordem` repetível em `/api/editais` e `/api/painel`. O front ganha `usePrioridade` (otimista, com reversão), o componente `PrioridadeCriterios` e passa `ordem` à Fonte; o `fonteExemplo` espelha a ordenação por um arquivo de casos que o back-end também roda.

**Tech Stack:** Python 3.13, SQLAlchemy 2, Alembic, FastAPI/Pydantic, Mangum 0.22, pytest + testcontainers (Postgres 17); Terraform (só editado); React 19 + Vite + Astryx 0.7.17, Vitest, Playwright 1.65.1.

**Spec:** `docs/superpowers/specs/2026-11-28-painel-design.md`, só a fase 08c: "Prioridade (fase 08c)", "Back-end 08c", a linha 08c do inventário e o item 3 de "Fases e ordem". A 08a e a 08b estão prontas e em produção (`docs/etapas/08-painel.md`, plano `docs/superpowers/plans/2026-11-28-etapa-08b-triagem.md`). `perfil_resumo` já tem `exemplo`, `uf_sede` e `valor_maximo_obra` desde a 08a.

## Global Constraints

- Repositório público: nada do perfil real, da empresa, de e-mail real nem de senha no código, nos exemplos, nos testes ou nos docs. E-mails de teste são `@exemplo.com`; UF e valor do perfil nos testes e no `fonteExemplo` são fictícios.
- O `exemplo.json` (exportador `src/radar/api/exemplo.py`) é público e nunca leva dado de usuário: nem triagem, nem preferência, nem `sub`.
- Qualidade Python = comandos do CI: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`, `PYTHONIOENCODING=utf-8 uv run lint-imports`, `uv run pytest -v` (integração sobe Postgres 17 por testcontainers; precisa do Docker).
- Import-linter: `coleta`, `editais`, `analise`, `precos` independentes; `api`/`cli` importam só a raiz dos pacotes. `radar.editais.prioridade` e `radar.editais.preferencia` entram em `forbidden_modules` do contrato "api e cli importam só a raiz" em `pyproject.toml`. `editais` não importa `analise`: `uf_sede`, `valor_maximo_obra` e "considerar veredito" chegam a `filtrar` como valores, lidos pela API de `ler_perfil_resumo`.
- Critérios fechados, nesta ordem padrão: `prazo`, `aderencia`, `valor`, `local` (rótulos "Prazo", "Aderência", "Valor", "Local"). Nenhum texto vindo da requisição vira SQL: o `ORDER BY` sai de um dicionário fixo de expressões; UF e valor do perfil entram como parâmetros ligados.
- Faixas (spec): Prazo = encerra em até 7 dias; até 20 dias; depois (as janelas de `limite_encerra_em`, dias de calendário de Brasília). Aderência = apto; verificar; sem análise; inapto (some com perfil de exemplo). Valor = cabe em `valor_maximo_obra`; acima; sem valor (some sem o campo). Local = UF igual a `uf_sede`; outras (some sem o campo). Desempate final: prazo exato (nulo por último), depois `fonte`, `id_na_fonte`.
- Fuso: `data_encerramento_proposta` é Brasília sem fuso; `preferencia_usuario.atualizado_em` é `timestamptz`.
- Neon derruba sessão ociosa em transação: o `PUT` grava curto e faz `commit` na mesma requisição.
- Segurança: identidade só das claims do JWT (`requestContext.authorizer.jwt.claims`, via `identidade_da_requisicao` da 08b); com `RADAR_EXIGIR_IDENTIDADE=true`, `GET` e `PUT /api/preferencias` sem claims dão 401. A identidade fixa `local` só existe no `radar api` (127.0.0.1). A preferência é chaveada por `sub`; o log leva `sub`, nunca o e-mail.
- Banco: a 0017 só cria a tabela e dá `SELECT, INSERT, UPDATE` nela a `radar_api`; nenhum outro grant muda, e o login `radar_api_lambda` não é tocado. O código antigo (08b) tem de funcionar com a 0017 aplicada (ela só acrescenta uma tabela).
- Terraform: as tasks só editam `.tf` (alinhados à mão no estilo do `terraform fmt`) e `tests/unit/test_infra_estatico.py`. Nenhum implementador roda `terraform`, nem chama AWS ou o Neon de produção.
- Front (`frontend/CLAUDE.md`, contrato obrigatório): sem HTML cru fora de `src/componentes/base/`, sem `style`/`className`, sem dependência nova, dados por `useFonte`/`useCarga`, datas por `src/dados/formatos.ts`, jscpd com threshold 0, filtros na URL, textos em pt-BR, cabe em 390 px sem rolagem horizontal. Antes de usar um componente Astryx: `npx astryx component <Nome>`.
- Alvo de toque: a decisão da 08b vale e não se rediscute: `Button` `size="lg"` (36 px visíveis), aceito no lugar de 44 px (`docs/etapas/08-painel.md`, "Alvo de toque"); o e2e mede os 36 px sob `(pointer: coarse)`.
- Estilo do front: `--single-quote --no-bracket-spacing --print-width 100 --arrow-parens avoid`; prettier só por `npx prettier@3 --check` com essas opções.
- Verificação do front (dentro de `frontend/`, depois de `npm ci`): `npm test`, `npm run lint`, `npm run duplicacao`, `npm run contrato:verificar`, `npx tsc --noEmit`, `npm run build`.
- Trailer `Contrato-Front: aprovado` (inventário 08c) só nos commits que tocam `frontend/src/componentes.test.ts` (entrada `PrioridadeCriterios.tsx`) e `frontend/e2e/`. Nada de outro arquivo guardado (`package.json`, `eslint.config.js`, `.jscpd.json`, `Shell.tsx`, `rotas.tsx`, `CLAUDE.md`, workflows). `App.tsx` e `useCarga.ts` não são guardados.
- Todo commit termina com o bloco de trailers (o `Contrato-Front` entra no mesmo bloco, quando couber):
  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_012v6r8uz1aiPHNQoDZ66AVf
  ```
- Sem push, sem `git stash` sem nome, sem subagente que faça push. Migração no Neon, conferência de grants, merge e `terraform plan` são do controlador (Runbook).

## Review Focus

1. Preferência guardada com um critério que deixou de estar disponível (perfil voltou a ser de exemplo, `uf_sede` tirado do perfil): o front manda em `ordem` só os disponíveis, então a página carrega em vez de dar 422; a API continua respondendo 422 a quem mandar o indisponível (Tasks 3, 5).
2. Dois toques rápidos (Valor e logo Local) com os `PUT` respondendo fora de ordem, ou o primeiro falhando depois do segundo: fica a ordem do último toque; resposta velha não sobrescreve nem reverte (Task 5).
3. Lista com `limite` (200 por padrão, ou `limite=1`): a prioridade vale antes do corte, então o edital que a prioridade põe em primeiro está na resposta mesmo que não seja o de prazo mais curto (Tasks 2, 3).
4. Edital sem valor estimado, com UF nula ou, na Lista com `todos=true`, sem prazo: cai na faixa "sem valor" / "outras" / no fim, sem erro, e o desempate é estável (Task 2, casos compartilhados).
5. Falha ao carregar a preferência (500, rede): Painel e Lista carregam na ordem padrão do servidor (sem `ordem`) e a linha de prioridade some, em vez de a página inteira dar erro (Tasks 5, 7).

## Ordem e paralelismo

- **Task 1** e **Task 4** começam juntas, em worktrees separados (arquivos disjuntos: 1 = `migrations/`, `editais/modelos.py`, `editais/preferencia.py`, `editais/__init__.py`, `pyproject.toml`, testes de esquema; 4 = `infra/prod/variables.tf`, `infra/prod/terraform.tfvars.example`, `tests/unit/test_infra_estatico.py`).
- **Task 2** depois da 1 (usa `CRITERIOS`; toca `editais/__init__.py` depois dela; as duas entradas do `pyproject.toml` já vêm da 1). A 4 pode correr ao lado da 2 e da 3.
- **Task 3** depois da 2 (junta tudo em `app.py`; gera o `openapi.json`).
- Front em série: **5 → 6 → 7 → 8** (a 5 precisa do `openapi.json` da 3; cada uma usa os tipos, o hook e o componente da anterior).

---

### Task 1: Esquema 0017 (preferencia_usuario e grants) e gravação da preferência

**Files:**
- Create: `migrations/versions/0017_preferencia.py`, `src/radar/editais/preferencia.py`
- Modify: `src/radar/editais/modelos.py` (`CRITERIOS`, classe `PreferenciaUsuario`), `src/radar/editais/__init__.py`, `pyproject.toml` (`"radar.editais.preferencia"` e `"radar.editais.prioridade"` na lista proibida para api/cli)
- Test: `tests/integration/test_preferencia_esquema.py` (novo), `tests/integration/test_preferencia.py` (novo), `tests/unit/test_cadeia_migracoes.py`, `tests/integration/test_esquema.py` e `tests/integration/test_triagem_esquema.py` (sem mudança; têm de passar)

**Interfaces:**
- Produces:
  - `modelos.py`: `CRITERIOS = ("prazo", "aderencia", "valor", "local")` (é também a ordem padrão).
  - `PreferenciaUsuario(Base)`, `__tablename__ = "preferencia_usuario"`: `sub Text pk`, `prioridade ARRAY(Text) not null`, `atualizado_em DateTime(timezone=True) not null`. `CheckConstraint` `ck_preferencia_permutacao`: `prioridade @> ARRAY['prazo', 'aderencia', 'valor', 'local']::text[] AND cardinality(prioridade) = 4` (contém os quatro e só quatro = uma permutação), montado com `_lista_sql(CRITERIOS)`.
  - Migração `revision = "0017"`, `down_revision = "0016"`. Upgrade: `create_table`; `GRANT SELECT, INSERT, UPDATE ON preferencia_usuario TO radar_api` (o grupo já existe desde a 0016; sem `DELETE`). Downgrade: `REVOKE ALL ON preferencia_usuario FROM radar_api` dentro do `DO $$ ... IF EXISTS (pg_roles) ...` da 0016, depois `drop_table`. Docstring: o código da 08b funciona com ela aplicada; o login não muda.
  - `preferencia.py`: `ler_prioridade(sessao: Session, sub: str) -> tuple[str, ...]` (a gravada, ou `CRITERIOS` sem linha); `gravar_prioridade(sessao: Session, sub: str, prioridade: Sequence[str], agora: datetime) -> tuple[str, ...]` (`ValueError` se não for uma permutação de `CRITERIOS`; `INSERT ... ON CONFLICT (sub) DO UPDATE`; sem commit).
  - Exports em `radar.editais`: `CRITERIOS`, `PreferenciaUsuario`, `ler_prioridade`, `gravar_prioridade`.

- [ ] **Step 1: Escrever os testes que falham**

```python
# tests/integration/test_preferencia_esquema.py
# Cópias literais (testes não importam migração): LEITURA_API da 0016.
ESCRITA_API = {"triagem": {"SELECT", "INSERT", "UPDATE", "DELETE"},
               "preferencia_usuario": {"SELECT", "INSERT", "UPDATE"}}

@pytest.mark.parametrize("prioridade", [
    ["prazo", "aderencia", "valor"],
    ["prazo", "prazo", "valor", "local"],
    ["prazo", "aderencia", "valor", "local", "prazo"],
    ["prazo", "aderencia", "valor", "peso"],
])
def test_preferencia_so_aceita_permutacao(sessao, prioridade):
    # INSERT cru -> IntegrityError (savepoint por caso)

def test_grants_do_radar_api_sao_exatamente_estes(sessao):
    # information_schema.role_table_grants WHERE grantee = 'radar_api'
    assert grants == {t: {"SELECT"} for t in LEITURA_API} | ESCRITA_API

def test_radar_api_le_e_grava_preferencia_mas_nao_apaga(sessao):
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    # INSERT e UPDATE (inclusive o ON CONFLICT DO UPDATE) funcionam;
    with pytest.raises(ProgrammingError, match="permission denied"), sessao.begin_nested():
        sessao.execute(text("DELETE FROM preferencia_usuario"))

def test_downgrade_0017_volta_e_sobe_de_novo(banco_migracao):
    # upgrade head; downgrade 0016
    assert "preferencia_usuario" not in inspetor.get_table_names()
    assert "triagem" in inspetor.get_table_names()
    # upgrade head de novo sem erro

# tests/integration/test_preferencia.py
def test_sem_linha_le_a_ordem_padrao(sessao):
    assert ler_prioridade(sessao, "sub-a") == ("prazo", "aderencia", "valor", "local")

def test_gravar_cria_troca_e_e_por_usuario(sessao):
    gravar_prioridade(sessao, "sub-a", ["local", "prazo", "aderencia", "valor"], AGORA)
    gravar_prioridade(sessao, "sub-a", ["valor", "local", "prazo", "aderencia"], AGORA)
    assert ler_prioridade(sessao, "sub-a") == ("valor", "local", "prazo", "aderencia")
    assert ler_prioridade(sessao, "sub-b") == CRITERIOS

@pytest.mark.parametrize("prioridade", [[], ["prazo"], ["prazo"] * 4, [*CRITERIOS, "prazo"], ["peso", "aderencia", "valor", "local"]])
def test_gravar_recusa_o_que_nao_e_permutacao(sessao, prioridade):
    with pytest.raises(ValueError):
        gravar_prioridade(sessao, "sub-a", prioridade, AGORA)
```
`tests/unit/test_cadeia_migracoes.py`: renomear para `test_cadeia_linear_ate_a_preferencia`, com `get_heads() == ["0017"]` e `get_revision("0017").down_revision == "0016"` (mantém as antigas).

- [ ] **Step 2: Rodar e ver falhar** — Run: `uv run pytest tests/integration/test_preferencia_esquema.py tests/integration/test_preferencia.py tests/unit/test_cadeia_migracoes.py -v` — Expected: FAIL (revisão 0017 e `ler_prioridade` inexistentes).
- [ ] **Step 3: Implementar** a migração, o modelo, `preferencia.py`, os exports e as duas entradas novas do `pyproject.toml`.
- [ ] **Step 4: Rodar e ver passar** — Run: o mesmo, mais `tests/integration/test_esquema.py tests/integration/test_triagem_esquema.py` e `PYTHONIOENCODING=utf-8 uv run lint-imports` — Expected: PASS (inclusive `test_modelos_e_migracoes_sem_diferencas`).
- [ ] **Step 5: Commit** (`feat(prioridade): tabela preferencia_usuario e grants de radar_api` + trailers).

### Task 2: Ordenação por faixas (editais) e casos compartilhados com o front

**Files:**
- Create: `src/radar/editais/prioridade.py`, `frontend/src/dados/casos-prioridade.json`, `tests/integration/test_prioridade_casos.py`
- Modify: `src/radar/editais/filtro.py`, `src/radar/editais/painel.py` (docstring), `src/radar/editais/__init__.py`
- Test: `tests/unit/test_prioridade.py` (novo), `tests/integration/test_filtro.py`, `tests/unit/test_painel.py`

**Interfaces:**
- Consumes: `CRITERIOS` (Task 1); `limite_encerra_em`, `DIAS_DECIDIR`, `DIAS_RETA_FINAL` (existentes).
- Produces:
  - `prioridade.py`: `Criterio = Literal["prazo", "aderencia", "valor", "local"]`; `ORDEM_PADRAO = CRITERIOS`.
  - `@dataclass(frozen=True) class Prioridade: ordem: tuple[str, ...] = ("prazo",); uf_sede: str | None = None; valor_maximo_obra: Decimal | None = None`. `__post_init__` dá `ValueError` para critério fora de `CRITERIOS`, repetido, `valor` sem `valor_maximo_obra` ou `local` sem `uf_sede` (defesa: o `CASE` nunca recebe parâmetro nulo). `Prioridade()` dá a ordem de hoje (faixa de prazo e prazo exato).
  - `criterios_disponiveis(considerar_veredito: bool, uf_sede: str | None, valor_maximo_obra: Decimal | None) -> tuple[str, ...]`: os de `ORDEM_PADRAO` que valem (Prazo sempre; Aderência só com `considerar_veredito`; Valor e Local só com o campo).
  - `resolver_prioridade(ordem: Sequence[str] | None, considerar_veredito: bool, uf_sede: str | None, valor_maximo_obra: Decimal | None) -> Prioridade`: `None` = os disponíveis na ordem padrão; repetido → `ValueError("critério repetido: <c>")`; fora dos disponíveis → `ValueError("critério indisponível: <c>")`; ordem parcial é completada com os disponíveis que faltam, na ordem padrão.
  - `filtro.py`: `filtrar(..., recorte: Recorte = Recorte(), prioridade: Prioridade = Prioridade())`. `_FAIXAS: dict[str, Callable[[Prioridade, datetime, ColumnElement[Any]], ColumnElement[int]]]` com uma entrada por critério (os `CASE` das faixas do Global Constraints; `veredito` é a coluna do lateral ou `null()`; `uf_sede` e `valor_maximo_obra` por `literal(..., type_)` ligado). `_ordenacao(prioridade, agora, veredito) -> list[ColumnElement[Any]]` = as faixas na ordem de `prioridade.ordem`, depois `data_encerramento_proposta asc nulls last`, `fonte`, `id_na_fonte`. Substitui o `order_by` de `_montar_consulta` (o `LIMIT` continua depois). `listar_abertos` não muda.
  - `separar_painel`: sem mudança de código; a docstring passa a "na ordem da prioridade" (cada seção mantém a ordem da entrada; "Não vamos" recentes seguem por `alterado_em`).
  - `casos-prioridade.json` (o back-end é a referência; o front roda o mesmo arquivo na Task 5): `{"agora", "perfil": {"uf_sede", "valor_maximo_obra"}, "editais": [{"id", "encerramento", "veredito", "valor", "uf"}], "ordenacao": [{"nome", "ordem", "considerar_veredito", "esperado": [ids]}], "validacao": [{"nome", "ordem", "disponiveis", "erro": null | "repetido" | "indisponivel", "resolvida"}]}`. UF e valor fictícios. Precisa cobrir: cada critério em primeiro uma vez; as três faixas de prazo (7º dia 23:59 e 8º dia 00:00, 20º e 21º); veredito nulo e inapto; edital sem valor e valor igual ao máximo (cabe); UF nula; dois editais na mesma faixa em tudo, desempatados pelo prazo exato; ordem parcial completada; repetido; indisponível.
  - Exports em `radar.editais`: `Criterio`, `ORDEM_PADRAO`, `Prioridade`, `criterios_disponiveis`, `resolver_prioridade`.

- [ ] **Step 1: Escrever os testes que falham**

```python
# tests/unit/test_prioridade.py
def test_disponiveis_dependem_do_perfil():
    assert criterios_disponiveis(False, None, None) == ("prazo",)
    assert criterios_disponiveis(True, "SP", Decimal("5000000")) == CRITERIOS
    assert criterios_disponiveis(False, "SP", None) == ("prazo", "local")

def test_sem_ordem_usa_os_disponiveis_na_ordem_padrao():
    assert resolver_prioridade(None, True, None, Decimal("1")).ordem == ("prazo", "aderencia", "valor")

def test_ordem_parcial_e_completada():
    assert resolver_prioridade(["local"], True, "SP", Decimal("1")).ordem == ("local", "prazo", "aderencia", "valor")

@pytest.mark.parametrize(("ordem", "mensagem"), [
    (["prazo", "prazo"], "critério repetido: prazo"),
    (["aderencia"], "critério indisponível: aderencia"),  # perfil de exemplo
    (["valor"], "critério indisponível: valor"),          # sem valor_maximo_obra
    (["peso"], "critério indisponível: peso"),
])
def test_ordem_invalida(ordem, mensagem):
    with pytest.raises(ValueError, match=mensagem):
        resolver_prioridade(ordem, False, None, None)

def test_prioridade_recusa_local_sem_uf_sede():
    with pytest.raises(ValueError):
        Prioridade(ordem=("local",))

# tests/unit/test_painel.py
def test_secoes_mantem_a_ordem_da_entrada():
    # Decidir com b (prazo 15 dias) antes de a (prazo 3 dias) na entrada: fica [b, a]

# tests/integration/test_filtro.py
def test_prioridade_vale_antes_do_limite(sessao):
    # "longe" em SP encerra em 15 dias, "perto" em PR em 2 dias
    p = Prioridade(ordem=("local", "prazo"), uf_sede="SP")
    assert ids(filtrar(..., limite=1, prioridade=p)) == ["longe"]

def test_padrao_continua_por_prazo(sessao): ...  # Prioridade() = ordem de hoje

# tests/integration/test_prioridade_casos.py
@pytest.mark.parametrize("caso", CASOS["ordenacao"], ids=lambda c: c["nome"])
def test_ordenacao_dos_casos_compartilhados(sessao, caso):
    # registra os editais do arquivo (+ análise com o veredito quando houver) e
    # filtra com resolver_prioridade(caso["ordem"], caso["considerar_veredito"], uf, valor)
    assert [e.id_na_fonte for e in editais] == caso["esperado"]

@pytest.mark.parametrize("caso", CASOS["validacao"], ids=lambda c: c["nome"])
def test_validacao_dos_casos_compartilhados(caso): ...  # erro ou `resolvida`
```
`CASOS` lê `RAIZ / "frontend" / "src" / "dados" / "casos-prioridade.json"`.

- [ ] **Step 2: Rodar e ver falhar** — Run: `uv run pytest tests/unit/test_prioridade.py tests/unit/test_painel.py tests/integration/test_filtro.py tests/integration/test_prioridade_casos.py -v` — Expected: FAIL.
- [ ] **Step 3: Implementar.** Se algum teste antigo de `test_filtro.py` ou `test_api.py` mudar de ordem só pelo desempate novo (`fonte`, `id_na_fonte`), ajustar o teste e dizer qual no corpo do commit; nenhum deve mudar pela faixa, porque `Prioridade()` só tem Prazo.
- [ ] **Step 4: Rodar e ver passar** — o mesmo, mais `tests/integration/test_api.py tests/integration/test_exportar_exemplo.py` e `PYTHONIOENCODING=utf-8 uv run lint-imports && uv run mypy src` — Expected: PASS.
- [ ] **Step 5: Commit** (`feat(editais): ordenação por faixas da prioridade, antes do limite` + trailers).

### Task 3: API: GET/PUT /api/preferencias e ordem= na Lista e no Painel

**Files:**
- Modify: `src/radar/api/app.py`, `src/radar/api/modelos.py`, `frontend/openapi.json` (gerado)
- Test: `tests/integration/test_api.py`, `tests/integration/test_api_papel.py`, `tests/integration/test_exportar_exemplo.py`, `tests/unit/test_modelos_api.py`, `tests/unit/test_lambda_handler.py`, `tests/unit/test_openapi_atualizado.py` (sem mudança; tem de passar)

**Interfaces:**
- Consumes: `ler_prioridade`, `gravar_prioridade`, `CRITERIOS` (Task 1); `Prioridade`, `criterios_disponiveis`, `resolver_prioridade`, `filtrar(prioridade=)` (Task 2); `identidade_da_requisicao`/`IdentidadeDep`, `ler_perfil_resumo` (existentes).
- Produces (OpenAPI, que vira `api.d.ts` na Task 5):
  - `class Criterio(StrEnum)`: `prazo`, `aderencia`, `valor`, `local`.
  - `PreferenciasOut(prioridade: list[Criterio], disponiveis: list[Criterio])` (é assim que a API diz quais critérios valem).
  - `PreferenciasIn(prioridade: list[Criterio])` com `model_validator` que dá erro (422) se não for uma permutação dos quatro.
  - `GET /api/preferencias` (identidade) → `PreferenciasOut(ler_prioridade(sessao, identidade.sub), disponiveis)`. `PUT /api/preferencias` (identidade) corpo `PreferenciasIn` → grava, `commit`, log `preferencia_alterada` com `extra={"sub", "prioridade"}` → `PreferenciasOut`. O `PUT` não confere disponibilidade: guarda a ordem dos quatro.
  - `GET /api/editais` e `GET /api/painel` ganham `ordem: Annotated[list[Criterio] | None, Query()] = None` (repetível). Helper interno `prioridade_da_requisicao(resumo: ResumoDoPerfil | None, ordem: list[Criterio] | None) -> Prioridade`: `considerar_veredito = resumo is not None and not resumo.exemplo`, `uf_sede`/`valor_maximo_obra` do resumo; `ValueError` de `resolver_prioridade` → `HTTPException(422, detail=str(erro))`. `ler_perfil_resumo` passa a ser lido antes de `filtrar` nas duas rotas.
  - `ListaOut` e `PainelOut` não mudam.

- [ ] **Step 1: Escrever os testes que falham** (`tests/integration/test_api.py`; helper `_perfil_real(sessao, uf_sede="SP", valor="5000000")` grava `perfil_resumo` com `exemplo=False`; `cliente_escrita` da 08b; fixture nova `outro_cliente` = `criar_app(..., identidade_fixa=Identidade("sub-outro", "bia@exemplo.com"))`)

```python
def test_preferencias_padrao_e_disponiveis(cliente_escrita, sessao):
    assert cliente_escrita.get("/api/preferencias").json() == {
        "prioridade": ["prazo", "aderencia", "valor", "local"], "disponiveis": ["prazo"]}
    _perfil_real(sessao)
    assert cliente_escrita.get("/api/preferencias").json()["disponiveis"] == ["prazo", "aderencia", "valor", "local"]

def test_put_preferencias_grava_por_usuario(cliente_escrita, outro_cliente, sessao):
    r = cliente_escrita.put("/api/preferencias", json={"prioridade": ["local", "prazo", "aderencia", "valor"]})
    assert r.status_code == 200 and r.json()["prioridade"][0] == "local"
    assert cliente_escrita.get("/api/preferencias").json()["prioridade"][0] == "local"
    assert outro_cliente.get("/api/preferencias").json()["prioridade"][0] == "prazo"  # outro sub

@pytest.mark.parametrize("prioridade", [[], ["prazo"], ["prazo", "prazo", "valor", "local"], ["peso", "aderencia", "valor", "local"]])
def test_put_preferencias_invalida_422(cliente_escrita, prioridade): ...

@pytest.mark.parametrize("metodo", ["get", "put"])
def test_preferencias_sem_identidade_401(cliente, metodo): ...

def test_lista_com_ordem_local_primeiro(cliente_escrita, sessao):
    # SP em 15 dias, PR em 2 dias; _perfil_real(uf_sede="SP")
    r = cliente_escrita.get("/api/editais", params={"ordem": ["local", "prazo"], "limite": 1})
    assert [e["uf"] for e in r.json()["editais"]] == ["SP"]

@pytest.mark.parametrize("rota", ["/api/editais", "/api/painel"])
@pytest.mark.parametrize(("ordem", "detalhe"), [
    (["prazo", "prazo"], "critério repetido: prazo"),
    (["aderencia"], "critério indisponível: aderencia"),  # sem perfil real
])
def test_ordem_invalida_422(cliente_escrita, rota, ordem, detalhe):
    r = cliente_escrita.get(rota, params={"ordem": ordem})
    assert (r.status_code, r.json()["detail"]) == (422, detalhe)

def test_ordem_fora_do_enum_422(cliente_escrita): ...  # ordem=peso -> 422 da validação

def test_painel_ordena_dentro_de_cada_secao(cliente_escrita, sessao):
    # Decidir com PR em 3 dias e SP em 12 dias; ordem=local -> SP antes de PR
```
`tests/integration/test_api_papel.py`: grava `perfil_resumo` real antes do `SET LOCAL ROLE`; acrescenta às respostas `GET /api/editais?ordem=local&ordem=valor&ordem=aderencia&ordem=prazo`, `GET /api/painel` com a mesma ordem, `GET` e `PUT /api/preferencias`. Teste novo:
```python
def test_papel_cobre_todas_as_rotas(...):
    # rotas = {(metodo, r.path) for r in app.routes if isinstance(r, APIRoute) for metodo in r.methods}
    assert rotas == EXERCITADAS  # a mesma tabela que test_api_inteira_roda_como_radar_api percorre
```
`tests/integration/test_exportar_exemplo.py`: `test_exemplo_nao_leva_preferencia` (grava a preferência de `"sub-teste"`; `json.dumps(exportar_exemplo(...))` não contém `"sub-teste"` nem `"prioridade"`, e a ordem dos editais continua por prazo).
`tests/unit/test_lambda_handler.py`: `test_handler_get_preferencias_le_o_sub_das_claims` (monkeypatch de `radar.api.app.ler_prioridade` que registra o `sub`; claims `{"sub": "s", "email": "ana@exemplo.com"}` → 200 e `sub == "s"`); `test_handler_preferencias_sem_claims_401` (sem `authorizer`, com `RADAR_EXIGIR_IDENTIDADE=true`).
`tests/unit/test_modelos_api.py`: `test_preferencias_in_exige_os_quatro_uma_vez`.

- [ ] **Step 2: Rodar e ver falhar** — Run: `uv run pytest tests/integration/test_api.py tests/integration/test_api_papel.py tests/integration/test_exportar_exemplo.py tests/unit/test_modelos_api.py tests/unit/test_lambda_handler.py -v` — Expected: FAIL.
- [ ] **Step 3: Implementar.** Se o teste do papel acusar `permission denied`, o grant que falta vai na 0017 (Task 1) neste commit, dito no corpo; nunca um grant fora de `preferencia_usuario`.
- [ ] **Step 4: Regerar o contrato** — Run: `uv run python scripts/exportar_openapi.py` — Expected: `frontend/openapi.json` com `Criterio`, `PreferenciasOut`, `PreferenciasIn` e o parâmetro `ordem`.
- [ ] **Step 5: Rodar e ver passar** — o comando do Step 2, mais `tests/unit/test_openapi_atualizado.py tests/integration/test_cli.py` e `uv run ruff check . && uv run ruff format --check . && uv run mypy src && PYTHONIOENCODING=utf-8 uv run lint-imports` — Expected: PASS.
- [ ] **Step 6: Commit** (`feat(api): GET e PUT /api/preferencias e ordem= na lista e no painel` + trailers).

### Task 4: Infra: api_papel_proprio passa a ser true por padrão

**Files:**
- Modify: `infra/prod/variables.tf`, `infra/prod/terraform.tfvars.example`
- Test: `tests/unit/test_infra_estatico.py`

**Interfaces:**
- Produces: `variable "api_papel_proprio"` com `default = true` e descrição "A API conecta como o papel radar_api, pelo parametro database_url_api. false volta ao papel do dono (rollback)."; `terraform.tfvars.example` com `api_papel_proprio = true` e o comentário de rollback. Passo 12 do Runbook da 08b; a produção já roda com `true` pelo tfvars local, então o `plan` não muda nada.

- [ ] **Step 1: Escrever o teste que falha** — em `test_infra_estatico.py`, `test_api_le_um_parametro_so_e_comeca_no_antigo` vira `test_api_le_um_parametro_so_e_usa_o_papel_proprio`:
```python
assert "resources = [local.parametro_db_api]" in _tf("api.tf")
assert re.search(r'variable "api_papel_proprio"[^}]*default\s*=\s*true', _tf("variables.tf"), re.S)
assert re.search(r"^api_papel_proprio\s*=\s*true", _tf("terraform.tfvars.example"), re.M)
```
- [ ] **Step 2: Rodar e ver falhar** — Run: `uv run pytest tests/unit/test_infra_estatico.py -v` — Expected: FAIL no teste renomeado.
- [ ] **Step 3: Implementar** (sem `terraform`; `=` alinhados à mão).
- [ ] **Step 4: Rodar e ver passar** — o mesmo — Expected: PASS.
- [ ] **Step 5: Commit** (`chore(infra): api_papel_proprio true por padrão` + trailers; o corpo diz que a produção já roda assim e que o `plan` do controlador deve dar "No changes").

### Task 5: Front, dados: tipos, Fonte com ordem e preferências, fonteExemplo espelhado e usePrioridade

**Files:**
- Create: `frontend/src/dados/usePrioridade.ts`, `frontend/src/dados/usePrioridade.test.tsx`, `frontend/src/dados/useCarga.test.tsx`
- Modify: `frontend/src/dados/api.d.ts` (gerado), `frontend/src/dados/tipos.ts`, `frontend/src/dados/fonte.ts`, `frontend/src/dados/fonteApi.ts`, `frontend/src/dados/fonteExemplo.ts`, `frontend/src/dados/formatos.ts`, `frontend/src/dados/useCarga.ts`, `frontend/src/testes/apoio.tsx`
- Test: `frontend/src/dados/fonte.test.ts`, `frontend/src/dados/formatos.test.ts`

**Interfaces:**
- Consumes: `openapi.json` (Task 3); `casos-prioridade.json` (Task 2).
- Produces:
  - `tipos.ts`: `Criterio = components['schemas']['Criterio']`, `Preferencias = components['schemas']['PreferenciasOut']`.
  - `fonte.ts`: `Filtros` ganha `ordem?: Criterio[]`; `Fonte.painel(ordem?: Criterio[]): Promise<Painel>`; `preferencias(): Promise<Preferencias>`; `salvarPrioridade(prioridade: Criterio[]): Promise<Preferencias>`.
  - `fonteApi.ts`: `consulta()` manda `ordem` repetido; `painel(ordem)` = `/api/painel${consulta({ordem})}`; `preferencias` = `GET /api/preferencias`; `salvarPrioridade` = `PUT /api/preferencias` com corpo `{prioridade}` (pelo `escrever` da 08b; fora de 2xx → `ErroFonte(..., status)`).
  - `formatos.ts`: `ORDEM_PADRAO: readonly Criterio[] = ['prazo', 'aderencia', 'valor', 'local']`; `ROTULOS_CRITERIO: Record<Criterio, string>` = `{prazo: 'Prazo', aderencia: 'Aderência', valor: 'Valor', local: 'Local'}`; `porEmPrimeiro(ordem: readonly Criterio[], c: Criterio): Criterio[]` (os outros mantêm a ordem); `ordemAplicavel(prioridade: readonly Criterio[], disponiveis: readonly Criterio[]): Criterio[]` (a prioridade filtrada pelos disponíveis).
  - `fonteExemplo.ts`: `type PerfilOrdenacao = {considerarVeredito: boolean; ufSede: string | null; valorMaximoObra: number | null}`; `PERFIL_EXEMPLO: PerfilOrdenacao` = `{considerarVeredito: false, ufSede: <UF fictícia>, valorMaximoObra: 5_000_000}` (a UF é uma do `exemplo.json` que tem edital em Decidir, mas não o primeiro por prazo, no relógio do e2e, 26/11/2026 12:00; comentário dizendo que é fictícia e por quê); exports `disponiveisDe(p: PerfilOrdenacao): Criterio[]`, `resolverOrdem(ordem: Criterio[] | undefined, disponiveis: Criterio[]): Criterio[]` (as mesmas regras e mensagens de `resolver_prioridade`; erro → `ErroFonte('A API respondeu 422', 422)`) e `ordenarPorPrioridade<T extends EditalResumo>(editais: T[], ordem: Criterio[], perfil: PerfilOrdenacao, agora: Date): T[]` (faixas por `diasAteEncerrar <= 7 / <= 20`, desempate por prazo exato com nulo por último, depois `fonte`, depois `id_publico`). `criarFonteExemplo(agora?, dados?, perfil = PERFIL_EXEMPLO)`: `listar` e `painel` resolvem e aplicam a ordem (o painel antes de separar as seções); preferência em memória, começando em `ORDEM_PADRAO`; `preferencias()` devolve `{prioridade, disponiveis: disponiveisDe(perfil)}`; `salvarPrioridade` que não seja permutação dos quatro → `ErroFonte('A API respondeu 422', 422)` (como `PreferenciasIn`).
  - `useCarga.ts`: `useCarga<T>(carregar, chave, ativo = true)`; com `ativo` falso fica em `carregando` e não chama `carregar`; ao virar verdadeiro, carrega.
  - `usePrioridade.ts`: `type ResultadoPrioridade = 'ok' | 'erro' | 'limite' | 'obsoleto' | 'nada'`; `type UsoPrioridade = {estado: 'carregando' | 'pronto' | 'indisponivel'; ordem: Criterio[]; porEmPrimeiro(c: Criterio): Promise<ResultadoPrioridade>}`; `usePrioridade(): UsoPrioridade`. Carrega `fonte.preferencias()` uma vez; `ordem` = `ordemAplicavel(prioridade, disponiveis)` (vazia fora de `pronto`); falha ao carregar → `indisponivel`. `porEmPrimeiro` de quem já é o primeiro de `ordem` → `'nada'` sem chamada; senão aplica `porEmPrimeiro` na prioridade completa na hora, chama `salvarPrioridade`, fica com o que o servidor devolveu, e em erro volta à anterior (`429` → `'limite'`, outro → `'erro'`). Um contador descarta resposta que não é a da última chamada (`'obsoleto'`: nem aplica nem reverte).
  - `apoio.tsx`: `fonteFalsa` ganha `preferencias` (padrão `{prioridade: ['prazo', 'aderencia', 'valor', 'local'], disponiveis: ['prazo', 'aderencia', 'valor', 'local']}`) e `salvarPrioridade` (devolve `{prioridade, disponiveis}` com os mesmos disponíveis).

- [ ] **Step 1: Regerar os tipos** — Run (em `frontend/`): `npm ci && npm run contrato` — Expected: `api.d.ts` com `Criterio` e `PreferenciasOut`.

- [ ] **Step 2: Escrever os testes que falham**

```ts
// fonte.test.ts
it('api: listar e painel mandam ordem repetida', ...);  // /api/painel?ordem=local&ordem=prazo
it('api: salvarPrioridade faz PUT com o token e o corpo {prioridade}', ...);
it('api: 429 ao salvar vira ErroFonte com status 429', ...);
describe('casos de prioridade compartilhados com o back', () => {
  // para cada caso de casos-prioridade.json: ordenarPorPrioridade(..., resolverOrdem(...)) dá `esperado`;
  // para cada caso de validação: resolverOrdem lança ErroFonte 422 ou devolve `resolvida`
});
it('exemplo: Aderência não está disponível e a ordem com ela dá 422', ...);
it('exemplo: salvarPrioridade guarda em memória e recusa o que não é permutação', ...);
// formatos.test.ts
it('porEmPrimeiro põe o critério na frente e mantém os outros', () =>
  expect(porEmPrimeiro(['prazo', 'aderencia', 'valor', 'local'], 'valor')).toEqual(['valor', 'prazo', 'aderencia', 'local']));
it('ordemAplicavel tira os indisponíveis e mantém a ordem do usuário', () =>
  expect(ordemAplicavel(['local', 'aderencia', 'prazo', 'valor'], ['prazo', 'valor', 'local'])).toEqual(['local', 'prazo', 'valor']));
// useCarga.test.tsx
it('inativo fica carregando e não chama carregar; ativo carrega', ...);
// usePrioridade.test.tsx (renderHook com FonteContext de fonteFalsa)
it('expõe só os disponíveis, na ordem do usuário', ...);
it('porEmPrimeiro muda a ordem antes de o PUT responder e salva a ordem completa', ...);
  // prioridade ['local','prazo','aderencia','valor'], toque em valor -> salvarPrioridade(['valor','local','prazo','aderencia'])
it('erro volta à ordem anterior e devolve "erro"; 429 devolve "limite"', ...);
it('resposta fora de ordem não sobrescreve o último toque', ...);
it('falha da chamada antiga não reverte o último toque', ...);
it('o primeiro devolve "nada" sem chamar salvarPrioridade', ...);
it('falha ao carregar deixa "indisponivel" e ordem vazia', ...);
```

- [ ] **Step 3: Rodar e ver falhar** — Run: `npm test -- src/dados` — Expected: FAIL.
- [ ] **Step 4: Implementar.** O controle de respostas fora de ordem segue o de `useTriagem`; se o jscpd acusar cópia, extrair o trecho comum para uma função em `src/dados/` em vez de duplicar.
- [ ] **Step 5: Rodar e ver passar** — Run: `npm test && npm run lint && npm run duplicacao && npm run contrato:verificar && npx tsc --noEmit` — Expected: verde.
- [ ] **Step 6: Commit** (`feat(front): ordem e preferências na fonte, exemplo espelhado e usePrioridade` + trailers; sem arquivo guardado).

### Task 6: Front, componente PrioridadeCriterios

**Files:**
- Create: `frontend/src/componentes/PrioridadeCriterios.tsx`, `frontend/src/componentes/PrioridadeCriterios.test.tsx`
- Modify: `frontend/src/componentes.test.ts` (guardado)

**Interfaces:**
- Consumes: `Criterio`, `ROTULOS_CRITERIO` (Task 5); `ResultadoPrioridade` (Task 5).
- Produces:
  - `PrioridadeCriterios({ordem: Criterio[]; aoPorEmPrimeiro: (c: Criterio) => Promise<ResultadoPrioridade>})`: com menos de dois critérios, `null`. Senão um `HStack` com `wrap`: `Text` "Prioridade:", um `Button` `size="lg"` por critério com texto `${i + 1} ${ROTULOS_CRITERIO[c]}` e nome acessível `Pôr ${ROTULOS_CRITERIO[c]} em primeiro` (o primeiro `variant="primary"`, os outros `"secondary"`), e `Text` `supporting` "toque para pôr em primeiro". `Button`, não `ToggleButton`: sem `aria-pressed`. Tocar no primeiro não chama nada (nem fica desabilitado).
  - Aviso só de falha, pelo `useToast()` do Astryx (sem "Desfazer": tocar de novo já desfaz), `uniqueID: 'prioridade'`: `'erro'` → `{type: 'error', body: 'Não foi possível salvar a prioridade. Ela voltou ao que era.'}`; `'limite'` → `'Muitas alterações seguidas. Espere alguns segundos e tente de novo.'`.
  - `componentes.test.ts`: `COMPONENTES` ganha `'PrioridadeCriterios.tsx'` depois de `'PrecosReferencia.tsx'`.

- [ ] **Step 1: Confirmar o Astryx** — Run: `npx astryx component Button` — Expected: a prop do nome acessível (`aria-label` ou equivalente) e `variant`; usar a que existir.
- [ ] **Step 2: Escrever os testes que falham** (`PrioridadeCriterios.test.tsx`, `renderizar` do `apoio.tsx`)

```ts
it('mostra os critérios numerados, com o nome para leitor de tela', ...);
  // getAllByRole('button').map(nome) == ['Pôr Prazo em primeiro', 'Pôr Valor em primeiro', 'Pôr Local em primeiro']; getByText('1 Prazo')
it('nenhum botão tem aria-pressed', ...);
it('tocar em Local chama aoPorEmPrimeiro("local")', ...);
it('tocar no primeiro não chama nada', ...);
it('com um critério só não mostra a linha', ...);  // queryByText('Prioridade:') nulo
it('erro avisa "Não foi possível salvar a prioridade. Ela voltou ao que era."', ...);
it('429 avisa para esperar', ...);
```
`componentes.test.ts` passa a esperar `PrioridadeCriterios.tsx`.

- [ ] **Step 3: Rodar e ver falhar** — Run: `npm test -- src/componentes` — Expected: FAIL.
- [ ] **Step 4: Implementar.**
- [ ] **Step 5: Rodar e ver passar** — Run: `npm test && npm run lint && npm run duplicacao && npm run contrato:verificar && npx tsc --noEmit` — Expected: verde.
- [ ] **Step 6: Commit** (trailer do contrato por causa de `componentes.test.ts`):

```bash
git add frontend/src/componentes/PrioridadeCriterios.tsx frontend/src/componentes/PrioridadeCriterios.test.tsx frontend/src/componentes.test.ts
git commit -m "feat(front): PrioridadeCriterios, tocar para pôr em primeiro" -m "Contrato-Front: aprovado
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_012v6r8uz1aiPHNQoDZ66AVf"
```

### Task 7: Front, páginas: prioridade no Painel e na Lista

**Files:**
- Modify: `frontend/src/paginas/Painel.tsx`, `frontend/src/paginas/Painel.test.tsx`, `frontend/src/paginas/Lista.tsx`, `frontend/src/paginas/Lista.test.tsx`

**Interfaces:**
- Consumes: `usePrioridade`, `UsoPrioridade`, `useCarga(..., ativo)` (Task 5); `PrioridadeCriterios` (Task 6).
- Produces:
  - `Painel`: `usePrioridade()` em `PainelCarregado`; `ordem = prioridade.ordem.length > 0 ? prioridade.ordem : undefined`; `useCarga(() => fonte.painel(ordem), \`painel|${ordem?.join(',') ?? ''}\`, prioridade.estado !== 'carregando')`. `PrioridadeCriterios` logo abaixo dos contadores (e do aviso de aderência), antes das seções. Os contadores e seus links não mudam.
  - `Lista`: o mesmo, com `fonte.listar({...filtros, ordem})` e a chave `${texto}|${ordem}`; `PrioridadeCriterios` depois do "Mostrar os que não vamos". A ordem **não** vai para a URL (é preferência, não filtro); "Mostrar todos" não a mexe.

- [ ] **Step 1: Escrever os testes que falham**

```ts
// Painel.test.tsx
it('painel_pede_a_ordem_da_preferencia_so_com_os_disponiveis', ...);
  // preferencias -> {prioridade: ['local','prazo','aderencia','valor'], disponiveis: ['prazo','valor','local']}
  // painel chamado uma vez, com ['local','prazo','valor']
it('painel_por_em_primeiro_recarrega_com_a_ordem_nova', ...);
  // clica 'Pôr Valor em primeiro' -> salvarPrioridade(['valor','local','prazo','aderencia']); painel(['valor','local','prazo'])
it('painel_erro_ao_salvar_volta_a_ordem_e_avisa', ...);  // salvarPrioridade rejeita ErroFonte 500
it('painel_sem_preferencias_carrega_na_ordem_do_servidor', ...);
  // preferencias rejeita -> painel(undefined); queryByRole('button', {name: /^Pôr /}) nulo
// Lista.test.tsx
it('lista_manda_a_ordem_junto_com_os_filtros', ...);  // listar recebeu {..., ordem: ['prazo','aderencia','valor','local']}
it('lista_ordem_nao_entra_na_url', ...);              // depois do toque, o endereço não tem "ordem"
```

- [ ] **Step 2: Rodar e ver falhar** — Run: `npm test -- src/paginas` — Expected: FAIL.
- [ ] **Step 3: Implementar.**
- [ ] **Step 4: Rodar e ver passar** — Run: `npm test && npm run lint && npm run duplicacao && npm run contrato:verificar && npx tsc --noEmit && npm run build` — Expected: verde.
- [ ] **Step 5: Commit** (`feat(front): prioridade no painel e na lista` + trailers; sem arquivo guardado).

### Task 8: E2E da prioridade, container Linux e documentação da 08c

**Files:**
- Create: `frontend/e2e/prioridade.spec.ts`
- Modify: `docs/etapas/08-painel.md`, `docs/videos/08-painel.md`, `docs/checklist.md`
- Screenshots: `frontend/e2e/__screenshots__/` não mudam (o `shell.spec.ts` só fotografa o `banner` e a gaveta).

**Interfaces:**
- Consumes: app completo com `VITE_FONTE=exemplo` (Tasks 5 a 7); `PERFIL_EXEMPLO.ufSede` (Task 5); relógio de `e2e/relogio.ts` (26/11/2026 12:00).

- [ ] **Step 1: Escrever os e2e** (`prioridade.spec.ts`; o exemplo guarda em memória, então cada teste parte do zero com `page.goto`)

```ts
test('painel mostra Prazo, Valor e Local, sem Aderência no perfil de exemplo', ...);
  // botões 'Pôr Prazo em primeiro', 'Pôr Valor em primeiro', 'Pôr Local em primeiro'; nenhum 'Pôr Aderência em primeiro';
  // nenhum deles com atributo aria-pressed
test('Pôr Local em primeiro reordena os botões e os cartões de Decidir', ...);
  // antes: primeiro cartão de Decidir não é da UF de PERFIL_EXEMPLO; clica; textos '1 Local', '2 Prazo', '3 Valor';
  // primeiro cartão de Decidir passa a ser dessa UF
test('tocar no primeiro não muda nada', ...);
test('a prioridade vale na Lista e continua depois de navegar', ...);
  // no Painel põe Local em primeiro; vai a 'Editais' pelo menu; '1 Local' e o primeiro cartão da UF
test('botões de prioridade com pelo menos 36 px de altura', ...);
  // projeto celular, (pointer: coarse) confirmado como em triagem.spec.ts; boundingBox().height >= 36
```
O `painel e lista não passam da largura da tela` da 08a continua cobrindo a linha nova em 390 px.

- [ ] **Step 2: Rodar o e2e no container Linux do CI** (Runbook, "E2E e screenshots"). Expected: a suíte passa nos dois projetos **sem** `--update-snapshots`. Se o screenshot do shell falhar, é bug desta fase (ela não toca o `banner`).

- [ ] **Step 3: Documentação**
  - `docs/etapas/08-painel.md`: título "Etapa 8: painel (08a leitura, 08b triagem, 08c prioridade)"; 08a e 08b ficam; "O que foi feito (08c)" (tabela `preferencia_usuario` por `sub` e grants pela 0017, `GET/PUT /api/preferencias` com `disponiveis`, `ordem=` validada e `ORDER BY` de dicionário fixo antes do `LIMIT`, faixas, `PrioridadeCriterios` e `usePrioridade` otimista, casos compartilhados com o `fonteExemplo`, `api_papel_proprio` true por padrão); "Decisões da 08c" (as rulings deste plano: preferência guarda os quatro, `ordem` parcial completada, sem `ordem` = padrão disponível e não a preferência, `disponiveis` só em `/api/preferencias`, a ordem fora da URL, linha some com menos de dois critérios ou sem preferência, sem "Desfazer", perfil fictício do exemplo com UF e valor, prazo vencido na faixa de 7 dias com `todos=true`, alvo de toque como na 08b); "Deploy da 08c" (aponta para o Runbook deste plano); tira "O que fica para 08c"; "Perguntas de entrevista (08c)" (5: por que faixas e não prazo exato primeiro, por que o `ORDER BY` sai de um dicionário e não do texto da requisição, por que a ordem vai na requisição e o servidor decide, por que a preferência é por `sub` e não por e-mail, como o arquivo de casos mantém o exemplo igual ao back).
  - `docs/videos/08-painel.md`: seção "# Prioridade (08c)" no formato das outras: gancho ("o prazo desempatava tudo"), faixas, `ORDER BY` de lista fechada e o 422, toque otimista com resposta fora de ordem, casos compartilhados.
  - `docs/checklist.md`, em "## Painel (etapa 8)": `- [ ] 08c: prioridade configurável.` vira `[x]` com `migrations/versions/0017_preferencia.py`, `src/radar/editais/prioridade.py`, `src/radar/api/app.py`, `frontend/src/componentes/PrioridadeCriterios.tsx` e "Vídeo: a gravar (`docs/videos/08-painel.md`)"; "Deploy da 08b" vira `[x]` (em produção, com `api_papel_proprio = true`); item aberto novo: "Deploy da 08c: 0017 no Neon antes do merge, grants conferidos como `radar_api_lambda` (Runbook do plano 08c)".

- [ ] **Step 4: Verificação completa**

Run (raiz): `uv run ruff check . && uv run ruff format --check . && uv run mypy src && PYTHONIOENCODING=utf-8 uv run lint-imports && uv run pytest -v`
Run (`frontend/`): `npm test && npm run lint && npm run duplicacao && npm run contrato:verificar && npm run contrato && git diff --exit-code src/dados/api.d.ts && npx tsc --noEmit && npm run build`
Expected: tudo verde; `git diff` do `api.d.ts` vazio.

- [ ] **Step 5: Commits** (dois, para o trailer ficar só no que toca `e2e/`):

```bash
git add frontend/e2e
git commit -m "test(front): e2e da prioridade no painel e na lista" -m "Contrato-Front: aprovado
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_012v6r8uz1aiPHNQoDZ66AVf"
git add docs/etapas/08-painel.md docs/videos/08-painel.md docs/checklist.md
git commit -m "docs(painel): etapa 08c, roteiro do vídeo e checklist" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_012v6r8uz1aiPHNQoDZ66AVf"
```

---

## Runbook do controlador

Não é task: só o controlador (com o Augusto) faz isto, fora dos worktrees das tasks.

### Antes do merge (o banco tem de estar pronto antes da imagem nova)

O código novo lê `preferencia_usuario` em `/api/preferencias`; o código da 08b, em produção, não a lê e funciona com a 0017 aplicada.

1. `terraform fmt -check -recursive infra` na branch.
2. Aplicar a 0017 no Neon com a URL do dono (`alembic upgrade head`); conferir `alembic current` = `0017`.
3. Conferir como `radar_api_lambda`, pela URL do pooler lida sem eco (`read -rs URL`, depois `psql "$URL"`; a senha nunca entra em texto de comando): `SELECT count(*) FROM preferencia_usuario` funciona; `BEGIN; INSERT INTO preferencia_usuario VALUES ('teste', ARRAY['prazo','aderencia','valor','local'], now()); UPDATE preferencia_usuario SET atualizado_em = now() WHERE sub = 'teste'; ROLLBACK;` funciona; `DELETE FROM preferencia_usuario`, `INSERT INTO edital ...` e `SELECT 1 FROM outbox` dão `permission denied`; `BEGIN; INSERT INTO triagem ...; ROLLBACK;` continua funcionando.
4. Conferir a API em produção (código da 08b): `/api/editais` e `/api/painel` 200 e um toque de triagem com desfazer no site.
5. E2E no container (abaixo), se a Task 8 não o tiver rodado nesta mesma cabeça.

### Merge e conferências

6. Merge do PR; o workflow troca as imagens.
7. No site com login: `/api/preferencias` 200 com `disponiveis` coerente com o perfil (Aderência só se `perfil_exemplo: false`; Valor e Local só se o perfil real tiver os campos); tocar num critério reordena os botões e os cartões; recarregar mantém; outro aparelho do mesmo usuário vê a mesma ordem; outro usuário continua na padrão.
8. `/api/editais?ordem=prazo&ordem=prazo` dá 422; nos logs da `radar-api`, `preferencia_alterada` com `sub` e sem e-mail; nenhum `permission denied`.
9. `terraform plan` com o tfvars local (que já tem `api_papel_proprio = true`) **e fixando a imagem do coletor**: o deploy registra o `radar-coletor` fora do Terraform, então leia a tag da última revisão com `aws ecs describe-task-definition --task-definition radar-coletor --query 'taskDefinition.containerDefinitions[0].image'` (o que vem depois de `:`) e rode `terraform plan -var tag_coletor=<essa tag>`. Esperado: só os itens sem efeito já conhecidos, sem troca da imagem do coletor. Nunca aplicar um plano que mude a imagem do coletor para `bootstrap` (nem para outra tag); se o plano mostrar algo fora disso, parar. Se o perfil real ainda não tiver `uf_sede` ou `valor_maximo_obra`, combinar com o Augusto pôr no perfil do S3 e rodar `radar recomparar` (como no Deploy da 08a) para Valor e Local aparecerem.
10. Volta atrás: reverter o PR; a 0017 fica (o código antigo a ignora). Só se precisar tirar a tabela: `alembic downgrade 0016`.

### E2E e screenshots (o mesmo método da 08b)

No PowerShell, na raiz do worktree, com o `node_modules` do Windows fora do container:

```powershell
docker run --rm -v "${PWD}:/repo" mcr.microsoft.com/playwright:v1.65.1-noble bash -c "cp -r /repo/frontend /tmp/f && cd /tmp/f && rm -rf node_modules && npm ci && npx playwright test"
```

Expected: passa nos projetos celular e desktop sem `--update-snapshots`. Regerar screenshot só se a mudança for intencional (não deve haver nesta fase), com o comando de regerar do plano 08b, e abrir cada PNG antes de commitar.
