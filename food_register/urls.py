from django.urls import path

from .views import (
    CategoriasView,
    ConfirmarNotaView,
    DashboardView,
    ExtrairProdutosView,
    ItensPeriodoView,
    NotaDetailView,
    NotasListView,
)

urlpatterns = [
    path("produtos/extrair/", ExtrairProdutosView.as_view(), name="produtos-extrair"),
    # "produtos/classificar/" (SLM local) está desligada: a classificação é
    # feita em "produtos/extrair/".
    path("categorias/", CategoriasView.as_view(), name="categorias"),
    # "notas/confirmar/" precisa vir antes do detalhe dinâmico.
    path("notas/confirmar/", ConfirmarNotaView.as_view(), name="notas-confirmar"),
    path("notas/", NotasListView.as_view(), name="notas"),
    path(
        "notas/<str:chave_acesso>/",
        NotaDetailView.as_view(),
        name="nota-detalhe",
    ),
    path("itens/", ItensPeriodoView.as_view(), name="itens"),
    path("dashboard/", DashboardView.as_view(), name="dashboard"),
]
