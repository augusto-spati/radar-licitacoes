# Etapa 08b: triagem — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Triagem compartilhada de um toque (Avaliando, Vamos participar, Não vamos), com desfazer por 10 s e quem fez, gravada pela primeira rota de escrita da API sob identidade do token e um papel de banco próprio; o Painel ganha Reta final, Acompanhando e Não vamos (recentes), e a Lista filtra por triagem.

**Architecture:** `radar.editais` ganha a tabela `triagem` (modelo `Triagem`, sem FK para `edital`), `editais/triagem.py` (gravar e apagar), a triagem no resumo por `LEFT JOIN` e o recorte por triagem; `editais/painel.py` passa a cinco seções. A migração 0016 cria o grupo `radar_api` (NOLOGIN) e os grants; o login com senha é do controlador, fora do repositório. A API lê a identidade das claims do JWT que o API Gateway pôs no evento (`request.scope["aws.event"]`, via Mangum) e expõe `PUT`/`DELETE /api/triagem/{id_publico:path}`. O front ganha `useTriagem` (otimista, com reversão), o componente `TriagemEdital` (fora do link do cartão) e o `Toast` do Astryx para o desfazer.

**Tech Stack:** Python 3.13, SQLAlchemy 2, Alembic, FastAPI/Pydantic, Mangum 0.22, pytest + testcontainers (Postgres 17); Terraform (só editado nas tasks; plan/apply do controlador); React 19 + Vite + Astryx 0.7.17, Vitest, Playwright 1.65.1.

**Spec:** `docs/superpowers/specs/2026-11-28-painel-design.md`, só a fase 08b: "Triagem (fase 08b)", "Back-end 08b", "Filtros da Lista" (`triagem=`, `nao_vamos=`), linhas 08b do inventário, o item 2 de "Fases e ordem" e, na "Tela", as seções Reta final / Acompanhando / Não vamos e os botões de triagem. A 08a está pronta (`docs/etapas/08-painel.md`); prioridade e `preferencia_usuario` são da 08c e ficam fora.

## Global Constraints

- Repositório público: nada do perfil real, da empresa, de e-mail real nem de senha no código, nos exemplos, nos testes ou nos docs. E-mails de teste são `@exemplo.com`.
- Qualidade Python = comandos do CI: `uv run ruff check .`, `uv run ruff format --check .`, `uv run mypy src`, `PYTHONIOENCODING=utf-8 uv run lint-imports`, `uv run pytest -v` (integração sobe Postgres 17 por testcontainers; precisa do Docker).
- Import-linter: `coleta`, `editais`, `analise`, `precos` independentes; `api`/`cli` importam só a raiz dos pacotes. `radar.editais.triagem` entra em `forbidden_modules` do contrato "api e cli importam só a raiz" em `pyproject.toml`. `Triagem` mora em `radar.editais` (a filtragem a junta direto, sem `table()`).
- Fuso: `data_encerramento_proposta` é Brasília **sem fuso**; `triagem.alterado_em` é `timestamptz` e sai da API por `iso_com_fuso`. Janelas de dias são as de `limite_encerra_em(agora, dias)` (dias de calendário de Brasília), para seção, contador e Lista darem o mesmo número.
- Neon derruba sessão ociosa em transação: a rota de escrita faz a gravação curta e `commit` na mesma requisição; nada de rede no meio.
- Segurança da escrita: identidade só das claims do JWT validado pelo API Gateway (`requestContext.authorizer.jwt.claims`, `sub` e `email`), nunca de cabeçalho. Com `RADAR_EXIGIR_IDENTIDADE=true`, escrita sem claims é 401 e a identidade fixa é ignorada. A identidade fixa `local` só existe no `radar api` (127.0.0.1). Log de triagem leva `sub`, nunca o e-mail.
- A API nunca devolve o e-mail inteiro: `alterado_por` sai como a parte antes do `@` (ou `local`).
- Banco: a senha do papel de login nunca entra no repositório, em log, em teste ou em mensagem de commit. A migração só cria o grupo `radar_api` NOLOGIN e os grants.
- Terraform: as tasks só editam `.tf` (formatado à mão no estilo do `terraform fmt`: `=` alinhados no bloco) e os testes estáticos de `tests/unit/test_infra_estatico.py`. Nenhum implementador roda `terraform` (nem `init`, `fmt`, `validate`, `plan` ou `apply`); quem roda é o **controlador**, no Runbook. Nenhuma chamada à AWS nem ao Neon de produção nas tasks.
- Front (`frontend/CLAUDE.md`, contrato obrigatório): sem HTML cru fora de `src/componentes/base/`, sem `style`/`className`, sem dependência nova, dados por `useFonte`/`useCarga`, datas por `src/dados/formatos.ts`, jscpd com threshold 0, filtros na URL, textos em pt-BR, cabe em 390 px sem rolagem horizontal, botões com texto e área de toque de 44 px. Antes de usar um componente Astryx: `npx astryx component <Nome>` (ToggleButtonGroup, ToggleButton, Toast, TextInput ou TextArea, LayerProvider).
- Estilo do front: sem config de prettier no repo; o código segue `--single-quote --no-bracket-spacing --print-width 100 --arrow-parens avoid`. Se rodar prettier, só `npx prettier@3 --check` com essas opções, sem dependência nem arquivo de config.
- Verificação do front (dentro de `frontend/`, depois de `npm ci`): `npm test`, `npm run lint`, `npm run duplicacao`, `npm run contrato:verificar`, `npx tsc --noEmit`, `npm run build`.
- Trailer `Contrato-Front: aprovado` (inventário 08b do spec) só nos commits que tocam `frontend/src/componentes.test.ts` (entrada `TriagemEdital.tsx`) e `frontend/e2e/`. Nada de guardado fora disso (nem `package.json`, `eslint.config.js`, `.jscpd.json`, `Shell.tsx`, `rotas.tsx`, `CLAUDE.md`, workflows). `App.tsx` não é guardado.
- Todo commit termina com o bloco de trailers (o `Contrato-Front` entra no mesmo bloco, quando couber):
  ```
  Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
  Claude-Session: https://claude.ai/code/session_012v6r8uz1aiPHNQoDZ66AVf
  ```
- Sem push, sem `git stash` sem nome, sem subagente que faça push. Migração no Neon, papel de login, SSM, `terraform apply` e deploy são do controlador (Runbook), não das tasks.

## Review Focus

1. Dois toques rápidos no mesmo edital (Avaliando e logo Vamos participar), com as respostas chegando fora de ordem: fica na tela o último toque; a resposta velha não sobrescreve nem reverte o estado novo (Task 6).
2. A API falha ou responde 429 ao marcar "Não vamos": o cartão volta ao estado anterior e reaparece, e o aviso diz o que aconteceu; o "Desfazer" que falha também volta e avisa (Tasks 6, 7).
3. Edital da Sanepar com `/` no id (`sanepar~OE-345/26`, chegando como `/` ou `%2F`): `PUT` e `DELETE` acham o edital pela Lambda, e o front manda a barra como separador (Tasks 4, 5, 6).
4. Rota de escrita sem claims na Lambda (`exigir_login` desligado no Terraform, ou claims sem `email`): 401 mesmo com identidade fixa configurada; as rotas de leitura continuam 200 (Tasks 4, 5).
5. Depois de triar, os contadores batem com a Lista filtrada: Decidir e novos não contam triados, abertos não conta "Não vamos", reta final = `encerra_em_dias=7&triagem=participar&triagem=avaliando` (Tasks 3, 5, 8).

## Ordem e paralelismo

- **Task 1** e **Task 4** começam juntas, em worktrees separados (arquivos disjuntos: 1 = `migrations/`, `editais/modelos.py`, testes de esquema; 4 = `api/identidade.py`, `comum/`, `infra/prod/`, testes unitários de infra e do handler).
- **Task 2** depois da 1. **Task 3** depois da 2 (usa `EditalResumo.triagem`). A 4 pode correr ao lado da 2 e da 3.
- **Task 5** depois de 2, 3 e 4 (junta tudo em `app.py`). Arquivo compartilhado: `pyproject.toml` só é tocado pela 2.
- Front em série: **6 → 7 → 8 → 9** (cada uma usa os tipos, o hook e o componente da anterior; a 6 precisa do `openapi.json` da 5).

---

### Task 1: Esquema 0016 (tabela triagem, grupo radar_api e grants)

**Files:**
- Create: `migrations/versions/0016_triagem.py`
- Modify: `src/radar/editais/modelos.py` (classe nova `Triagem`), `src/radar/editais/__init__.py` (exporta `Triagem`)
- Test: `tests/integration/test_triagem_esquema.py` (novo), `tests/unit/test_cadeia_migracoes.py`, `tests/integration/test_esquema.py` (sem mudança; tem de passar)

**Interfaces:**
- Produces:
  - `ESTADOS_TRIAGEM = ("avaliando", "participar", "nao_vamos")` e `MOTIVO_MAX = 200` em `editais/modelos.py`.
  - `Triagem(Base)`, `__tablename__ = "triagem"`: `fonte Text pk`, `id_na_fonte Text pk`, `estado Text not null`, `motivo Text null`, `alterado_por Text not null`, `alterado_em DateTime(timezone=True) not null`. `CheckConstraint`s: `ck_triagem_estado` (`estado IN (...)` via `_lista_sql`), `ck_triagem_motivo_curto` (`motivo IS NULL OR char_length(motivo) <= 200`), `ck_triagem_motivo_so_nao_vamos` (`motivo IS NULL OR estado = 'nao_vamos'`). **Sem FK** para `edital`: triagem de edital que sumiu fica guardada.
  - Migração `revision = "0016"`, `down_revision = "0015"`. Upgrade: `create_table`; depois um bloco `DO $$ ... $$` que cria `radar_api NOLOGIN` se não existir em `pg_roles`; `GRANT USAGE ON SCHEMA public TO radar_api`; `GRANT SELECT ON <LEITURA_API> TO radar_api`; `GRANT SELECT, INSERT, UPDATE, DELETE ON triagem TO radar_api`. Downgrade: `REVOKE ALL ON <LEITURA_API>, triagem FROM radar_api` (só se o papel existir), `REVOKE USAGE ON SCHEMA`, `drop_table`. **Não** dá `DROP ROLE` (o papel é do cluster e pode ter grants em outro banco).
  - `LEITURA_API` (tupla na migração, o que a API lê hoje): `edital`, `analise_edital`, `documento_edital`, `perfil_resumo`, `coleta_janela`, `coleta_retrato`, `resultado_item`, `resultado_busca`, `resultado_externo`, `preco_item`, `planilha_edital`. Fora, de propósito: `outbox`, `pagina_bruta`, `trava_fonte`, `historico_carga`, `resposta_llm`, `gasto_planilha`, `alembic_version`. A Task 5 prova a lista rodando a API inteira como `radar_api`; se faltar uma tabela de leitura, ela entra aqui (nunca uma das de fora).

- [ ] **Step 1: Escrever os testes que falham**

Em `tests/integration/test_triagem_esquema.py`:
```python
def test_triagem_recusa_estado_e_motivo_invalidos(sessao):
    # INSERT cru com estado "talvez" -> IntegrityError (savepoint por caso)
    # motivo de 201 caracteres com nao_vamos -> IntegrityError
    # motivo com estado "participar" -> IntegrityError
    # motivo de 200 caracteres com nao_vamos -> grava
    ...


def test_triagem_sem_edital_fica_guardada(sessao):
    # INSERT de triagem para ("pncp", "nao-existe") grava (sem FK)
    ...


def test_radar_api_le_o_que_a_api_le(sessao):
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    for tabela in LEITURA_API:  # cópia literal da tupla da 0016
        sessao.execute(text(f"SELECT 1 FROM {tabela} LIMIT 1"))


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO edital (fonte) VALUES ('x')",
        "UPDATE perfil_resumo SET exemplo = true",
        "SELECT 1 FROM outbox",
        "SELECT 1 FROM pagina_bruta",
        "DELETE FROM analise_edital",
    ],
)
def test_radar_api_nao_escreve_fora_de_triagem_nem_le_o_interno(sessao, sql):
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    with pytest.raises(ProgrammingError, match="permission denied"), sessao.begin_nested():
        sessao.execute(text(sql))


def test_radar_api_escreve_em_triagem(sessao):
    # SET LOCAL ROLE radar_api; INSERT, UPDATE e DELETE em triagem sem erro
    ...


def test_downgrade_0016_volta_e_sobe_de_novo(banco_migracao):
    # upgrade head; downgrade 0015
    assert "triagem" not in inspetor.get_table_names()
    # upgrade head de novo sem erro (o grupo já existe: o DO não falha)
```
A lista no teste é uma cópia literal de `LEITURA_API` (testes não importam migração).
Em `tests/unit/test_cadeia_migracoes.py`: renomear para `test_cadeia_linear_ate_a_triagem`, com `script.get_heads() == ["0016"]` e `script.get_revision("0016").down_revision == "0015"` (mantém as asserções antigas).

- [ ] **Step 2: Rodar e ver falhar**

Run: `uv run pytest tests/integration/test_triagem_esquema.py tests/unit/test_cadeia_migracoes.py -v`
Expected: FAIL (revisão 0016 inexistente, tabela e papel ausentes).

- [ ] **Step 3: Implementar** a migração e o modelo. Os grants vão como `op.execute` com os nomes de tabela da tupla (constantes do código, não entrada de usuário). O `DO` de criação do papel: `IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'radar_api') THEN CREATE ROLE radar_api NOLOGIN; END IF;`. Docstring da migração diz que o login com senha é criado pelo controlador como membro de `radar_api`.

- [ ] **Step 4: Rodar e ver passar**

Run: `uv run pytest tests/integration/test_triagem_esquema.py tests/unit/test_cadeia_migracoes.py tests/integration/test_esquema.py tests/integration/test_painel_esquema.py -v`
Expected: PASS (inclusive `test_modelos_e_migracoes_sem_diferencas`).

- [ ] **Step 5: Commit** (`git add migrations/versions/0016_triagem.py src/radar/editais/modelos.py src/radar/editais/__init__.py tests/integration/test_triagem_esquema.py tests/unit/test_cadeia_migracoes.py`; mensagem `feat(triagem): tabela triagem e grupo radar_api com grants mínimos` + trailers).

### Task 2: Gravar e apagar a triagem, triagem no resumo e recorte da Lista (editais)

**Files:**
- Create: `src/radar/editais/triagem.py`
- Modify: `src/radar/editais/filtro.py`, `src/radar/editais/__init__.py`, `pyproject.toml` (`"radar.editais.triagem"` na lista proibida para api/cli)
- Test: `tests/integration/test_triagem.py` (novo), `tests/integration/test_filtro.py`

**Interfaces:**
- Consumes: `Triagem`, `ESTADOS_TRIAGEM`, `MOTIVO_MAX` (Task 1).
- Produces:
  - `triagem.py`: `EstadoTriagem = Literal["avaliando", "participar", "nao_vamos"]`; `@dataclass(frozen=True) class TriagemResumo: estado: str; motivo: str | None; alterado_por: str; alterado_em: datetime`.
  - `gravar_triagem(sessao: Session, fonte: str, id_na_fonte: str, estado: str, motivo: str | None, alterado_por: str, agora: datetime) -> TriagemResumo | None`: `None` se o edital não existe em `edital`; `ValueError` para estado fora de `ESTADOS_TRIAGEM`, motivo acima de 200 ou motivo fora de `nao_vamos`; motivo só de espaços vira `None`; `INSERT ... ON CONFLICT (fonte, id_na_fonte) DO UPDATE` (último a gravar vence); sem commit.
  - `apagar_triagem(sessao: Session, fonte: str, id_na_fonte: str) -> bool`: `False` se o edital não existe; senão apaga (se houver) e devolve `True`; sem commit.
  - `filtro.py`: `EditalResumo` ganha `triagem: TriagemResumo | None` (sem default; `_campos_resumo` preenche de colunas `triagem_estado`, `triagem_motivo`, `triagem_alterado_por`, `triagem_alterado_em`). As três consultas (`filtrar`, `obter_edital`, `listar_abertos`) partem de `_origem(lateral) -> FromClause` = `edital LEFT JOIN triagem ON (fonte, id_na_fonte)` mais o lateral da análise quando houver (substitui `_com_analise`).
  - `FiltroTriagem = Literal["avaliando", "participar", "nao_vamos", "sem"]`; `Recorte` ganha `triagens: frozenset[str] = frozenset()` e `incluir_nao_vamos: bool = False`. Regra: com `triagens`, `estado IN (...)` (com `sem` casando `estado IS NULL`); sem `triagens` e sem `incluir_nao_vamos`, `estado IS DISTINCT FROM 'nao_vamos'` (o padrão esconde "Não vamos"); `incluir_nao_vamos` sem `triagens` traz tudo.

- [ ] **Step 1: Escrever os testes que falham** (`AGORA = 26/11/2026 12:00 Brasília`; reusa `_registro` de `test_filtro.py`)

```python
# tests/integration/test_triagem.py
def test_gravar_cria_e_depois_troca_a_mesma_linha(sessao):
    gravar_triagem(sessao, "pncp", ID, "avaliando", None, "a@exemplo.com", AGORA)
    lido = gravar_triagem(
        sessao, "pncp", ID, "participar", None, "b@exemplo.com", AGORA + timedelta(minutes=1)
    )
    assert (lido.estado, lido.alterado_por) == ("participar", "b@exemplo.com")
    assert sessao.scalar(select(func.count()).select_from(Triagem)) == 1


def test_gravar_em_edital_inexistente_devolve_none(sessao):
    assert (
        gravar_triagem(sessao, "pncp", "nao-existe", "avaliando", None, "a@exemplo.com", AGORA)
        is None
    )


@pytest.mark.parametrize(
    ("estado", "motivo"), [("talvez", None), ("nao_vamos", "x" * 201), ("participar", "caro")]
)
def test_gravar_recusa_estado_ou_motivo_invalido(sessao, estado, motivo):
    with pytest.raises(ValueError):
        gravar_triagem(sessao, "pncp", ID, estado, motivo, "a@exemplo.com", AGORA)


def test_motivo_em_branco_vira_nulo(sessao): ...  # "   " -> None
def test_apagar_volta_a_sem_triagem_e_e_idempotente(sessao):
    assert apagar_triagem(sessao, "pncp", ID) is True  # sem triagem: ainda True
    assert apagar_triagem(sessao, "pncp", "nao-existe") is False


# tests/integration/test_filtro.py (acrescentar)
def test_resumo_traz_a_triagem(sessao):
    assert resumo.triagem == TriagemResumo("participar", None, "a@exemplo.com", AGORA)


def test_lista_esconde_nao_vamos_por_padrao(sessao):
    assert ids(Recorte()) == ["sem/2026", "participar/2026"]
    assert ids(Recorte(incluir_nao_vamos=True)) == ["sem/2026", "participar/2026", "nao/2026"]


def test_recorte_por_triagem_e_sem(sessao):
    assert ids(Recorte(triagens=frozenset({"sem"}))) == ["sem/2026"]
    assert ids(Recorte(triagens=frozenset({"nao_vamos"}))) == ["nao/2026"]


def test_obter_edital_traz_a_triagem_mesmo_nao_vamos(sessao): ...
```

- [ ] **Step 2: Rodar e ver falhar** — Run: `uv run pytest tests/integration/test_triagem.py tests/integration/test_filtro.py -v` — Expected: FAIL (`gravar_triagem`, `Recorte.triagens` não existem).
- [ ] **Step 3: Implementar** `triagem.py`, a junção em `filtro.py` e os exports (`EstadoTriagem`, `FiltroTriagem`, `TriagemResumo`, `gravar_triagem`, `apagar_triagem`).
- [ ] **Step 4: Rodar e ver passar** — Run: `uv run pytest tests/integration/test_triagem.py tests/integration/test_filtro.py tests/integration/test_multifonte.py tests/integration/test_exportar_exemplo.py tests/integration/test_cli_analisar.py -v` e `PYTHONIOENCODING=utf-8 uv run lint-imports` — Expected: PASS.
- [ ] **Step 5: Commit** (`src/radar/editais/triagem.py`, `filtro.py`, `__init__.py`, `pyproject.toml`, testes; `feat(editais): gravar triagem, triagem no resumo e recorte por triagem` + trailers).

### Task 3: Painel em cinco seções (editais, função pura)

**Files:**
- Modify: `src/radar/editais/painel.py`, `src/radar/editais/__init__.py`
- Test: `tests/unit/test_painel.py`

**Interfaces:**
- Consumes: `EditalResumo.triagem`, `TriagemResumo` (Task 2).
- Produces:
  - `DIAS_RETA_FINAL = 7`, `LIMITE_NAO_VAMOS = 5`; `ChaveSecao = Literal["reta_final", "decidir", "acompanhando", "mais_adiante", "nao_vamos"]`.
  - `Painel` ganha `reta_final: int` (campos: `secoes, reta_final, decidir, novos, abertos`).
  - `separar_painel(editais, agora, considerar_veredito, limite_secao=LIMITE_SECAO) -> Painel` (mesma assinatura). Seções sempre nesta ordem: `reta_final` (participar/avaliando com prazo antes de `limite_encerra_em(agora, 7)`), `decidir` (sem triagem, antes de `limite_encerra_em(agora, 20)`), `acompanhando` (participar/avaliando, o resto), `mais_adiante` (sem triagem, o resto), `nao_vamos` (todos os `nao_vamos` da base em `total`; `editais` = os 5 de `alterado_em` mais novo, nessa ordem). As outras seções seguem a ordem de prazo da entrada. Com `considerar_veredito`, inapto **sem triagem** fica fora das seções; inapto triado vai para a seção da triagem. `novos` conta os novos **sem triagem**; `abertos` conta a base menos os `nao_vamos`; `reta_final == secoes[0].total`, `decidir == secoes[1].total`.

- [ ] **Step 1: Escrever os testes que falham** (factory local ganha `triagem=None`; helper `_triado(estado, alterado_em=AGORA)`)

```python
def test_secoes_na_ordem_fixa():
    assert [s.chave for s in separar_painel([], AGORA, True).secoes] == [
        "reta_final",
        "decidir",
        "acompanhando",
        "mais_adiante",
        "nao_vamos",
    ]


def test_reta_final_ate_7_dias_e_acompanhando_depois():
    # participar encerra 03/12 23:59 (7º dia) -> reta_final; avaliando 04/12 00:00 -> acompanhando
    ...


def test_triado_nunca_cai_em_decidir(): ...  # avaliando com 5 dias: reta_final, não decidir
def test_inapto_triado_aparece_na_secao_da_triagem():
    # perfil real, inapto + participar em 3 dias -> reta_final
    ...


def test_nao_vamos_guarda_os_5_mais_recentes_e_conta_todos():
    secao = painel.secoes[4]
    assert (secao.total, [e.id_na_fonte for e in secao.editais]) == (
        7,
        ["n7", "n6", "n5", "n4", "n3"],
    )


def test_novos_nao_contam_triados_e_abertos_nao_contam_nao_vamos():
    assert (painel.novos, painel.abertos) == (1, 3)


def test_cada_edital_numa_secao_so(): ...  # ids das 5 seções sem repetição
```
Atualizar os testes da 08a que mudam de sentido: `test_novos_contam_a_base_inteira` vira `test_novos_contam_a_base_sem_triagem` (inclui inapto e mais adiante, exclui triados) e os índices `secoes[0]`/`secoes[1]` dos testes antigos passam a `secoes[1]` (decidir) e `secoes[3]` (mais adiante).

- [ ] **Step 2: Rodar e ver falhar** — Run: `uv run pytest tests/unit/test_painel.py -v` — Expected: FAIL.
- [ ] **Step 3: Implementar** (exporta `DIAS_RETA_FINAL`, `LIMITE_NAO_VAMOS`).
- [ ] **Step 4: Rodar e ver passar** — o mesmo, mais `PYTHONIOENCODING=utf-8 uv run lint-imports` — Expected: PASS.
- [ ] **Step 5: Commit** (`feat(editais): painel com Reta final, Acompanhando e Não vamos` + trailers).

### Task 4: Identidade das claims, parâmetro do banco da API e infra (sem apply)

**Files:**
- Create: `src/radar/api/identidade.py`
- Modify: `src/radar/comum/config.py` (`exigir_identidade`), `src/radar/comum/segredos.py`, `infra/prod/ssm.tf`, `infra/prod/api.tf`, `infra/prod/variables.tf`, `infra/prod/terraform.tfvars.example`
- Test: `tests/unit/test_identidade.py` (novo), `tests/unit/test_lambda_handler.py`, `tests/unit/test_infra_estatico.py`, `tests/unit/test_config.py`

**Interfaces:**
- Produces:
  - `identidade.py`: `@dataclass(frozen=True) class Identidade: sub: str; email: str`; `IDENTIDADE_LOCAL = Identidade("local", "local")`; `identidade_do_evento(evento: Mapping[str, Any] | None) -> Identidade | None` (lê `evento["requestContext"]["authorizer"]["jwt"]["claims"]`; `None` se faltar qualquer nível, ou se `sub` ou `email` faltar ou vier vazio); `nome_de_exibicao(alterado_por: str) -> str` (parte antes do `@`; sem `@`, o valor inteiro).
  - `Config.exigir_identidade: bool = False` (env `RADAR_EXIGIR_IDENTIDADE`).
  - `segredos.py`: `garantir_url_do_banco()` lê o nome do parâmetro de `RADAR_PARAMETRO_URL_BANCO`, com padrão `PARAMETRO_URL_BANCO` (`/radar/prod/database_url`); a mensagem de erro leva o nome do parâmetro, nunca o valor.
  - `ssm.tf`: `aws_ssm_parameter.database_url_api`, `name = "/radar/prod/database_url_api"`, `SecureString`, `value_wo = "preencher"`, `value_wo_version = 1` (mesmo padrão do `database_url`; comentário: valor real posto pelo controlador).
  - `variables.tf`: `variable "api_papel_proprio" { type = bool, default = false }` ("A API conecta como o papel radar_api, pelo parâmetro database_url_api. Só ligar depois de o controlador gravar o valor.").
  - `api.tf`: `local.parametro_db` passa a ser `var.api_papel_proprio ? aws_ssm_parameter.database_url_api : aws_ssm_parameter.database_url` (o ARN vai na política, que continua com um recurso só); a Lambda ganha `RADAR_PARAMETRO_URL_BANCO = <name do parâmetro escolhido>` e `RADAR_EXIGIR_IDENTIDADE = "true"`.
  - `terraform.tfvars.example`: `api_papel_proprio = false` com o comentário do Runbook.

- [ ] **Step 1: Escrever os testes que falham**

```python
# tests/unit/test_identidade.py
def _evento(claims):
    return {"requestContext": {"authorizer": {"jwt": {"claims": claims, "scopes": None}}}}


def test_identidade_das_claims_do_jwt():
    assert identidade_do_evento(_evento({"sub": "abc", "email": "ana@exemplo.com"})) == Identidade(
        "abc", "ana@exemplo.com"
    )


@pytest.mark.parametrize(
    "evento",
    [
        None,
        {},
        {"requestContext": {}},
        _evento({"sub": "abc"}),
        _evento({"sub": "", "email": "a@x"}),
    ],
)
def test_sem_claims_completas_nao_ha_identidade(evento):
    assert identidade_do_evento(evento) is None


def test_nome_de_exibicao_e_a_parte_antes_do_arroba():
    assert nome_de_exibicao("ana.souza@exemplo.com") == "ana.souza"
    assert nome_de_exibicao("local") == "local"


# tests/unit/test_lambda_handler.py
def test_le_o_parametro_da_env_quando_definido(modulo, monkeypatch):
    # RADAR_PARAMETRO_URL_BANCO=/radar/prod/database_url_api
    assert falso.pedidos == [{"Name": "/radar/prod/database_url_api", "WithDecryption": True}]


# tests/unit/test_config.py
def test_exigir_identidade_vem_da_env(monkeypatch): ...  # padrão False; "true" -> True


# tests/unit/test_infra_estatico.py
def test_api_exige_identidade_na_escrita():
    assert re.search(r'RADAR_EXIGIR_IDENTIDADE\s*=\s*"true"', _tf("api.tf"))


def test_parametro_da_api_e_write_only():
    bloco = _bloco(_tf("ssm.tf"), 'resource "aws_ssm_parameter" "database_url_api"')
    assert "value_wo" in bloco and not re.search(r"^\s*value\s*=", bloco, re.MULTILINE)


def test_api_le_um_parametro_so_e_comeca_no_antigo():
    assert "resources = [local.parametro_db]" in _tf("api.tf")
    assert re.search(
        r'variable "api_papel_proprio"[^}]*default\s*=\s*false', _tf("variables.tf"), re.S
    )
```
(`_bloco(texto, cabecalho) -> str` é um helper novo no próprio teste: do cabeçalho até a `}` que fecha no início de linha.)

- [ ] **Step 2: Rodar e ver falhar** — Run: `uv run pytest tests/unit/test_identidade.py tests/unit/test_lambda_handler.py tests/unit/test_infra_estatico.py tests/unit/test_config.py -v` — Expected: FAIL nos novos.
- [ ] **Step 3: Implementar.** Sem rodar `terraform`: alinhar os `=` à mão no estilo do `fmt` (o controlador confere com `terraform fmt -check` e o CI roda `validate`).
- [ ] **Step 4: Rodar e ver passar** — o mesmo comando, mais `uv run mypy src` — Expected: PASS.
- [ ] **Step 5: Commit** (`feat(api): identidade das claims do JWT e parâmetro do banco próprio da API` + trailers; o corpo da mensagem diz que o apply é do controlador e começa com `api_papel_proprio = false`).

### Task 5: API: PUT/DELETE /api/triagem, triagem no resumo e no painel, filtros da Lista; decisão 0008

**Files:**
- Modify: `src/radar/api/app.py`, `src/radar/api/modelos.py`, `src/radar/api/__init__.py` (docstring: "API JSON sobre os editais; escreve só a triagem"), `src/radar/cli.py` (`api`: `identidade_fixa=IDENTIDADE_LOCAL`, ajuda sem "só leitura"), `frontend/openapi.json` (gerado)
- Create: `docs/decisoes/0008-api-com-escrita.md`
- Test: `tests/integration/test_api.py`, `tests/integration/test_api_papel.py` (novo), `tests/unit/test_modelos_api.py`, `tests/unit/test_lambda_handler.py`, `tests/unit/test_openapi_atualizado.py` (sem mudança; tem de passar)

**Interfaces:**
- Consumes: `gravar_triagem`, `apagar_triagem`, `Recorte(triagens=, incluir_nao_vamos=)`, `TriagemResumo`, `separar_painel` de cinco seções (raiz `radar.editais`); `Identidade`, `IDENTIDADE_LOCAL`, `identidade_do_evento`, `nome_de_exibicao` (`radar.api.identidade`); `Config.exigir_identidade` (Task 4).
- Produces (OpenAPI, que vira `api.d.ts` na Task 6):
  - `class EstadoTriagem(StrEnum)`: `avaliando`, `participar`, `nao_vamos`. `class FiltroTriagem(StrEnum)`: os três e `sem`.
  - `TriagemOut(estado: EstadoTriagem, motivo: str | None, alterado_por: str, alterado_em: str)` (`alterado_por = nome_de_exibicao(...)`, `alterado_em = iso_com_fuso`); `triagem_out(t: TriagemResumo) -> TriagemOut`.
  - `TriagemIn(estado: EstadoTriagem, motivo: Annotated[str | None, StringConstraints(strip_whitespace=True, max_length=200)] = None)` com `model_validator` que dá erro (422) se houver motivo com estado diferente de `nao_vamos`.
  - `EditalResumoOut` ganha `triagem: TriagemOut | None`. `SecaoPainelOut.chave` aceita as cinco chaves. `ContadoresOut` ganha `reta_final: int`.
  - `GET /api/editais` aceita `triagem: Annotated[list[FiltroTriagem] | None, Query()]` (repetível) e `nao_vamos: bool = False` → `Recorte(triagens=..., incluir_nao_vamos=nao_vamos)`.
  - `criar_app(fabrica=None, config_filtro=None, relogio=None, identidade_fixa: Identidade | None = None)`. Dependência `identidade_da_requisicao(request: Request) -> Identidade`: claims do `request.scope.get("aws.event")`; sem claims e `config.exigir_identidade` → 401 `"identidade ausente"`; sem claims e `identidade_fixa` → ela; senão 401. Só as rotas de escrita a usam.
  - `PUT /api/triagem/{id_publico:path}` corpo `TriagemIn` → 200 `TriagemOut`; `DELETE /api/triagem/{id_publico:path}` → 204. Os dois: 404 `"edital não encontrado"` para id mal formado ou edital inexistente; gravam com `alterado_por = identidade.email`, `agora = relogio()`, `sessao.commit()`; log `triagem_alterada` com `extra={"id_publico", "estado", "sub"}` (sem e-mail).
  - `radar api` sobe com `identidade_fixa=IDENTIDADE_LOCAL`.

- [ ] **Step 1: Escrever os testes que falham** (`tests/integration/test_api.py`; fixture nova `cliente_escrita` = `criar_app(..., identidade_fixa=Identidade("sub-teste", "ana@exemplo.com"))`)

```python
def test_put_triagem_grava_e_devolve_quem(cliente_escrita, sessao):
    r = cliente_escrita.put(f"/api/triagem/{ID_PUB}", json={"estado": "participar"})
    assert r.status_code == 200
    assert r.json() == {
        "estado": "participar",
        "motivo": None,
        "alterado_por": "ana",
        "alterado_em": AGORA.isoformat(),
    }


def test_put_com_barra_no_id(cliente_escrita, sessao): ...  # "sanepar~OE-345/26" -> 200
def test_delete_volta_a_sem_triagem(cliente_escrita, sessao):
    assert cliente_escrita.delete(f"/api/triagem/{ID_PUB}").status_code == 204
    assert lista_triagem(ID_PUB) is None


@pytest.mark.parametrize("metodo", ["put", "delete"])
def test_triagem_de_edital_inexistente_404(cliente_escrita, metodo): ...


@pytest.mark.parametrize(
    "corpo",
    [
        {"estado": "talvez"},
        {"estado": "nao_vamos", "motivo": "x" * 201},
        {"estado": "participar", "motivo": "caro"},
        {},
    ],
)
def test_triagem_invalida_422(cliente_escrita, sessao, corpo):
    assert cliente_escrita.put(f"/api/triagem/{ID_PUB}", json=corpo).status_code == 422


def test_escrita_sem_identidade_401_e_leitura_continua(cliente, sessao):
    assert cliente.put(f"/api/triagem/{ID_PUB}", json={"estado": "avaliando"}).status_code == 401
    assert cliente.get("/api/painel").status_code == 200


def test_exigir_identidade_ignora_a_identidade_fixa(sessao, config_filtro, monkeypatch):
    monkeypatch.setenv("RADAR_EXIGIR_IDENTIDADE", "true")
    # criar_app(..., identidade_fixa=IDENTIDADE_LOCAL) -> PUT 401


def test_lista_esconde_nao_vamos_e_filtra_por_triagem(cliente_escrita, sessao):
    # sem params: sem o nao_vamos; nao_vamos=true: com ele; triagem=sem: só os sem triagem
    ...


def test_painel_reta_final_e_contadores_batem_com_a_lista(cliente_escrita, sessao):
    # 1 participar em 3 dias, 1 avaliando em 15 dias, 2 sem triagem em 10 dias (1 novo), 1 nao_vamos
    assert painel["contadores"] == {"reta_final": 1, "decidir": 2, "novos": 1, "abertos": 4}
    reta = cliente_escrita.get(
        "/api/editais",
        params={"encerra_em_dias": 7, "triagem": ["participar", "avaliando"]},
    )
    assert len(reta.json()["editais"]) == painel["contadores"]["reta_final"]
    # o mesmo para decidir (encerra_em_dias=20&triagem=sem), novos (novos=true&triagem=sem)
    # e abertos (sem params)


def test_painel_nao_vamos_recentes_com_quem(cliente_escrita, sessao):
    assert secao("nao_vamos")["editais"][0]["triagem"]["alterado_por"] == "ana"
```
`tests/integration/test_api_papel.py`:
```python
def test_api_inteira_roda_como_radar_api(sessao, config_filtro):
    # semeia edital, análise, retrato e preço como o superusuário do teste; depois
    sessao.execute(text("SET LOCAL ROLE radar_api"))
    # cliente com identidade fixa: GET /api/status, /api/editais, /api/painel,
    # /api/editais/{id}, /api/historicos/{id}, /api/precos/{id}, /api/analises/{id},
    # PUT e DELETE /api/triagem/{id}
    assert all(s in (200, 204) for s in status)  # permissão negada estoura no TestClient
```
`tests/unit/test_lambda_handler.py`: `_evento` ganha `metodo`, `corpo` e `claims` opcionais; `test_handler_put_triagem_le_as_claims` (monkeypatch de `radar.api.app.gravar_triagem` que registra `alterado_por`; com claims `{"sub": "s", "email": "ana@exemplo.com"}` e `RADAR_EXIGIR_IDENTIDADE=true` → 200 e `alterado_por == "ana@exemplo.com"`); `test_handler_put_sem_claims_401` (mesmo evento sem `authorizer` → 401, `gravar_triagem` não chamado); `test_handler_put_triagem_id_com_barra` (`/api/triagem/sanepar~OE-345%2F26` e `/api/triagem/sanepar~OE-345/26` → `("sanepar", "OE-345/26")`).
`tests/unit/test_modelos_api.py`: builders recebem `triagem`; `test_triagem_out_mostra_so_a_parte_antes_do_arroba`; `test_triagem_in_apara_o_motivo_e_recusa_motivo_fora_de_nao_vamos`.

- [ ] **Step 2: Rodar e ver falhar** — Run: `uv run pytest tests/integration/test_api.py tests/integration/test_api_papel.py tests/unit/test_modelos_api.py tests/unit/test_lambda_handler.py -v` — Expected: FAIL.
- [ ] **Step 3: Implementar** rotas, modelos, dependência de identidade e a linha do `cli.py`. Se `test_api_inteira_roda_como_radar_api` acusar tabela de leitura sem grant, acrescentá-la a `LEITURA_API` da 0016 (Task 1) neste mesmo commit e dizer qual no corpo da mensagem.
- [ ] **Step 4: Escrever `docs/decisoes/0008-api-com-escrita.md`** no formato da 0007 (Contexto, Opções, Escolha, Trade-off): revoga o "API só leitura" do desenho da etapa 02 (`docs/superpowers/specs/2026-11-26-etapa-02-design.md`); opções: escrita pela API com papel próprio e identidade do token (escolhida), escrita só pela CLI, serviço separado; trade-off: primeira superfície de escrita na internet, contida por JWT no API Gateway, `RADAR_EXIGIR_IDENTIDADE`, papel `radar_api` que só escreve em `triagem` (e `preferencia_usuario` na 08c) e o limite de 10/5 do API Gateway.
- [ ] **Step 5: Regerar o contrato** — Run: `uv run python scripts/exportar_openapi.py` — Expected: `frontend/openapi.json` alterado.
- [ ] **Step 6: Rodar e ver passar** — Run: `uv run pytest tests/integration/test_api.py tests/integration/test_api_papel.py tests/unit/test_modelos_api.py tests/unit/test_lambda_handler.py tests/unit/test_openapi_atualizado.py tests/integration/test_cli.py -v`, depois `uv run ruff check . && uv run ruff format --check . && uv run mypy src && PYTHONIOENCODING=utf-8 uv run lint-imports` — Expected: PASS.
- [ ] **Step 7: Commit** (`app.py`, `modelos.py`, `api/__init__.py`, `cli.py`, testes, `frontend/openapi.json`, `docs/decisoes/0008-api-com-escrita.md`; `feat(api): PUT e DELETE /api/triagem com identidade do token, triagem no painel e na lista` + trailers).

### Task 6: Front, dados: tipos, escrita na Fonte, fonteExemplo em memória e useTriagem

**Files:**
- Create: `frontend/src/dados/useTriagem.ts`, `frontend/src/dados/useTriagem.test.tsx`
- Modify: `frontend/src/dados/api.d.ts` (gerado), `frontend/src/dados/tipos.ts`, `frontend/src/dados/fonte.ts`, `frontend/src/dados/fonteApi.ts`, `frontend/src/dados/fonteExemplo.ts`, `frontend/src/dados/formatos.ts`, `frontend/src/testes/apoio.tsx`
- Test: `frontend/src/dados/fonte.test.ts`, `frontend/src/dados/formatos.test.ts`

**Interfaces:**
- Consumes: `openapi.json` da Task 5.
- Produces:
  - `tipos.ts`: `Triagem = TriagemOut`, `EstadoTriagem = components['schemas']['EstadoTriagem']`, `FiltroTriagem = components['schemas']['FiltroTriagem']`.
  - `fonte.ts`: `Filtros` ganha `triagens?: FiltroTriagem[]` e `naoVamos?: boolean`; `Fonte` ganha `triar(id: string, estado: EstadoTriagem, motivo?: string | null): Promise<Triagem>` e `limparTriagem(id: string): Promise<void>`.
  - `fonteApi.ts`: `buscar(caminho: string, init?: RequestInit)` (junta o `Authorization` aos cabeçalhos de `init`; mesmo tratamento de 401 → `sair()` e `#/entrar`); `triar` = `PUT /api/triagem/${caminhoDoId(id)}` com `Content-Type: application/json` e corpo `{estado, motivo}` (motivo só quando houver); `limparTriagem` = `DELETE` (204 ok); status fora de 2xx → `ErroFonte(..., status)`. `consulta()` manda `triagem` repetido e `nao_vamos=true` só quando verdadeiro.
  - `fonteExemplo.ts`: `completar` acrescenta `triagem: null`; `criarFonteExemplo` guarda um `Map<string, Triagem>` em memória (`alterado_por: 'local'`, `alterado_em` de `agora()`); `listar`, `obter` e `painel` aplicam o mapa; `selecionar` aplica `triagens`/`naoVamos` com as regras do back; `painel()` monta as cinco seções e `reta_final` com as regras da Task 3 (`DIAS_RETA_FINAL = 7`, `LIMITE_NAO_VAMOS = 5`). `triar`/`limparTriagem` de id inexistente rejeitam com `ErroFonte('A API respondeu 404', 404)`.
  - `formatos.ts`: `DIAS_RETA_FINAL = 7`, `ROTULOS_TRIAGEM: Record<EstadoTriagem, string>` = `{avaliando: 'Avaliando', participar: 'Vamos participar', nao_vamos: 'Não vamos'}`, `ehFiltroTriagem(v: string): v is FiltroTriagem`, `quemTriou(t: Triagem): string` (`"Vamos participar (ana) · 28/11/2026 10:15"`, data por `formatarDataHora`; sem `alterado_por`, só o rótulo).
  - `useTriagem.ts`: `type ResultadoTriagem = 'ok' | 'erro' | 'limite'`; `type UsoTriagem = {de(e: EditalResumo): Triagem | null; mudar(e: EditalResumo, estado: EstadoTriagem | null, motivo?: string | null): Promise<ResultadoTriagem>}`; `useTriagem(): UsoTriagem` (lê `useFonte()`). `mudar` grava na hora um estado otimista (`alterado_por: ''`, `alterado_em` agora; `null` = sem triagem), chama `triar` ou `limparTriagem`, troca pelo que o servidor devolveu, e em erro volta ao anterior; `ErroFonte` com status 429 dá `'limite'`, outro erro `'erro'`. Um contador por edital descarta resposta de chamada que não é a última (nem aplica nem reverte).
  - `apoio.tsx`: `fonteFalsa` ganha `triar` (devolve `{estado, motivo: motivo ?? null, alterado_por: 'ana', alterado_em: '2026-11-26T12:00:00-03:00'}`) e `limparTriagem` padrão; o `painel` padrão tem as cinco seções vazias e `reta_final: 0`; `edital()` ganha `triagem: null`.

- [ ] **Step 1: Regerar os tipos** — Run (em `frontend/`): `npm ci && npm run contrato` — Expected: `api.d.ts` com `TriagemOut`, `EstadoTriagem`, `FiltroTriagem`; `npx tsc --noEmit` falha até o Step 4.

- [ ] **Step 2: Escrever os testes que falham**

```ts
// fonte.test.ts
it('api: triar faz PUT com o token, corpo JSON e a barra do id preservada', ...);
  // fetch('/api/triagem/sanepar~OE-345/26', {method: 'PUT', headers: {Authorization, 'Content-Type'}, body: '{"estado":"participar"}'})
it('api: limparTriagem faz DELETE e aceita 204', ...);
it('api: 401 na escrita encerra a sessão e vai para #/entrar', ...);
it('api: 429 na escrita vira ErroFonte com status 429', ...);
it('api: listar manda triagem repetido e nao_vamos=true', ...);  // ?triagem=participar&triagem=avaliando&nao_vamos=true
it('exemplo: triar guarda em memória e a lista esconde o Não vamos', ...);
  // depois de triar(id, 'nao_vamos'): listar({}) sem o id; listar({naoVamos: true}) com ele
it('exemplo: painel põe o triado na Reta final e o Não vamos nos recentes', ...);
// formatos.test.ts
it('quemTriou mostra rótulo, quem e quando', () =>
  expect(quemTriou({estado: 'participar', motivo: null, alterado_por: 'ana', alterado_em: '2026-11-28T10:15:00-03:00'}))
    .toBe('Vamos participar (ana) · 28/11/2026 10:15'));
// useTriagem.test.tsx (renderHook com FonteContext de fonteFalsa)
it('mudar aplica na hora e fica com o que o servidor devolveu', ...);
it('erro volta ao estado anterior e devolve "erro"', ...);
it('429 volta e devolve "limite"', ...);
it('resposta fora de ordem não sobrescreve o último toque', ...);
  // triar 1 (avaliando) resolve depois de triar 2 (participar): de(e).estado === 'participar'
it('falha da chamada antiga não reverte o último toque', ...);
it('null limpa a triagem com limparTriagem', ...);
```

- [ ] **Step 3: Rodar e ver falhar** — Run: `npm test -- src/dados` — Expected: FAIL.
- [ ] **Step 4: Implementar.** Se o jscpd acusar a separação de seções do `fonteExemplo` contra a da 08a, extrair a função de corte por janela em vez de copiar.
- [ ] **Step 5: Rodar e ver passar** — Run: `npm test && npm run lint && npm run duplicacao && npm run contrato:verificar && npx tsc --noEmit` — Expected: verde (as páginas ainda compilam: `triagem` é campo novo e as seções novas são ignoradas até a Task 8).
- [ ] **Step 6: Commit** (`feat(front): escrita da triagem na fonte, exemplo em memória e useTriagem` + trailers; sem arquivo guardado).

### Task 7: Front, componente TriagemEdital e a linha de triagem do CartaoEdital

**Files:**
- Create: `frontend/src/componentes/TriagemEdital.tsx`, `frontend/src/componentes/TriagemEdital.test.tsx`
- Modify: `frontend/src/componentes/CartaoEdital.tsx`, `frontend/src/componentes/SecaoPainel.tsx`, `frontend/src/componentes.test.ts` (guardado), `frontend/src/App.tsx` (só se o Step 1 mandar), `frontend/src/testes/apoio.tsx` (o mesmo provedor de camadas, se houver)

**Interfaces:**
- Consumes: `Triagem`, `EstadoTriagem`, `ROTULOS_TRIAGEM`, `quemTriou`, `UsoTriagem`, `ResultadoTriagem` (Task 6).
- Produces:
  - `TriagemEdital({idPublico: string, triagem: Triagem | null, aoMudar: (estado: EstadoTriagem | null, motivo?: string | null) => Promise<ResultadoTriagem>})`: `HStack` com `justify` entre as pontas e `wrap`: à esquerda `ToggleButtonGroup` `type="single"`, `label="Triagem"`, `value` = `avaliando`/`participar` ou `null`, com `ToggleButton` "Avaliando" e "Vamos participar"; à direita um `ToggleButton` avulso "Não vamos" (`isPressed` = `nao_vamos`). Tocar no marcado desmarca (`null`). Tamanho `md` (o Astryx cresce o alvo de toque para 44 px). Abaixo, `Text` `supporting` com `quemTriou(triagem)` quando houver triagem.
  - Aviso: `useToast()` do Astryx. Ao tocar, mostra na hora `"Marcado como ${ROTULOS_TRIAGEM[estado]}."` (ou `"Triagem removida."`) com `endContent` = `Button` "Desfazer", `autoHideDuration: 10000`, `uniqueID: \`triagem-${idPublico}\``. O "Desfazer" chama `aoMudar(anterior?.estado ?? null, anterior?.motivo ?? null)`. Resultado `'erro'` troca o aviso (mesmo `uniqueID`) por `{type: 'error', body: 'Não foi possível salvar a triagem. Ela voltou ao que era.'}`; `'limite'` por `'Muitas alterações seguidas. Espere alguns segundos e tente de novo.'`.
  - `CartaoEdital` ganha `triagem?: UsoTriagem` (opcional; sem ele, nada muda). Com ele, devolve um `VStack gap={2}` com o `ClickableCard` de sempre e, **fora** dele, `<TriagemEdital idPublico triagem={triagem.de(edital)} aoMudar={(s, m) => triagem.mudar(edital, s, m)} />`. O selo "novo" passa a exigir `triagem.de(edital) === null` (sem `triagem`, a regra é a da 08a com `edital.triagem === null`).
  - `SecaoPainel` ganha `triagem?: UsoTriagem` e `ocultarNaoVamos?: boolean` (padrão `true`): repassa ao cartão e esconde o cartão cujo `triagem.de(e)?.estado === 'nao_vamos'`.
  - `componentes.test.ts`: `COMPONENTES` ganha `'TriagemEdital.tsx'` depois de `'TokensLinhas.tsx'`.

- [ ] **Step 1: Confirmar o Astryx** — Run: `npx astryx component ToggleButtonGroup`, `npx astryx component ToggleButton`, `npx astryx component Toast`, `npx astryx search "LayerProvider"` — Expected: props conhecidas. Se existir `LayerProvider` (ou `ToastViewport` para montar uma vez), envolver o conteúdo do `Theme` em `App.tsx` e o `renderizar` de `apoio.tsx` com ele, para o `useToast` não cair no viewport de reserva com aviso de desenvolvimento.

- [ ] **Step 2: Escrever os testes que falham** (`TriagemEdital.test.tsx`, jsdom, `renderizar` do `apoio.tsx`)

```ts
it('marca Vamos participar com aria-pressed e mostra quem', ...);
  // getByRole('button', {name: 'Vamos participar'}) aria-pressed 'true'; getByText(/^Vamos participar \(ana\)/)
it('tocar no marcado desmarca (aoMudar com null)', ...);
it('Não vamos fica separado do grupo', ...);  // não está dentro de getByRole('group', {name: 'Triagem'})
it('mostra Desfazer por 10 s e o Desfazer volta ao anterior', ...);
  // vi.useFakeTimers; clica 'Não vamos'; getByRole('button', {name: 'Desfazer'}); clica -> aoMudar(null, null)
  // outro caso: avança 10_001 ms -> queryByRole('button', {name: 'Desfazer'}) === null
it('erro troca o aviso por "Não foi possível salvar a triagem. Ela voltou ao que era."', ...);
it('429 avisa para esperar', ...);
it('cartão: botões fora do link (nenhum botão dentro do link do cartão)', ...);
  // within(getByRole('link', {name: /^Abrir edital:/})).queryAllByRole('button') vazio
it('cartão: selo novo some quando o edital tem triagem', ...);
```
`componentes.test.ts` passa a esperar `TriagemEdital.tsx` (falha até o arquivo existir).

- [ ] **Step 3: Rodar e ver falhar** — Run: `npm test -- src/componentes` — Expected: FAIL.
- [ ] **Step 4: Implementar.**
- [ ] **Step 5: Rodar e ver passar** — Run: `npm test && npm run lint && npm run duplicacao && npm run contrato:verificar && npx tsc --noEmit` — Expected: verde.
- [ ] **Step 6: Commit** (trailer do contrato por causa de `componentes.test.ts`):

```bash
git add frontend/src/componentes frontend/src/componentes.test.ts frontend/src/App.tsx frontend/src/testes/apoio.tsx
git commit -m "feat(front): TriagemEdital fora do link do cartão, com desfazer por 10 s" -m "Contrato-Front: aprovado
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_012v6r8uz1aiPHNQoDZ66AVf"
```

### Task 8: Front, páginas: Painel em cinco seções, Lista com filtros de triagem, Detalhe com triagem e motivo

**Files:**
- Modify: `frontend/src/paginas/Painel.tsx`, `frontend/src/paginas/Painel.test.tsx`, `frontend/src/paginas/Lista.tsx`, `frontend/src/paginas/Lista.test.tsx`, `frontend/src/paginas/Detalhe.tsx`, `frontend/src/paginas/Detalhe.test.tsx`

**Interfaces:**
- Consumes: `useTriagem`, `UsoTriagem`, `ehFiltroTriagem`, `DIAS_RETA_FINAL`, `ROTULOS_TRIAGEM` (Task 6); `TriagemEdital`, `CartaoEdital({triagem})`, `SecaoPainel({triagem, ocultarNaoVamos})` (Task 7).
- Produces:
  - `Painel`: um `useTriagem()` na página, passado a todas as seções. Contadores, nesta ordem: "na reta final" (`/editais?encerra_em_dias=7&triagem=participar&triagem=avaliando`), "para decidir" (`/editais?encerra_em_dias=20&triagem=sem` mais os vereditos com perfil real), "novos" (`/editais?novos=true&triagem=sem`), "abertos ao todo" (`/editais`). Seções: Reta final ("Vamos participar ou avaliando, encerra em até 7 dias", vazio "Nada na reta final."), Decidir (como na 08a), Acompanhando ("Vamos participar ou avaliando, encerra em mais de 7 dias", vazio "Nada em acompanhamento.", `hrefLista` `/editais?triagem=participar&triagem=avaliando`, `rotuloLista` "Ver os triados na lista"), Mais adiante (como na 08a, recolhida), Não vamos ("Os últimos 5 descartados, com quem e quando", vazio "Nenhum descartado.", recolhida, `ocultarNaoVamos={false}`, `hrefLista` `/editais?triagem=nao_vamos`). Um cartão triado fica na seção em que estava até a próxima carga; só o "Não vamos" some na hora.
  - `Lista`: lê `triagem` (só `ehFiltroTriagem`) e `nao_vamos=true` da URL e passa em `Filtros`; o recorte visível ganha `triagem: vamos participar, avaliando, sem triagem` (rótulos de `ROTULOS_TRIAGEM`, `sem` = "sem triagem"); `CHAVES_RECORTE` ganha `triagem` ("Mostrar todos" a tira; `nao_vamos` fica); `ToggleButton` "Mostrar os que não vamos" (`isPressed` = `nao_vamos=true`) liga e desliga o parâmetro; cartões com `triagem={uso}` e o que ficou "Não vamos" some, a menos que `nao_vamos=true` ou `triagem` peça `nao_vamos`.
  - `Detalhe`: `Section` "Triagem" logo depois do cabeçalho com `TriagemEdital`; com estado `nao_vamos`, `TextInput` (ou `TextArea`, conforme o Astryx) "Motivo (opcional)" com limite de 200 caracteres e `Button` "Salvar motivo" → `mudar(edital, 'nao_vamos', motivo)`; o motivo gravado aparece no lugar.

- [ ] **Step 1: Escrever os testes que falham**

```ts
// Painel.test.tsx
it('painel_mostra_reta_final_e_os_contadores_com_triagem_no_link', ...);
  // '1 na reta final' -> '/editais?encerra_em_dias=7&triagem=participar&triagem=avaliando'
  // '3 para decidir' -> '/editais?encerra_em_dias=20&triagem=sem&veredito=apto&veredito=verificar&veredito=sem_analise'
  // '1 novos' -> '/editais?novos=true&triagem=sem'
it('painel_secoes_na_ordem_reta_final_decidir_acompanhando_mais_adiante_nao_vamos', ...);  // headings nível 2
it('painel_nao_vamos_some_na_hora_e_desfazer_traz_de_volta', ...);
it('painel_erro_ao_triar_traz_o_cartao_de_volta', ...);  // triar rejeita ErroFonte 500
it('painel_nao_vamos_recentes_comeca_recolhido_e_mostra_quem', ...);
// Lista.test.tsx
it('lista_le_triagem_e_nao_vamos_da_url', ...);
  // '/editais?triagem=sem&nao_vamos=true' -> listar recebeu {triagens: ['sem'], naoVamos: true, ...}
it('lista_mostrar_os_que_nao_vamos_liga_o_parametro', ...);  // endereço ganha nao_vamos=true
it('lista_ignora_triagem_invalida_na_url', ...);             // triagem=talvez -> sem triagens
it('lista_mostrar_todos_tira_triagem_e_mantem_nao_vamos', ...);
// Detalhe.test.tsx
it('detalhe_triagem_e_motivo_so_em_nao_vamos', ...);
  // sem triagem: queryByLabelText('Motivo (opcional)') nulo; edital nao_vamos: campo e 'Salvar motivo' -> triar(id, 'nao_vamos', 'Fora da capacidade')
```

- [ ] **Step 2: Rodar e ver falhar** — Run: `npm test -- src/paginas` — Expected: FAIL.
- [ ] **Step 3: Implementar.**
- [ ] **Step 4: Rodar e ver passar** — Run: `npm test && npm run lint && npm run duplicacao && npm run contrato:verificar && npx tsc --noEmit && npm run build` — Expected: verde.
- [ ] **Step 5: Commit** (`feat(front): painel com Reta final, Acompanhando e Não vamos; lista e detalhe com triagem` + trailers; sem arquivo guardado).

### Task 9: E2E da triagem, container Linux e documentação da 08b

**Files:**
- Create: `frontend/e2e/triagem.spec.ts`
- Modify: `frontend/e2e/painel.spec.ts` (só se a ordem nova dos contadores quebrar um seletor), `docs/etapas/08-painel.md`, `docs/videos/08-painel.md`, `docs/checklist.md`
- Screenshots: `frontend/e2e/__screenshots__/` só mudam se o cabeçalho mudar (não deve: o `shell.spec.ts` fotografa só o `banner` e a gaveta).

**Interfaces:**
- Consumes: app completo com `VITE_FONTE=exemplo` (Tasks 6 a 8); relógio de `e2e/relogio.ts` (26/11/2026 12:00).

- [ ] **Step 1: Escrever os e2e** (`triagem.spec.ts`; o exemplo guarda em memória, então cada teste parte do zero com `page.goto`)

```ts
test('Vamos participar mostra o estado e quem, e o cartão segue no painel', ...);
  // no primeiro cartão de Decidir: clica 'Vamos participar'; aria-pressed 'true'; texto /^Vamos participar \(local\)/
test('Não vamos some do painel, Desfazer traz de volta', ...);
  // guarda o nome do link /^Abrir edital:/ do primeiro cartão; clica 'Não vamos'; o link some;
  // clica 'Desfazer' no aviso; o link volta
test('lista: Não vamos some e "Mostrar os que não vamos" traz de volta', ...);
  // em '/#/editais': marca 'Não vamos'; some; clica 'Mostrar os que não vamos'; URL /nao_vamos=true/; volta
test('botões de triagem com alvo de pelo menos 44 px e fora do link do cartão', ...);
  // boundingBox().height >= 44 nos três botões do primeiro cartão (projeto celular);
  // link.locator('button') com contagem 0
```
O `painel e lista não passam da largura da tela` da 08a continua cobrindo os cartões com a linha nova em 390 px.

- [ ] **Step 2: Rodar o e2e no container Linux do CI** (Runbook, "E2E e screenshots"). Expected: a suíte passa nos dois projetos **sem** `--update-snapshots`. Se só o screenshot do shell falhar, abrir o PNG de diferença: mudança no cabeçalho é bug desta fase (a triagem não toca o `banner`); só regerar se a mudança for intencional, e então conferir os PNG.

- [ ] **Step 3: Documentação**
  - `docs/etapas/08-painel.md`: título passa a "Etapa 8: painel (08a leitura, 08b triagem)"; a 08a fica como está; seções novas "O que foi feito (08b)" (tabela `triagem` sem FK, grupo `radar_api` e grants pela 0016, login e SSM pelo controlador, identidade das claims via Mangum e `RADAR_EXIGIR_IDENTIDADE`, `PUT`/`DELETE /api/triagem`, cinco seções, filtros `triagem` e `nao_vamos`, `TriagemEdital` fora do link, `useTriagem` otimista com descarte de resposta velha, `Toast` com desfazer, decisão 0008), "Decisões da 08b" (as regras do Review Focus e as decisões do plano: `alterado_por` só antes do `@`, motivo só em "Não vamos" e só no Detalhe, cartão triado não muda de seção até recarregar, Não vamos recentes só dos abertos, abertos sem "Não vamos", novos só sem triagem, sem `DROP ROLE` no downgrade), "Deploy da 08b" (aponta para o Runbook deste plano), e "O que fica para 08c" atualizado; "Perguntas de entrevista (08b)" (5: por que papel próprio no banco, por que a identidade não vem de cabeçalho, como o otimista não se perde com respostas fora de ordem, por que sem FK, por que o grupo NOLOGIN na migração e a senha fora).
  - `docs/videos/08-painel.md`: seção "Triagem (08b)" no mesmo formato: gancho ("um toque errado esconde um edital dos dois sócios?"), a primeira escrita da API e a decisão 0008, papel `radar_api` mostrado com `SET ROLE` e "permission denied", identidade do token e o 401, desfazer e resposta fora de ordem.
  - `docs/checklist.md`, em "## Painel (etapa 8)": `- [ ] 08b: triagem compartilhada.` vira `[x]` com arquivos (`migrations/versions/0016_triagem.py`, `src/radar/editais/triagem.py`, `src/radar/api/app.py`, `frontend/src/componentes/TriagemEdital.tsx`) e "Vídeo: a gravar (`docs/videos/08-painel.md`)"; itens novos marcados: "Papel `radar_api` com grants mínimos" (`0016`, `tests/integration/test_api_papel.py`), "Identidade do token na escrita" (`src/radar/api/identidade.py`), "Decisão 0008: API com escrita" (`docs/decisoes/0008-api-com-escrita.md`); item aberto: "Deploy da 08b: 0016 no Neon, login `radar_api_lambda`, SSM `database_url_api`, apply em dois passos (Runbook do plano 08b)".

- [ ] **Step 4: Verificação completa**

Run (raiz): `uv run ruff check . && uv run ruff format --check . && uv run mypy src && PYTHONIOENCODING=utf-8 uv run lint-imports && uv run pytest -v`
Run (`frontend/`): `npm test && npm run lint && npm run duplicacao && npm run contrato:verificar && npm run contrato && git diff --exit-code src/dados/api.d.ts && npx tsc --noEmit && npm run build`
Expected: tudo verde; `git diff` do `api.d.ts` vazio.

- [ ] **Step 5: Commits** (dois, para o trailer ficar só no que toca `e2e/`):

```bash
git add frontend/e2e
git commit -m "test(front): e2e da triagem no painel e na lista" -m "Contrato-Front: aprovado
Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_012v6r8uz1aiPHNQoDZ66AVf"
git add docs/etapas/08-painel.md docs/videos/08-painel.md docs/checklist.md
git commit -m "docs(painel): etapa 08b, roteiro do vídeo e checklist" -m "Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>
Claude-Session: https://claude.ai/code/session_012v6r8uz1aiPHNQoDZ66AVf"
```

---

## Runbook do controlador

Não é task: só o controlador (com o Augusto) faz isto, fora dos worktrees das tasks. Nada daqui entra no repositório além do que as tasks já commitaram.

### Antes do merge (o banco tem de estar pronto antes da imagem nova)

O código novo junta `triagem` em toda consulta de edital: a 0016 tem de estar no Neon antes do deploy. O código antigo funciona com a 0016 aplicada (tabela nova, ninguém a lê).

1. `terraform fmt -check -recursive infra` na branch (formatação das tasks; o `validate` roda no CI).
2. Aplicar a 0016 no Neon com a URL do dono (`alembic upgrade head`). Cria `triagem`, o grupo `radar_api` (NOLOGIN) e os grants. Se o `CREATE ROLE` for recusado por falta de `CREATEROLE`, criar à mão `CREATE ROLE radar_api NOLOGIN;` como dono e rodar de novo (o `DO` pula o que já existe).
3. Criar o login, com senha gerada na hora e que nunca aparece no texto de um comando SQL (o Neon tem `pg_stat_statements`, que guarda comandos utilitários, e log de comando ou de erro também pegaria o texto):
   - senha: `python -c "import secrets; print(secrets.token_urlsafe(32))"` (43 caracteres, acima do mínimo de entropia do Neon), copiada para o gerenciador de senhas, nunca para arquivo do repositório nem para o histórico do shell;
   - no `psql` como dono: `CREATE ROLE radar_api_lambda LOGIN IN ROLE radar_api;` (sem `PASSWORD`);
   - em seguida, no mesmo `psql`: `\password radar_api_lambda` e colar a senha no prompt. O `psql` calcula o verificador SCRAM no cliente e só ele vai ao servidor; a senha em texto não entra em comando, estatística nem log.
4. Conferir como `radar_api_lambda`, pela URL do pooler: `SELECT count(*) FROM edital` funciona; `INSERT INTO edital ...` e `SELECT 1 FROM outbox` dão `permission denied`; `BEGIN; INSERT INTO triagem ...; ROLLBACK;` funciona.
5. Conferir a API antiga: `/api/editais` 200.

### Merge e deploy

6. Merge do PR; o workflow troca a imagem. A imagem nova, sem as variáveis novas na Lambda, lê o parâmetro antigo (papel do dono). Com `exigir_login=true` o API Gateway já manda as claims do JWT, então **a escrita funciona logo depois do merge**, ainda como dono e antes do apply 1. É seguro: a identidade continua validada pelo autorizador, e a Lambda nunca usa identidade fixa, então escrita sem claims é 401 com ou sem `RADAR_EXIGIR_IDENTIDADE`.
7. Conferir `/api/painel` 200 (cinco seções) no site com login.

### Terraform em dois passos (a Lambda nunca aponta para parâmetro sem valor nem para papel inexistente)

8. **Apply 1** (main, `api_papel_proprio = false`): cria `/radar/prod/database_url_api` com `preencher` e põe na Lambda `RADAR_EXIGIR_IDENTIDADE=true` e `RADAR_PARAMETRO_URL_BANCO=/radar/prod/database_url` (o de sempre). Conferir no `plan` que só mudam o parâmetro novo, o ambiente da Lambda e nada mais. Depois, a triagem já funciona pelo papel antigo; testar um toque no site e conferir `alterado_por` no banco.
9. Gravar o valor real: a URL do pooler com `radar_api_lambda` e a senha do passo 3, **sem quebra de linha no fim** (com `\n` no fim, todo cold start falha ao conectar e toda rota dá 500 depois do apply 2). Num bash, com a URL numa variável lida sem eco (`read -rs URL`):
   - `printf %s "$URL" > "$ARQ"` (`$ARQ` num diretório temporário fora do repo; nunca `echo`, que acrescenta `\n`);
   - `aws ssm put-parameter --name /radar/prod/database_url_api --type SecureString --overwrite --value "file://$ARQ"` e `rm "$ARQ"` em seguida;
   - conferir sem imprimir o valor: `aws ssm get-parameter --name /radar/prod/database_url_api --with-decryption --query Parameter.Value --output json | python -c "import json,sys; v=json.load(sys.stdin); print(len(v), v.startswith('postgresql://radar_api_lambda:'), v != v.strip())"`. Esperado: o mesmo comprimento de `printf %s "$URL" | wc -c`, `True` e `False` (nada de espaço ou `\n` nas pontas);
   - testar a conexão do notebook com esse mesmo valor (`psql "$URL" -c "select count(*) from edital"`) antes do apply 2.
   O `value_wo_version` não muda: o Terraform não sobrescreve.
10. **Apply 2**: `api_papel_proprio = true` no `terraform.tfvars` local (não versionado). Troca o `RADAR_PARAMETRO_URL_BANCO` da Lambda e a política para o parâmetro novo. Fazer fora de horário de uso: um cold start nos segundos entre a política e o ambiente pode falhar uma vez.
11. Conferir: `/api/status`, `/api/editais`, `/api/painel`, detalhe, histórico, preços e análise 200; um toque de triagem e o desfazer funcionam; nos logs da `radar-api`, nenhum `permission denied`.
12. Volta atrás, se algo der errado: `api_papel_proprio = false` e apply (a Lambda volta ao papel do dono). Depois de uma semana estável, um commit pequeno (pode ir com a 08c) troca o padrão de `api_papel_proprio` para `true`.
13. A 08c dá os grants de `preferencia_usuario` a `radar_api` na própria migração; o login não muda.

### E2E e screenshots (o mesmo método da Task 10 da 08a)

No PowerShell, na raiz do worktree, com o `node_modules` do Windows fora do container:

```powershell
docker run --rm -v "${PWD}:/repo" mcr.microsoft.com/playwright:v1.65.1-noble bash -c "cp -r /repo/frontend /tmp/f && cd /tmp/f && rm -rf node_modules && npm ci && npx playwright test"
```

Só se a falha for do screenshot e a mudança for intencional, regerar e copiar de volta:

```powershell
docker run --rm -v "${PWD}:/repo" mcr.microsoft.com/playwright:v1.65.1-noble bash -c "cp -r /repo/frontend /tmp/f && cd /tmp/f && rm -rf node_modules && npm ci && npx playwright test --update-snapshots && npx playwright test && cp -r e2e/__screenshots__/. /repo/frontend/e2e/__screenshots__/"
```

Expected: a rodada sem `--update-snapshots` passa nos projetos celular e desktop. Abrir qualquer PNG regerado antes de commitar.
