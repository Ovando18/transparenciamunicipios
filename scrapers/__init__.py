"""Motor de coleta modular dos Portais da Transparência municipais."""
from .base import Cancelado, Documento, Http  # noqa: F401
from .detector import criar_scraper, detectar_perfil  # noqa: F401
from .inspector import inspecionar_html, inspecionar_url  # noqa: F401
from .portal_scraper import REGISTRO, ROTULO, TIPOS, PortalScraper  # noqa: F401
