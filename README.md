# Robô de Portais da Transparência — Fiscalização CREA-MS

Aplicativo **desktop** (Windows, `.exe` único) e **web** (Streamlit) para os Agentes de Fiscalização do CREA-MS. Ele pesquisa nos
Portais da Transparência dos municípios de MS os **contratos de obras e serviços de Engenharia, Agronomia e
Geociências**, liga a cada contrato as **Ordens de Serviço** e os **Empenhos** encontrados e exporta tudo em
`.xlsx`, com hiperlinks clicáveis.

## Estrutura

```
streamlit_app.py        Versão web (Streamlit), com o mesmo motor da versão desktop
app.py                  Interface gráfica desktop (tkinter): seleção, pesquisa, resultados, log, palavras-chave, diagnóstico
app_paths.py            Caminhos em execução normal e no .exe (sys._MEIPASS); config externa
scraper_engine.py       Orquestração em threads, filtro temático, vínculo Contrato ↔ OS ↔ Empenho
municipalities_data.py  URLs dos portais (Robo_1_transp) + Áreas 2027 (DIVISAO_MUNICIPIOS_2027)
excel_exporter.py       Geração do .xlsx (openpyxl)
scrapers/
  base.py               HTTP com retry/backoff/timeout/SSL; tabelas HTML, ASP.NET WebForms e JSON
  portal_scraper.py     Coleta guiada por perfil (rotas JSON/HTML, formulário, paginação, descoberta de links)
  detector.py           Detecção automática do padrão do portal (assinaturas)
  inspector.py          Modo de inspeção/diagnóstico (URL ou HTML salvo)
config_portais.json     Configuração editável sem recompilar
assets/crea_ms_logo.png Logo (cabeçalho); assets/crea_ms.ico (ícone do .exe)
crea_ms_transparencia.spec / build.bat   Empacotamento PyInstaller
dados/                  Planilhas originais (URLs e Divisão 2027), conferidas pelos testes
requirements.txt        Dependências da versão web (lidas pelo Streamlit Cloud)
requirements-desktop.txt Dependências do build do .exe
tests/                  Testes com portal simulado (ASP.NET + JSON) e conferência das planilhas
```

## Gerar o executável (Windows)

1. Instale o Python 3.10 ou mais recente (64 bits) pelo python.org, marcando a opção "Add to PATH".
2. Dê dois cliques em **`build.bat`**. Ele cria o `.venv`, instala as dependências, roda os testes e gera o executável.
3. O resultado fica em `dist\RoboTransparencia_CREA-MS.exe`, com uma cópia de `config_portais.json` ao lado.

Comando PyInstaller equivalente:

```bash
pyinstaller --onefile --windowed --name RoboTransparencia_CREA-MS --icon assets\crea_ms.ico --add-data "assets\crea_ms_logo.png;assets" --add-data "assets\crea_ms.ico;assets" --add-data "config_portais.json;." --hidden-import PIL._tkinter_finder app.py
```

Para rodar sem compilar: `pip install -r requirements.txt` e depois `python app.py`.

## Versão web (Streamlit)

Para rodar localmente: `pip install -r requirements.txt` e depois `streamlit run streamlit_app.py`.

Para publicar no **Streamlit Community Cloud**:

1. Envie este repositório para o GitHub.
2. Em share.streamlit.io, entre com a conta do GitHub e clique em **Create app**.
3. Escolha o repositório, a branch `main` e o arquivo principal `streamlit_app.py`, e clique em **Deploy**.

Diferenças em relação ao `.exe`:

- Palavras-chave editadas na tela valem só para a sessão. Para mudar o padrão, edite `config_portais.json` no
  GitHub; o app é reimplantado sozinho.
- A planilha `.xlsx` é baixada pelo botão **Baixar planilha** no navegador.
- **Atenção à rede:** no Streamlit Cloud, as consultas saem de servidores fora do Brasil (nos EUA). Alguns
  portais municipais, sobretudo os que respondem por IP e porta (8079/5656), podem bloquear acessos do exterior ou
  de datacenters. Nesse caso, esses municípios aparecem como "Inacessível" na nuvem e funcionam normalmente no
  `.exe`, que sai da rede do CREA-MS. Antes de adotar a versão web, teste alguns municípios pela aba Diagnóstico.
- Pesquisas longas, com muitos municípios, dependem da aba do navegador aberta. O Cloud gratuito tem recursos
  limitados, então prefira pesquisar por Área.

## Uso

1. **Seleção por Área**: escolha a Área (01 a 18). Aparecem os municípios dela, o responsável 2027 e quais estão
   sem URL. Use **Carregar área** (substitui a seleção) ou **Adicionar à seleção**.
2. **Seleção individual**: clique no ☐ para marcar. Barra de espaço alterna as linhas selecionadas. A lista tem
   busca e o filtro "Só com URL".
3. Escolha os exercícios, se quer buscar OS e Empenhos, e ajuste timeout e tentativas. Depois clique em **Pesquisar**.
   - A pesquisa roda em segundo plano, com barra de progresso, a aba **Andamento por município** e o **Log** em tempo real.
   - Se o portal de um município falhar (rede, SSL, porta), os demais continuam. A falha vai para "Ocorrências".
4. **Resultados**: tabela com filtro por texto e por município, e resumo com contagens. Duplo clique abre o
   contrato; o botão direito abre o link da OS, do empenho ou do portal.
5. **Salvar / Exportar .xlsx**: gera as abas *Resumo*, *Contratos Engenharia*, *Ordens de Serviço*, *Empenhos* e
   *Ocorrências*. Os links são hiperlinks nativos, o cabeçalho é estilizado, as larguras são automáticas, o painel
   fica congelado e o autofiltro vem ligado.

### Como os vínculos são feitos (coluna "Critério de Vínculo")

| Critério | Confiança |
|---|---|
| Nº do contrato informado no registro (coluna "Contrato" da OS ou do empenho) | alta |
| Nº do contrato citado no histórico ("contrato nº 12/2025") | alta |
| Mesmo fornecedor (CNPJ/CPF ou nome) | indício: conferir no portal |

Na aba *Empenhos* também entram os empenhos que passam no filtro temático mas não têm contrato localizado
(por exemplo, dispensas).

## Ajustar portais sem recompilar (`config_portais.json`)

- `urls_municipios`: cadastra ou corrige URLs (ex.: `"Aquidauana": "http://.../transparencia/"`). Outro caminho é o
  menu **Configuração → Importar planilha de URLs**, que aceita o mesmo formato de `Robo_1_transp.xlsx`.
- `perfis.<perfil>.rotas.<tipo>`: rotas candidatas, em ordem, com `"formato": "json"` ou `"html"`. Aceitam os
  marcadores `{ano}`, `{empresa}`, `{data_ini}` e `{data_fim}`.
- `perfis.<perfil>.formulario`: nomes dos campos de ano e data e dos botões "Consultar" das telas ASP.NET.
- `sinonimos_colunas`: títulos de coluna (ou chaves JSON) reconhecidos para cada campo.
- `municipios.<Nome>`: ajustes por município (`perfil`, `empresa`, `rotas` próprias).
- `palavras_chave` / `termos_exclusao`: também podem ser editados na aba **Palavras-chave**.

Depois de editar, use **Configuração → Recarregar configuração**.

### Diagnóstico (quando um portal não retorna dados)

Na aba **Diagnóstico**, informe a URL ou clique em "Usar município marcado" e depois em **Inspecionar URL**.
Outra opção é abrir a tela do portal no navegador, salvar com Ctrl+S e usar **Abrir HTML salvo**. O relatório
mostra o perfil detectado, os campos do formulário, os botões, os links de Contratos/OS/Empenhos e as tabelas com o
mapeamento de colunas sugerido, e diz o que incluir no JSON. Se o conteúdo vier por AJAX, abra no navegador
F12 → Rede → XHR, copie a URL da requisição JSON e cadastre-a como rota `"formato": "json"`.

## Portais SCPI (Fiorilli): como os dados são lidos

A maioria dos municípios da lista usa o SCPI. O robô lê a API pública **Dados Abertos** desse sistema (o botão
"API {ARQ}" do portal), com as rotas e campos documentados pela Fiorilli:

- **Contratos:** `VersaoJson/LicitacoesEContratos/?ConectarExercicio={ano}&Listagem=Contratos&Exercicio={ano}`
  (todas as entidades). Campos: `CODIGO` (ex.: `0169/26`), `CONTRATONUM` (ex.: `000145`), `ENTIDADE`, `FORNECEDOR`,
  `INSMF` (CNPJ), `OBJETO_COMPLETO`, `VALCON`, `DTASSI`, `VIGENI`/`VIGENF`, `TIPOCOOBRA`.
- **Empenhos:** `VersaoJson/Despesas/?Listagem=DespesasGerais`. A listagem consolidada (todas as entidades) dá
  HTTP 500 em alguns portais; por isso o robô consulta **uma entidade por vez** (`Empresa` 1 a 6) e, se o ano inteiro
  falhar, **mês a mês**. Campos: `EMPRESA`, `CODIGO`, `TPEM`, `NOMEFOR`, `CPFFORMATADO`, `EMPENHADO`, `DATAE`.
- **Detalhe do empenho:** `Listagem=DetalhesEmpenhoPorNumeroEmpenho` traz `NUMCONTRATO` (no formato do `CODIGO`
  do contrato), `CONTRATONUMDETALHADO` e `HISTORICO`. O robô detalha primeiro os empenhos dos fornecedores dos
  contratos de engenharia e depois os do mesmo tema (limite em `coleta.max_detalhes_empenho_por_municipio`), e
  vincula pelo número informado pelo portal. Esse detalhe também é o **Link Empenho**, que abre sem sessão.
- **Link Contrato:** o SCPI não tem página pública por contrato. O robô procura o contrato no **PNCP** (Portal
  Nacional de Contratações Públicas, `pncp.gov.br`), onde os municípios publicam os contratos da Lei 14.133, e usa a
  página dele (com o arquivo do contrato). A correspondência exige dois indícios: nº (`CONTRATONUM`) + CNPJ do
  fornecedor, ou um deles + data de assinatura. Se o contrato não estiver no PNCP, o link abre os contratos do
  exercício em formato Dados Abertos e a coluna Observações indica o número a procurar (Ctrl+F). A consulta ao PNCP
  pode ser desligada em `config_portais.json` → `pncp.ativo`.

- **Ficha do Empenho:** a nota de empenho oficial do SCPI só abre dentro da navegação do portal (não há link
  público). Por isso o robô monta uma ficha em HTML com os dados oficiais do detalhe do empenho (credor, valores,
  licitação, contrato, classificação da despesa e histórico), com o link da fonte para conferência e um botão
  "Imprimir / Salvar como PDF". A ficha não substitui a nota oficial. No Streamlit, use **Baixar planilha + fichas
  de empenho (.zip)** e extraia tudo na mesma pasta; no `.exe`, a pasta `<nome da planilha>_fichas` é criada ao lado
  da planilha. A coluna **Ficha do Empenho** da planilha abre a ficha.

## Municípios sem portal cadastrado (busca no PNCP)

Para os municípios das áreas que não têm URL de Portal da Transparência na planilha de links (marcados "via PNCP"),
e para os portais que não responderem durante a pesquisa, o robô busca os contratos do município no **PNCP**
(`pncp.gov.br`), aplica o mesmo filtro de engenharia e usa a página do contrato no PNCP como **Link Contrato**.
O PNCP não publica ordens de serviço nem empenhos, então essas colunas ficam vazias e a coluna **Perfil do Portal**
mostra "PNCP". Para desligar: `config_portais.json` → `pncp.usar_quando_sem_portal: false`. Quando a URL do portal
for cadastrada (`urls_municipios`), o município passa a ser pesquisado pelo portal normalmente.

A aba **Diagnóstico** testa essas rotas e mostra quantos registros e quais campos vieram de cada portal.

## Observações importantes

- A maior parte das URLs segue o padrão **SCPI** (portas 8079/5656, `rcmsuporte`). As rotas do perfil
  `fiorilli_scpi` (`Default.aspx?AcessoIndividual=...` e `VersaoJson/...`) são **candidatas** e precisam ser
  confirmadas em cada portal pela aba Diagnóstico. Quando nenhuma rota responde, o robô procura sozinho, na página
  inicial, links de "Contratos", "Ordens de Serviço" e "Empenhos".
- Portais que só renderizam com JavaScript, sem endpoint JSON acessível, não são lidos por este motor
  (requests + BeautifulSoup). Nesses casos, cadastre a rota JSON/AJAX como explicado acima.
- `permitir_ssl_inseguro: true` refaz a requisição sem verificar o certificado apenas quando o certificado do
  portal é inválido. É uma consulta pública e somente leitura, e o aviso fica registrado no log. Para exigir
  certificado válido, mude para `false`.
- **Paranaíba** e **Três Lagoas** têm URL, mas não constam em nenhuma das 18 áreas de 2027. Aparecem com Área "—" e
  podem ser selecionados individualmente. 38 municípios das áreas ainda não têm URL e aparecem em vermelho.

## Robustez da coleta

- **Erros 500 não são repetidos:** o erro da aplicação (ex.: "Erro de Servidor no Aplicativo") é sempre o mesmo; o
  robô só repete 429/502/503/504 e falhas de conexão (`rede.repetir_em_status`). Antes cada 500 custava ~9 s.
- **Detecção do SCPI pela API:** se a página inicial não abrir ou não tiver as marcas do SCPI, o robô testa a API
  Dados Abertos (`VersaoJson`) antes de desistir.
- **Rotas alternativas:** contratos por entidade quando a listagem consolidada falhar; empenhos consolidados como
  último recurso; mês a mês quando o ano inteiro falhar.
- **Contratos do ano anterior ainda vigentes:** obras contratadas no ano anterior e em execução no ano pesquisado
  entram na lista (coluna Observações: "ainda vigente em …"), e os empenhos do ano são vinculados a elas
  (`coleta.incluir_contratos_vigentes_ano_anterior`).
- **Vínculo pelo nº do contrato:** além do código do portal (`NUMCONTRATO`), o robô usa o `CONTRATONUMDETALHADO`
  (ex.: `004525` = contrato 45/2025) e o nº citado no histórico, comparando com o `CONTRATONUM` do contrato.
- **PNCP como reserva:** usado quando o município não tem portal cadastrado, quando o portal não abre e quando o
  portal abre mas não entrega contratos. Página do PNCP que falha é pulada (até 3) em vez de encerrar a busca.

## Testes

```bash
python -m unittest discover -s tests -v
```
