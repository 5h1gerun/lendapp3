from django.contrib import admin

from .models import Category, Equipment, Loan


@admin.register(Equipment)
class EquipmentAdmin(admin.ModelAdmin):
    list_display = (
        "name",
        "category", "location", "status",
    )
    list_select_related = ("category",)
    list_filter = ("category", "status")
    search_fields = ("name", "location")


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ("name",)


@admin.register(Loan)
class LoanAdmin(admin.ModelAdmin):
    list_display = ("equipment", "borrower", "borrowed_at", "due_date", "returned_at")
    list_select_related = ("equipment", "borrower")
