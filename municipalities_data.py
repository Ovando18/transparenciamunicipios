"""Dados de municípios (URLs dos Portais da Transparência) e divisão por Áreas 2027.

Fontes:
  - Robo_1_transp (1).xlsx                -> URLS_PORTAIS
  - DIVISAO_MUNICIPIOS_2027_Sorteado.xlsx -> AREAS_2027

A correspondência entre as duas tabelas é feita por nome normalizado
(sem acentos, maiúsculas, espaços colapsados), de modo que
"PARAISO DAS ÁGUAS" == "Paraíso das Águas".
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field


def normalizar(texto: str) -> str:
    """Remove acentos, converte para maiúsculas e colapsa espaços."""
    if texto is None:
        return ""
    texto = unicodedata.normalize("NFKD", str(texto))
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = re.sub(r"\s+", " ", texto).strip().upper()
    return texto


# ---------------------------------------------------------------------------
# Tabela de Municípios e URLs (Robo_1_transp (1).xlsx)
# ---------------------------------------------------------------------------
URLS_PORTAIS: dict[str, str] = {
    "Água Clara": "http://45.183.236.226:8079/transparencia/",
    "Alcinópolis": "http://45.173.125.13:8079/transparencia/",
    "Amambai": "http://177.67.190.178:5656/transparencia/",
    "Aparecida do Taboado": "http://143.0.127.202:8079/transparencia/",
    "Aral Moreira": "http://177.73.104.13:8079/transparencia/",
    "Bataguassu": "http://45.182.157.6:8079/transparencia/",
    "Bela Vista": "http://191.5.174.198:8079/transparencia/",
    "Bonito": "http://45.188.183.155:8079/transparencia/",
    "Brasilândia": "http://187.17.197.14:8079/transparencia/",
    "Cassilândia": "http://45.189.53.3:8076/transparencia/",
    "Chapadão do Sul": "https://pmchapadao.rcmsuporte.com.br/transparencia/",
    "Coronel Sapucaia": "https://coronelsapucaia.rcmsuporte.com.br:8079/transparencia/",
    "Corumbá": "https://scpi.corumba.ms.gov.br/transparencia/",
    "Costa Rica": "http://pmcostarica.rcmsuporte.com.br:8079/transparencia/",
    "Coxim": "http://pmcoxim.rcmsuporte.com.br:8079/transparencia/Default.aspx",
    "Dois Irmãos do Buriti": "http://transparencia.doisirmaosdoburiti.ms.gov.br:8079/transparencia/",
    "Eldorado": "https://scpi.eldorado.rcmsuporte.com.br/transparencia/",
    "Glória de Dourados": "http://177.73.106.211:5656/Transparencia/",
    "Guia Lopes da Laguna": "http://45.171.204.95:8079/transparencia/",
    "Inocência": "http://179.125.63.161:8079/transparencia/",
    "Itaporã": "https://transparencia.itapora.ms.gov.br/Transparencia/",
    "Ivinhema": "https://transparencia.ivinhema.ms.gov.br/transparencia/",
    "Japorã": "http://181.191.195.74:5656/transparencia/",
    "Jaraguari": "http://pmjaraguari.rcmsuporte.com.br:8079/transparencia/",
    "Juti": "http://177.73.104.96:5656/transparencia/",
    "Miranda": "http://168.228.168.93:5656/transparencia/",
    "Nova Alvorada do Sul": "https://transparencia.novaalvoradadosul.ms.gov.br/transparencia/",
    "Paraíso das Águas": "http://170.81.37.97:8079/transparencia/",
    "Paranaíba": "http://45.184.83.32:8079/Transparencia/",
    "Paranhos": "http://45.179.174.190:8079/transparencia/",
    "Pedro Gomes": "http://45.6.108.122:5656/transparencia/",
    "Ponta Porã": "https://contabilidade.pontapora.ms.gov.br/transparencia/",
    "Ribas do Rio Pardo": "http://45.174.220.245:8079/transparencia/",
    "São Gabriel do Oeste": "https://appsaogabriel.rcmsuporte.com.br:8086/transparencia/",
    "Selvíria": "http://45.186.221.158:5656/transparencia/",
    "Sete Quedas": "http://transparencia.setequedas.ms.gov.br:8079/transparencia/",
    "Sidrolândia": "http://187.6.86.78:5656/transparencia/",
    "Sonora": "http://pmsonora.rcmsuporte.com.br:8079/transparencia/",
    "Três Lagoas": "http://pmtreslagoas.rcmsuporte.com.br:8079/transparencia/",
}


# ---------------------------------------------------------------------------
# Divisão por Áreas 2027 (DIVISAO_MUNICIPIOS_2027_Sorteado.xlsx)
# ---------------------------------------------------------------------------
AREAS_2027: dict[str, dict] = {
    "01": {"responsavel": "GUILHERME", "municipios": ["ANGÉLICA", "IVINHEMA", "GLÓRIA DE DOURADOS", "DEODÁPOLIS"]},
    "02": {"responsavel": "CELSO", "municipios": ["TERENOS", "DOIS IRMÃOS DO BURITI", "AQUIDAUANA", "ANASTÁCIO"]},
    "03": {"responsavel": "SHELLTON", "municipios": ["BONITO", "BELA VISTA", "PORTO MURTINHO", "CARACOL"]},
    "04": {"responsavel": "CÉSAR", "municipios": ["CORUMBÁ", "LADÁRIO", "MIRANDA", "BODOQUENA"]},
    "05": {"responsavel": "DIOGO", "municipios": ["CHAPADÃO DO SUL", "COSTA RICA", "PARAISO DAS ÁGUAS"]},
    "06": {"responsavel": "ANTONIO", "municipios": ["COXIM", "SONORA", "PEDRO GOMES", "ALCINÓPOLIS"]},
    "07": {"responsavel": "ROGÉRIO", "municipios": ["FÁTIMA DO SUL", "VICENTINA", "JATEÍ", "ITAPORÃ", "DOURADINA"]},
    "08": {"responsavel": "MARCELINO", "municipios": ["SÃO GABRIEL DO OESTE", "RIO VERDE", "CAMAPUÃ", "FIGUEIRÃO"]},
    "09": {"responsavel": "MÁRCIO", "municipios": ["NOVA ANDRADINA", "BATAYPORÃ", "TAQUARUSSU", "NOVO HORIZONTE DO SUL"]},
    "10": {"responsavel": "ADALBERTO", "municipios": ["PONTA PORÃ", "ANTONIO JOÃO", "ARAL MOREIRA", "MARACAJU"]},
    "11": {"responsavel": "DAYANE", "municipios": ["RIO BRILHANTE", "NOVA ALVORADA DO SUL", "RIBAS DO RIO PARDO", "ÁGUA CLARA"]},
    "12": {"responsavel": "EDILBERTO", "municipios": ["JARAGUARI", "BANDEIRANTES", "RIO NEGRO", "CORGUINHO", "ROCHEDO"]},
    "13": {"responsavel": "THARLEY", "municipios": ["SIDROLÂNDIA", "NIOAQUE", "JARDIM", "GUIA LOPES DA LAGUNA"]},
    "14": {"responsavel": "JOSÉ EDUARDO", "municipios": ["AMAMBAI", "CORONEL SAPUCAIA", "PARANHOS", "SETE QUEDAS", "TACURU"]},
    "15": {"responsavel": "DERICK", "municipios": ["IGUATEMI", "ITAQUIRAÍ", "ELDORADO", "MUNDO NOVO", "JAPORÃ"]},
    "16": {"responsavel": "ALISON", "municipios": ["NAVIRAÍ", "LAGUNA CARAPÃ", "CAARAPÓ", "JUTI"]},
    "17": {"responsavel": "JUAREZ", "municipios": ["APARECIDA DO TABOADO", "SELVÍRIA", "CASSILÂNDIA", "INOCÊNCIA"]},
    "18": {"responsavel": "LUIZ", "municipios": ["BRASILÂNDIA", "SANTA RITA DO PARDO", "BATAGUASSU", "ANAURILÂNDIA"]},
}

# Grafia de exibição para municípios que constam nas Áreas mas não na tabela de URLs
NOMES_EXIBICAO_EXTRA: dict[str, str] = {
    "ANGELICA": "Angélica", "DEODAPOLIS": "Deodápolis", "TERENOS": "Terenos",
    "AQUIDAUANA": "Aquidauana", "ANASTACIO": "Anastácio", "PORTO MURTINHO": "Porto Murtinho",
    "CARACOL": "Caracol", "LADARIO": "Ladário", "BODOQUENA": "Bodoquena",
    "FATIMA DO SUL": "Fátima do Sul", "VICENTINA": "Vicentina", "JATEI": "Jateí",
    "DOURADINA": "Douradina", "RIO VERDE": "Rio Verde de Mato Grosso", "CAMAPUA": "Camapuã",
    "FIGUEIRAO": "Figueirão", "NOVA ANDRADINA": "Nova Andradina", "BATAYPORA": "Batayporã",
    "TAQUARUSSU": "Taquarussu", "NOVO HORIZONTE DO SUL": "Novo Horizonte do Sul",
    "ANTONIO JOAO": "Antônio João", "MARACAJU": "Maracaju", "RIO BRILHANTE": "Rio Brilhante",
    "BANDEIRANTES": "Bandeirantes", "RIO NEGRO": "Rio Negro", "CORGUINHO": "Corguinho",
    "ROCHEDO": "Rochedo", "NIOAQUE": "Nioaque", "JARDIM": "Jardim", "TACURU": "Tacuru",
    "IGUATEMI": "Iguatemi", "ITAQUIRAI": "Itaquiraí", "MUNDO NOVO": "Mundo Novo",
    "NAVIRAI": "Naviraí", "LAGUNA CARAPA": "Laguna Carapã", "CAARAPO": "Caarapó",
    "SANTA RITA DO PARDO": "Santa Rita do Pardo", "ANAURILANDIA": "Anaurilândia",
}

# Apelidos/variações de grafia -> chave normalizada canônica
APELIDOS: dict[str, str] = {
    "RIO VERDE DE MATO GROSSO": "RIO VERDE",
    "ANTONIO JOAO": "ANTONIO JOAO",
    "PARAISO DAS AGUAS": "PARAISO DAS AGUAS",
}


@dataclass
class Municipio:
    chave: str                     # nome normalizado (identificador)
    nome: str                      # nome de exibição
    area: str = ""                 # "01".."18" ou "" se fora das áreas
    responsavel: str = ""
    url: str = ""                  # URL base do portal ("" se não cadastrada)
    origem_url: str = "planilha"   # planilha | config

    @property
    def tem_url(self) -> bool:
        return bool(self.url)


@dataclass
class Catalogo:
    municipios: dict[str, Municipio] = field(default_factory=dict)
    avisos: list[str] = field(default_factory=list)

    def por_area(self, area: str) -> list[Municipio]:
        return [m for m in self.ordenados() if m.area == area]

    def ordenados(self) -> list[Municipio]:
        return sorted(self.municipios.values(), key=lambda m: normalizar(m.nome))

    def obter(self, nome: str) -> Municipio | None:
        chave = chave_municipio(nome)
        return self.municipios.get(chave)


def chave_municipio(nome: str) -> str:
    n = normalizar(nome)
    return APELIDOS.get(n, n)


def descricao_area(area: str, catalogo: "Catalogo | None" = None) -> str:
    info = AREAS_2027[area]
    nomes = []
    for bruto in info["municipios"]:
        chave = chave_municipio(bruto)
        if catalogo and chave in catalogo.municipios:
            nomes.append(catalogo.municipios[chave].nome)
        else:
            nomes.append(bruto.title())
    return f"Área {area} — Ref. 2027: {info['responsavel']} — " + ", ".join(nomes)


def construir_catalogo(overrides_urls: dict[str, str] | None = None) -> Catalogo:
    """Une a tabela de URLs com a divisão por áreas.

    overrides_urls: {nome_municipio: url} vindos do config_portais.json
    (permite cadastrar/corrigir URLs sem recompilar o .exe).
    """
    cat = Catalogo()

    for nome, url in URLS_PORTAIS.items():
        chave = chave_municipio(nome)
        cat.municipios[chave] = Municipio(chave=chave, nome=nome, url=url)

    for area, info in AREAS_2027.items():
        for bruto in info["municipios"]:
            chave = chave_municipio(bruto)
            m = cat.municipios.get(chave)
            if m is None:
                nome = NOMES_EXIBICAO_EXTRA.get(chave, bruto.title())
                m = Municipio(chave=chave, nome=nome)
                cat.municipios[chave] = m
            if m.area and m.area != area:
                cat.avisos.append(f"{m.nome} aparece nas áreas {m.area} e {area}; mantida a área {m.area}.")
                continue
            m.area = area
            m.responsavel = info["responsavel"]

    for nome, url in (overrides_urls or {}).items():
        if not url:
            continue
        chave = chave_municipio(nome)
        m = cat.municipios.get(chave)
        if m is None:
            m = Municipio(chave=chave, nome=nome)
            cat.municipios[chave] = m
        m.url = url.strip()
        m.origem_url = "config"

    for m in cat.ordenados():
        if not m.area:
            cat.avisos.append(f"{m.nome}: possui URL, mas não pertence a nenhuma das 18 áreas de 2027.")
        if not m.url:
            cat.avisos.append(f"{m.nome} (Área {m.area}): sem URL de portal cadastrada.")
    return cat
