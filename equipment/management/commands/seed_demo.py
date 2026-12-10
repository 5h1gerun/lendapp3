from django.core.management.base import BaseCommand
from django.db import transaction

from equipment.models import Category, Equipment


class Command(BaseCommand):
    help = "確認用のカテゴリ3件と備品3件を作成します（既存データは変更しません）。"

    @transaction.atomic
    def handle(self, *args, **options):
        for category_name, equipment_name, location in (
            ("PC", "ノートPC", "情報教室"),
            ("音響", "マイク", "放送室"),
            ("周辺機器", "プロジェクター", "準備室"),
        ):
            category, _ = Category.objects.get_or_create(name=category_name)
            Equipment.objects.get_or_create(
                name=equipment_name, defaults={"location": location, "category": category},
            )
        self.stdout.write(self.style.SUCCESS("確認用カテゴリ・備品を用意しました。"))
