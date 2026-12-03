"""Termo de Uso do FAROL (RF024, RN015).

O texto fica em `docs/termo-de-uso.md`, versionado com o código. Ao mudar o texto de forma
que exija novo aceite, suba `VERSAO_VIGENTE` e a linha de versão do documento juntas: todos
os usuários passam a ver o termo de novo no próximo acesso.
"""

import re
from functools import cache

from django.conf import settings
from django.db import transaction
from django.utils import timezone
from django.utils.html import escape
from django.utils.safestring import SafeString, mark_safe

from .models import AceiteTermo, RegistroAlteracao

VERSAO_VIGENTE = "1.0"
CAMINHO_TEXTO = settings.BASE_DIR / "docs" / "termo-de-uso.md"
CAMPO_AUDITORIA = "termo_de_uso"


def aceitou_vigente(usuario) -> bool:
    """O usuário já aceitou a versão vigente do termo."""
    return AceiteTermo.objects.filter(usuario=usuario, versao=VERSAO_VIGENTE).exists()


def ultimo_aceite(usuario) -> AceiteTermo | None:
    return AceiteTermo.objects.filter(usuario=usuario).first()


def registrar_aceite(usuario) -> AceiteTermo:
    """Registra o aceite da versão vigente e audita a mudança (NF009). Idempotente."""
    with transaction.atomic():
        anterior = ultimo_aceite(usuario)
        aceite, criado = AceiteTermo.objects.get_or_create(
            usuario=usuario, versao=VERSAO_VIGENTE, defaults={"data": timezone.now()}
        )
        if criado:
            RegistroAlteracao.objects.create(
                autor=usuario,
                modelo=usuario._meta.label_lower,
                objeto_id=str(usuario.pk),
                campo=CAMPO_AUDITORIA,
                valor_anterior=f"versão {anterior.versao}" if anterior else "",
                valor_novo=f"versão {VERSAO_VIGENTE} aceita",
            )
    return aceite


# --- Texto -----------------------------------------------------------------------------

_NEGRITO = re.compile(r"\*\*(.+?)\*\*")


def _inline(texto: str) -> str:
    return _NEGRITO.sub(r"<strong>\1</strong>", escape(texto))


def markdown_simples(fonte: str) -> SafeString:
    """Converte o subconjunto de Markdown usado no termo: `#`, `##`, listas `- ` e negrito.

    Todo o texto é escapado antes da conversão, então nenhum HTML do arquivo passa adiante.
    """
    partes = []
    for bloco in re.split(r"\n\s*\n", fonte.strip()):
        linhas = [linha.strip() for linha in bloco.strip().splitlines()]
        if linhas[0].startswith("## "):
            partes.append(f"<h2>{_inline(linhas[0][3:])}</h2>")
        elif linhas[0].startswith("# "):
            partes.append(f"<h1>{_inline(linhas[0][2:])}</h1>")
        elif all(linha.startswith("- ") for linha in linhas):
            itens = "".join(f"<li>{_inline(linha[2:])}</li>" for linha in linhas)
            partes.append(f"<ul>{itens}</ul>")
        else:
            partes.append(f"<p>{_inline(' '.join(linhas))}</p>")
    return mark_safe("\n".join(partes))  # noqa: S308 - montado só com trechos escapados


@cache
def texto_html() -> SafeString:
    """O termo vigente em HTML, lido uma vez por processo."""
    return markdown_simples(CAMINHO_TEXTO.read_text(encoding="utf-8"))
