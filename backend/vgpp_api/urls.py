from django.urls import path
from .api import api

urlpatterns = [path("vbgramg/vgpp/api/", api.urls)]
