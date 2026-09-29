from django.contrib.auth.models import AbstractUser
from django.db import models

class Company(models.Model):
    name = models.CharField(max_length=200, unique=True)
    def __str__(self):
        return self.name

class User(AbstractUser):
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.SET_NULL)
    phone = models.CharField(max_length=50, blank=True)
    position = models.CharField(max_length=100, blank=True)
    department = models.CharField(max_length=100, blank=True)
    time_zone = models.CharField(max_length=100, default="Asia/Kuala_Lumpur")
    font_family = models.CharField(max_length=20, default="system", choices=[("system", "System default"), ("segoe", "Segoe UI"), ("arial", "Arial"), ("verdana", "Verdana"), ("georgia", "Georgia")])
    font_size = models.PositiveSmallIntegerField(default=16, choices=[(14, "Small"), (16, "Default"), (18, "Large"), (20, "Extra large")])
    must_change_password = models.BooleanField(default=True)

    @property
    def role(self):
        if self.is_superuser:return "admin"
        return "staff" if self.groups.filter(name="Support").exists() else "customer"

    @property
    def role_label(self):
        return {"admin":"Admin", "staff":"Staff", "customer":"Customer"}[self.role]
