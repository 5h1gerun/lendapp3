from datetime import timedelta

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Prefetch
from django.http import HttpResponseBadRequest, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .forms import CategoryForm, EquipmentForm
from .models import Category, Equipment, Loan


def equipment_list(request):
    items = Equipment.objects.select_related("category").prefetch_related(
        Prefetch("loans", queryset=Loan.objects.filter(returned_at__isnull=True)
                 .select_related("borrower"), to_attr="active_loans")
    )
    selected_category = request.GET.get("category", "")
    if selected_category:
        try:
            category_id = int(selected_category)
            if not 1 <= category_id <= 9223372036854775807:
                raise ValueError
        except ValueError:
            return HttpResponseBadRequest("カテゴリの指定が不正です。")
        items = items.filter(category_id=category_id)
    return render(request, "equipment/list.html", {
        "items": items, "categories": Category.objects.all(),
        "selected_category": selected_category, "today": timezone.localdate(),
    })


@login_required
def equipment_create(request):
    form = EquipmentForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("equipment:list")
    return render(request, "equipment/form.html", {"form": form})


@login_required
def equipment_update(request, pk):
    item = get_object_or_404(Equipment, pk=pk)
    form = EquipmentForm(request.POST if request.method == "POST" else None, instance=item)
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("equipment:list")
    return render(request, "equipment/form.html", {"form": form})


@login_required
def equipment_delete(request, pk):
    item = get_object_or_404(Equipment, pk=pk)
    if request.method == "POST":
        item.delete()
        return redirect("equipment:list")
    return render(request, "equipment/confirm_delete.html", {"item": item})


@login_required
def equipment_lend(request, pk):
    if request.method != "POST":
        get_object_or_404(Equipment, pk=pk)
        return redirect("equipment:list")
    try:
        days = int(request.POST.get("days", "7"))
        if days not in (3, 7, 14):
            raise ValueError
    except (ValueError, TypeError):
        return HttpResponseBadRequest("貸出期間は3日・7日・14日から選択してください。")
    with transaction.atomic():
        item = get_object_or_404(Equipment.objects.select_for_update(), pk=pk)
        if item.status == "available" and item.current_loan is None:
            Loan.objects.create(equipment=item, borrower=request.user,
                                due_date=timezone.localdate() + timedelta(days=days))
            item.status = "lent"
            item.save(update_fields=["status"])
        else:
            messages.error(request, "この備品はすでに貸出中です。")
    return redirect("equipment:list")


@login_required
def equipment_return(request, pk):
    destination = "equipment:my_loans" if request.POST.get("source") == "my" else "equipment:list"
    with transaction.atomic():
        item = get_object_or_404(Equipment.objects.select_for_update(), pk=pk)
        if request.method == "POST":
            loan = item.current_loan
            if loan:
                if loan.borrower_id != request.user.pk:
                    return HttpResponseForbidden("自分が借りている備品だけ返却できます。")
                loan.returned_at = timezone.now()
                loan.save(update_fields=["returned_at"])
                item.status = "available"
                item.save(update_fields=["status"])
    return redirect(destination)


@login_required
def my_loans(request):
    loans = Loan.objects.filter(borrower=request.user).select_related("equipment")
    return render(request, "equipment/my_loans.html", {"loans": loans, "today": timezone.localdate()})


def equipment_history(request, pk):
    item = get_object_or_404(Equipment.objects.select_related("category"), pk=pk)
    loans = item.loans.select_related("borrower")
    return render(request, "equipment/history.html", {
        "item": item, "loans": loans, "today": timezone.localdate(),
    })


@login_required
def category_list(request):
    return render(request, "equipment/category_list.html", {"categories": Category.objects.all()})


@login_required
def category_create(request):
    form = CategoryForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("equipment:category_list")
    return render(request, "equipment/category_form.html", {"form": form})


@login_required
def category_update(request, pk):
    category = get_object_or_404(Category, pk=pk)
    form = CategoryForm(request.POST if request.method == "POST" else None, instance=category)
    if request.method == "POST" and form.is_valid():
        form.save()
        return redirect("equipment:category_list")
    return render(request, "equipment/category_form.html", {"form": form})


@login_required
def category_delete(request, pk):
    category = get_object_or_404(Category, pk=pk)
    if request.method == "POST":
        category.delete()
        return redirect("equipment:category_list")
    return render(request, "equipment/category_confirm_delete.html", {"category": category})
