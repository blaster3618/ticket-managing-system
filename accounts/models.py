from django.contrib.auth.models import AbstractUser
from django.db import models

class Company(models.Model):
    name = models.CharField(max_length=200, unique=True)
    def __str__(self):
        return self.name

class User(AbstractUser):
    requester_type = models.CharField(max_length=10, choices=[("customer", "Customer"), ("employee", "Employee")], default="customer")
    company = models.ForeignKey(Company, null=True, blank=True, on_delete=models.PROTECT)
    must_change_password = models.BooleanField(default=True)
