from django.db import models
from django.conf import settings
from django.contrib.auth.models import AbstractUser, BaseUserManager



class CustomUserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, email, password=None, **extra_fields):
        if not email:
            raise ValueError("O endereço de email é obrigatório!")

        email = self.normalize_email(email)
        user = self.model(email=email, **extra_fields)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_superuser(self, email, password=None, **extra_fields):
        extra_fields.setdefault('is_staff', True)
        extra_fields.setdefault('is_superuser', True)

        if extra_fields.get('is_staff') is not True:
            raise ValueError("superuser precisa ter is_staff=True.")
        if extra_fields.get('is_superuser') is not True:
            raise ValueError("superuser precisa ter is_superuser=True.")

        return self.create_user(email, password, **extra_fields)


class Usuarios(AbstractUser):
    username = None

    email = models.EmailField(unique=True)

    USERNAME_FIELD = 'email'

    REQUIRED_FIELDS = ['nome_completo']

    nome_completo = models.CharField(max_length=100)

    objects = CustomUserManager()


class NotasFiscais(models.Model):
    chave_acesso = models.CharField(primary_key=True, max_length=44)
    fk_usuario = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    data_compra = models.DateField(null=False)
    # Total líquido: soma dos itens − desconto. O bruto é a soma dos produtos.
    valor_total = models.DecimalField(max_digits=10, decimal_places=2)
    desconto = models.DecimalField(max_digits=10, decimal_places=2, default=0)
    cnpj = models.CharField(max_length=14, blank=True, default="")
    nome_estabelecimento = models.CharField(max_length=60, blank=True, default="")
    metodo_pag = models.CharField(max_length=20, blank=True, default="")


class Categorias(models.Model):
    # Nome exibido e também o texto que a LLM de extração devolve.
    categoria = models.CharField(max_length=50, blank=False, unique=True)


class Subcategorias(models.Model):
    # Nome exibido e também o texto que a LLM de extração devolve, junto com
    # o nome da categoria. Só é único dentro da mesma categoria.
    subcategoria = models.CharField(max_length=50, blank=False)
    categoria_fk = models.ForeignKey(
        Categorias, on_delete=models.PROTECT, related_name="subcategorias"
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["categoria_fk", "subcategoria"],
                name="subcategoria_unica_na_categoria",
            ),
        ]


class ProdutosNotasFiscais(models.Model):
    nota_fk = models.ForeignKey(NotasFiscais, on_delete=models.CASCADE)
    # Texto bruto do item na NFC-e. Usado para reaproveitar produtos já
    # cadastrados pelo usuário sem chamar a LLM.
    descricao = models.CharField(max_length=255, blank=True, default="")
    un = models.DecimalField(max_digits=10, decimal_places=3, blank=False)
    valor_unitario = models.DecimalField(max_digits=10, decimal_places=2, blank=False)
    valor_total = models.DecimalField(max_digits=10, decimal_places=2, blank=False)
    nome = models.CharField(max_length=100, blank=False)
    marca = models.CharField(max_length=50, blank=True, default="nao_identificada")
    # A categoria do produto é a da subcategoria (subcategoria_fk.categoria_fk).
    subcategoria_fk = models.ForeignKey(Subcategorias, on_delete=models.PROTECT)