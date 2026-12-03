"""Aceite do Termo de Uso no primeiro acesso e a cada nova versão (RF024, RN015).

O `TermoDeUsoMiddleware` vem logo depois do `LoginRequiredMiddleware`: o usuário autenticado
que ainda não aceitou a versão vigente só alcança a tela do termo e a saída. As rotas públicas
(`@login_not_required`) continuam abertas, como antes.
"""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import logout
from django.http import HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.http import url_has_allowed_host_and_scheme, urlencode
from django.views.decorators.cache import never_cache

from core.termo import (
    VERSAO_VIGENTE,
    aceitou_vigente,
    registrar_aceite,
    texto_html,
    ultimo_aceite,
)

ROTAS_LIVRES = {"web:termo_de_uso", "web:logout"}


class TermoDeUsoMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not getattr(settings, "TERMO_DE_USO_OBRIGATORIO", True):
            return None
        if not request.user.is_authenticated:
            return None  # o LoginRequiredMiddleware já tratou
        if not getattr(view_func, "login_required", True):
            return None  # rota pública: saúde, login, definição de senha
        if request.resolver_match and request.resolver_match.view_name in ROTAS_LIVRES:
            return None
        if aceitou_vigente(request.user):
            return None
        destino = reverse("web:termo_de_uso")
        if request.method == "GET":
            return redirect(f"{destino}?{urlencode({'next': request.get_full_path()})}")
        return redirect(destino)


def _destino_seguro(request) -> str:
    destino = request.POST.get("next") or request.GET.get("next") or ""
    if url_has_allowed_host_and_scheme(
        destino, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return destino
    return reverse("web:inicio")


@never_cache
def termo_de_uso(request):
    """Mostra o termo; quem ainda não aceitou a versão vigente aceita ou sai."""
    if request.method == "POST":
        acao = request.POST.get("acao")
        if acao == "aceitar":
            registrar_aceite(request.user)
            return redirect(_destino_seguro(request))
        if acao == "recusar":
            logout(request)
            messages.info(
                request, "Sessão encerrada: o uso do FAROL depende do aceite do Termo de Uso."
            )
            return redirect("web:login")
        return HttpResponseBadRequest("Ação desconhecida.")
    contexto = {
        "texto": texto_html(),
        "versao": VERSAO_VIGENTE,
        "aceito": aceitou_vigente(request.user),
        "ultimo_aceite": ultimo_aceite(request.user),
        "next": _destino_seguro(request),
    }
    return render(request, "web/termo_de_uso.html", contexto)
