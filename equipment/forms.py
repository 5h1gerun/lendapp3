from django import forms

from .models import Category, Equipment


class EquipmentForm(forms.ModelForm):
    class Meta:
        model = Equipment
        fields = ["name", "location", "category"]


class CategoryForm(forms.ModelForm):
    class Meta:
        model = Category
        fields = ["name"]
