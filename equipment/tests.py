from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management import call_command
from io import StringIO
from django.db import IntegrityError, connection, transaction
from django.db.migrations.executor import MigrationExecutor
from django.db.models.deletion import ProtectedError
from django.test import TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from .models import Category, Equipment, Loan


class EquipmentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.alice = get_user_model().objects.create_user(username="alice", password="password")
        cls.bob = get_user_model().objects.create_user(username="bob", password="password")
        cls.category = Category.objects.create(name="PC")
        cls.other_category = Category.objects.create(name="音響")
        cls.item = Equipment.objects.create(name="ノートPC", location="教室", category=cls.category)
        cls.other = Equipment.objects.create(name="マイク", location="倉庫", category=cls.other_category)

    def lend(self, days=7):
        self.client.force_login(self.alice)
        return self.client.post(reverse("equipment:lend", args=[self.item.pk]), {"days": days})

    def test_category_filter_and_invalid_input(self):
        response = self.client.get(reverse("equipment:list"), {"category": self.category.pk})
        self.assertContains(response, self.item.name)
        self.assertNotContains(response, self.other.name)
        self.assertEqual(list(response.context["items"]), [self.item])
        self.assertContains(response, "selected>PC")
        self.assertEqual(self.client.get("/", {"category": "abc"}).status_code, 400)
        self.assertEqual(self.client.get("/", {"category": "9" * 100}).status_code, 400)

    def test_category_crud_and_set_null(self):
        self.client.force_login(self.alice)
        response = self.client.post(reverse("equipment:category_create"), {"name": "工具"})
        self.assertRedirects(response, reverse("equipment:category_list"))
        category = Category.objects.get(name="工具")
        self.client.post(reverse("equipment:category_update", args=[category.pk]), {"name": "工具類"})
        category.refresh_from_db()
        self.assertEqual(category.name, "工具類")
        response = self.client.post(reverse("equipment:category_create"), {"name": ""})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].errors)
        self.client.get(reverse("equipment:category_delete", args=[self.category.pk]))
        self.assertTrue(Category.objects.filter(pk=self.category.pk).exists())
        self.client.post(reverse("equipment:category_delete", args=[self.category.pk]))
        self.item.refresh_from_db()
        self.assertIsNone(self.item.category)

    def test_equipment_form_saves_category(self):
        self.client.force_login(self.alice)
        response = self.client.post(reverse("equipment:create"), {
            "name": "タブレット", "location": "棚", "category": self.category.pk,
        })
        self.assertRedirects(response, reverse("equipment:list"))
        self.assertEqual(Equipment.objects.get(name="タブレット").category, self.category)

    def test_seed_demo_can_run_twice(self):
        call_command("seed_demo", stdout=StringIO())
        counts = (Category.objects.count(), Equipment.objects.count())
        call_command("seed_demo", stdout=StringIO())
        self.assertEqual((Category.objects.count(), Equipment.objects.count()), counts)
        self.assertTrue(Category.objects.filter(name="周辺機器").exists())

    def test_category_and_equipment_edit_pages_render(self):
        self.client.force_login(self.alice)
        for name, args in (("category_list", []), ("category_create", []),
                           ("category_update", [self.category.pk]), ("create", []),
                           ("update", [self.item.pk])):
            self.assertEqual(self.client.get(reverse(f"equipment:{name}", args=args)).status_code, 200)

    def test_all_loan_periods_and_return_history(self):
        for days in (3, 7, 14):
            with self.subTest(days=days):
                self.assertEqual(self.lend(days).status_code, 302)
                loan = self.item.current_loan
                self.assertEqual(loan.borrower, self.alice)
                self.assertEqual(loan.due_date, timezone.localdate() + timedelta(days=days))
                self.item.refresh_from_db()
                self.assertEqual(self.item.status, "lent")
                response = self.client.post(reverse("equipment:return", args=[self.item.pk]), {"source": "my"})
                self.assertRedirects(response, reverse("equipment:my_loans"))
                loan.refresh_from_db()
                self.assertIsNotNone(loan.returned_at)
                self.item.refresh_from_db()
                self.assertEqual(self.item.status, "available")
                self.assertIsNone(self.item.current_loan)
        self.assertEqual(self.item.loans.count(), 3)

    def test_invalid_period_and_double_lending(self):
        self.client.force_login(self.alice)
        for value in ("0", "-1", "4", "abc", ""):
            self.assertEqual(self.lend(value).status_code, 400)
        self.assertFalse(Loan.objects.exists())
        self.lend()
        self.client.force_login(self.bob)
        self.client.post(reverse("equipment:lend", args=[self.item.pk]), {"days": 3})
        self.assertEqual(Loan.objects.count(), 1)
        self.assertEqual(self.item.current_loan.borrower, self.alice)
        with self.assertRaises(IntegrityError), transaction.atomic():
            Loan.objects.create(equipment=self.item, borrower=self.bob, due_date=timezone.localdate())

    def test_own_loans_and_return_permission(self):
        self.lend()
        loan = self.item.current_loan
        self.client.force_login(self.bob)
        response = self.client.get(reverse("equipment:my_loans"))
        self.assertEqual(list(response.context["loans"]), [])
        self.assertContains(response, "まだ貸出がありません")
        response = self.client.post(reverse("equipment:return", args=[self.item.pk]), {"source": "my"})
        self.assertEqual(response.status_code, 403)
        loan.refresh_from_db()
        self.assertIsNone(loan.returned_at)
        self.client.force_login(self.alice)
        self.assertContains(self.client.get(reverse("equipment:my_loans")), self.item.name)

    def test_get_requests_do_not_change_loans(self):
        self.client.force_login(self.alice)
        self.client.get(reverse("equipment:lend", args=[self.item.pk]))
        self.assertFalse(Loan.objects.exists())
        self.lend()
        self.client.get(reverse("equipment:return", args=[self.item.pk]))
        self.assertIsNotNone(self.item.current_loan)

    def test_overdue_today_and_returned_display(self):
        self.lend()
        loan = self.item.current_loan
        loan.due_date = timezone.localdate() - timedelta(days=1)
        loan.save()
        for url in ("/", "/my/", reverse("equipment:history", args=[self.item.pk])):
            self.assertContains(self.client.get(url), 'class="overdue"')
            self.assertContains(self.client.get(url), "期限切れ")
        loan.due_date = timezone.localdate()
        loan.save()
        self.assertNotContains(self.client.get("/my/"), "期限切れ")
        loan.due_date = timezone.localdate() - timedelta(days=1)
        loan.returned_at = timezone.now()
        loan.save()
        self.assertNotContains(self.client.get("/my/"), "期限切れ")
        self.assertContains(self.client.get("/my/"), "返却済み")

    def test_history_is_scoped_to_equipment_and_keeps_returns(self):
        self.lend()
        self.client.post(reverse("equipment:return", args=[self.item.pk]))
        self.lend()
        response = self.client.get(reverse("equipment:history", args=[self.item.pk]))
        self.assertEqual(len(response.context["loans"]), 2)
        self.assertContains(response, "返却済み")
        self.assertContains(response, "貸出中")
        response = self.client.get(reverse("equipment:history", args=[self.other.pk]))
        self.assertEqual(len(response.context["loans"]), 0)
        self.assertEqual(self.client.get("/999999/history/").status_code, 404)

    def test_anonymous_access(self):
        for name, args in (("my_loans", []), ("category_list", []), ("category_create", []),
                           ("category_update", [self.category.pk]), ("category_delete", [self.category.pk]),
                           ("create", []), ("update", [self.item.pk]), ("delete", [self.item.pk]),
                           ("lend", [self.item.pk]), ("return", [self.item.pk])):
            url = reverse(f"equipment:{name}", args=args)
            self.assertRedirects(self.client.get(url), f"/accounts/login/?next={url}")
            self.assertEqual(self.client.post(url).status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_borrower_is_protected(self):
        self.lend()
        with self.assertRaises(ProtectedError):
            self.alice.delete()

    def test_list_query_count_does_not_grow_per_equipment(self):
        self.lend()
        self.client.logout()
        with self.assertNumQueries(3):
            self.client.get("/")
        for index in range(5):
            Equipment.objects.create(name=f"備品{index}", location="棚", category=self.category)
        with self.assertNumQueries(3):
            self.client.get("/")


class LegacyMigrationTests(TransactionTestCase):
    """旧版の貸出情報が削除前にLoanへ移されることを確認する。"""

    def setUp(self):
        self.executor = MigrationExecutor(connection)
        self.executor.migrate([("equipment", "0001_initial")])
        self.apps = self.executor.loader.project_state([("equipment", "0001_initial")]).apps

    def tearDown(self):
        # 失敗ケースでも旧レコードを解消して最新スキーマへ戻す。
        executor = MigrationExecutor(connection)
        if ("equipment", "0002_category_remove_equipment_borrower_and_more") not in executor.loader.applied_migrations:
            self.apps.get_model("equipment", "Equipment").objects.all().delete()
        executor.migrate(executor.loader.graph.leaf_nodes())
        super().tearDown()

    def test_existing_active_loan_is_preserved(self):
        user = get_user_model().objects.create_user(username="legacy")
        old_equipment = self.apps.get_model("equipment", "Equipment")
        item = old_equipment.objects.create(name="旧備品", location="教室", status="lent",
                                           borrower=user.username, due_date=timezone.localdate())
        executor = MigrationExecutor(connection)
        target = [("equipment", "0002_category_remove_equipment_borrower_and_more")]
        executor.migrate(target)
        apps = executor.loader.project_state(target).apps
        loan = apps.get_model("equipment", "Loan").objects.get(equipment_id=item.pk)
        self.assertEqual(loan.borrower_id, user.pk)
        self.assertEqual(loan.due_date, timezone.localdate())
        self.assertIsNone(loan.returned_at)

    def test_invalid_legacy_loan_aborts_without_losing_data(self):
        old_equipment = self.apps.get_model("equipment", "Equipment")
        item = old_equipment.objects.create(name="不正な旧備品", location="教室", status="lent",
                                           borrower="存在しないユーザー", due_date=timezone.localdate())
        with self.assertRaisesRegex(RuntimeError, "移行できません"):
            MigrationExecutor(connection).migrate([
                ("equipment", "0002_category_remove_equipment_borrower_and_more"),
            ])
        self.assertEqual(old_equipment.objects.get(pk=item.pk).borrower, "存在しないユーザー")
