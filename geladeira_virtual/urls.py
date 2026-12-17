from django.contrib import admin
from django.urls import path, include
from rest_framework_simplejwt.views import TokenBlacklistView

urlpatterns = [
    path('admin/', admin.site.urls),
    path('auth/', include('djoser.urls')),
    path('auth/', include('djoser.urls.jwt')),
    path('auth/jwt/logout/', TokenBlacklistView.as_view(), name="token_blacklist"),
    path('api/', include('food_register.urls')),
    path('api/', include('chatbot.urls')),
    path("leitura-qrcode/", include("scrapping_module.urls")),
]
