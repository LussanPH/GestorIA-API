from django.urls import path

from .views import ChatView, TituloView

urlpatterns = [
    path("chat/", ChatView.as_view(), name="chat"),
    path("chat/titulo/", TituloView.as_view(), name="chat-titulo"),
]
