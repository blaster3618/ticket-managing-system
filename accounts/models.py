from django.contrib.auth.models import AbstractUser
from django.db import models

class Company(models.Model):
    name = models.CharField(max_length=200, unique=True)
    def __str__(self):
        return self.name

class User(AbstractUser):
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.SET_NULL)
    must_change_password = models.BooleanField(default=True)

    @property
    def role(self):
        if self.is_superuser:return "admin"
        return "staff" if self.groups.filter(name="Support").exists() else "customer"

    @property
    def role_label(self):
        return {"admin":"Admin", "staff":"Staff", "customer":"Customer"}[self.role]
