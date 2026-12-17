from django.contrib import admin
from django.contrib.auth.admin import UserAdmin
from .models import Categorias, Subcategorias, Usuarios


@admin.register(Usuarios)
class CustomUserAdmin(UserAdmin):
    ordering = ('email',)

    list_display = ('email', 'nome_completo', 'is_staff')

    fieldsets = (
        (None, {'fields': ('email', 'password')}),
        ('Informações Pessoais', {'fields': ('nome_completo',)}),
        ('Permissões', {'fields': ('is_active', 'is_staff', 'is_superuser', 'groups', 'user_permissions')}),
        ('Datas Importantes', {'fields': ('last_login', 'date_joined')})
    )

    add_fieldsets = (
        (None, {
            'classes':('wide',),
            'fields':('email', 'nome_completo', 'password1', 'password2'),
        }),
    )


class SubcategoriasInline(admin.TabularInline):
    model = Subcategorias
    extra = 0
    ordering = ('id',)


@admin.register(Categorias)
class CategoriasAdmin(admin.ModelAdmin):
    list_display = ('id', 'categoria')
    search_fields = ('categoria', 'subcategorias__subcategoria')
    ordering = ('id',)
    inlines = (SubcategoriasInline,)


@admin.register(Subcategorias)
class SubcategoriasAdmin(admin.ModelAdmin):
    list_display = ('id', 'subcategoria', 'categoria_fk')
    list_filter = ('categoria_fk',)
    search_fields = ('subcategoria',)
    ordering = ('categoria_fk_id', 'id')



