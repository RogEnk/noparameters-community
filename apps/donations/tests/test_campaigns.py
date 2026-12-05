import time
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.donations.models import Campaign, DonationAdministrator, DonationSettings, Payment, PaymentAdjustment


class CampaignAdministrationTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser("staff", "staff@example.com", "password")
        self.admin = DonationAdministrator.objects.create(user=self.user)
        self.client.force_login(self.user)
        self.url = reverse("donations:campaigns")

    def verify_session(self):
        session = self.client.session
        session["donation_verified"] = {"user": self.user.pk, "version": self.admin.version, "at": time.time()}
        session.save()

    def test_requires_named_user_and_secure_recent_verification(self):
        self.assertRedirects(self.client.post(self.url, {"year": 2026, "target_usd": "100"}, secure=True),
                             reverse("donations:access"), fetch_redirect_response=False)
        self.verify_session()
        self.assertEqual(self.client.get(self.url).status_code, 403)
        self.admin.enabled = False
        self.admin.save(update_fields=["enabled"])
        self.assertEqual(self.client.get(self.url, secure=True).status_code, 403)
        self.assertFalse(Campaign.objects.exists())

    def test_expired_verification_redirects_without_saving_changes(self):
        self.verify_session()
        session = self.client.session
        proof = session["donation_verified"]
        proof["at"] = time.time() - 301
        session["donation_verified"] = proof
        session.save()
        response = self.client.post(self.url, {"year": 2026, "target_usd": "100"}, secure=True)
        self.assertRedirects(response, reverse("donations:access"), fetch_redirect_response=False)
        self.assertFalse(Campaign.objects.exists())
        response = self.client.get(response.url, secure=True)
        self.assertContains(response, "Any unsaved changes must be re-entered.")

    def test_add_edit_and_report_verified_progress(self):
        self.verify_session()
        response = self.client.post(self.url, {"year": 2026, "target_usd": "100.00"}, secure=True)
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        campaign = Campaign.objects.get(year=2026)
        Payment.objects.create(campaign=campaign, paypal_id="capture", gross_usd=Decimal("10.00"),
                               net_usd=Decimal("9.00"), status=Payment.COMPLETED)
        response = self.client.get(self.url, secure=True)
        self.assertContains(response, "$9.00 of $100.00")
        edit = reverse("donations:campaign_edit", args=[campaign.pk])
        self.assertRedirects(self.client.post(edit, {"year": 2027, "target_usd": "200.00"}, secure=True),
                             self.url, fetch_redirect_response=False)
        campaign.refresh_from_db()
        self.assertEqual(campaign.target_usd, Decimal("200.00"))
        self.assertEqual(campaign.year, 2026)

    def test_invalid_and_duplicate_targets_are_rejected(self):
        self.verify_session()
        Campaign.objects.create(year=2026, target_usd=Decimal("100.00"))
        for data in ({"year": 2027, "target_usd": "0"}, {"year": 2026, "target_usd": "50"}):
            response = self.client.post(self.url, data, secure=True)
            self.assertFormError(response.context["form"], "target_usd" if data["target_usd"] == "0" else "year",
                                 "Ensure this value is greater than or equal to 0.01." if data["target_usd"] == "0"
                                 else "Campaign with this Year already exists.")
        self.assertEqual(Campaign.objects.count(), 1)

    def test_new_target_assigns_payments_by_verified_payment_year(self):
        self.verify_session()
        payment = Payment.objects.create(
            campaign=None, paypal_id="unassigned", gross_usd=Decimal("10.00"),
            net_usd=Decimal("9.00"), status=Payment.COMPLETED, paid_at=timezone.now(),
        )
        response = self.client.post(self.url, {
            "year": timezone.localdate().year, "target_usd": "100.00",
        }, secure=True)
        self.assertRedirects(response, self.url, fetch_redirect_response=False)
        payment.refresh_from_db()
        self.assertEqual(payment.campaign.year, timezone.localdate().year)
        self.assertEqual(payment.campaign.net_usd, Decimal("9.00"))


class SandboxProgressPreviewTests(TestCase):
    def setUp(self):
        self.settings = DonationSettings.objects.create(pk=1, checkout_enabled=True)
        self.year = timezone.localdate().year
        self.current = Campaign.objects.create(year=self.year, target_usd=Decimal("100.00"))
        Campaign.objects.create(year=self.year - 1, target_usd=Decimal("75.00"))
        Campaign.objects.create(year=self.year + 1, target_usd=Decimal("125.00"))
        payment = Payment.objects.create(
            campaign=self.current, paypal_id="sandbox-payment", gross_usd=Decimal("15.00"),
            net_usd=Decimal("14.00"), status=Payment.COMPLETED,
        )
        PaymentAdjustment.objects.create(
            payment=payment, paypal_id="refund", amount_usd=Decimal("-2.00"), occurred_at=timezone.now(),
        )
        Payment.objects.create(
            campaign=self.current, paypal_id="live-payment", environment=DonationSettings.LIVE,
            gross_usd=Decimal("50.00"), net_usd=Decimal("49.00"), status=Payment.COMPLETED,
        )
        self.staff = get_user_model().objects.create_user("staff", is_staff=True)
        self.member = get_user_model().objects.create_user("member")

    def test_staff_sees_all_years_and_current_sidebar_with_sandbox_net(self):
        self.client.force_login(self.staff)
        page = self.client.get(reverse("donations:index"))
        self.assertContains(page, "sandbox staff preview")
        for year in (self.year - 1, self.year, self.year + 1):
            self.assertContains(page, f"{year} target")
        self.assertContains(page, "$12.00 of $100.00 USD")
        self.assertContains(page, 'value="12.00" max="100.00"')
        self.assertNotContains(page, "$61.00")
        sidebar = self.client.get(reverse("forums:index"))
        self.assertContains(sidebar, "Staff preview: test money only")
        self.assertContains(sidebar, f"{self.year} target")
        self.assertNotContains(sidebar, f"{self.year + 1} target")
        self.assertContains(sidebar, "$12.00 of $100.00 USD")
        self.assertContains(sidebar, 'href="%s">Donate in sandbox' % reverse("donations:index"))

    def test_preview_hidden_from_guests_and_members(self):
        for user in (None, self.member):
            if user:
                self.client.force_login(user)
            for url in (reverse("donations:index"), reverse("forums:index")):
                response = self.client.get(url)
                self.assertNotContains(response, f"{self.year} target")
                self.assertNotContains(response, "$12.00 of $100.00 USD")
                self.assertNotContains(response, "Donate in sandbox")

    def test_review_withholds_progress_but_preserves_target(self):
        self.settings.financial_review_required = True
        self.settings.save(update_fields=["financial_review_required"])
        self.client.force_login(self.staff)
        for url in (reverse("donations:index"), reverse("forums:index")):
            response = self.client.get(url)
            self.assertContains(response, "Progress unavailable pending financial review.")
            self.assertContains(response, "Target: $100.00 USD")
            self.assertNotContains(response, "$12.00")
            self.assertNotContains(response, "<progress")

    def test_no_current_target_and_disabled_checkout(self):
        self.current.year = self.year - 2
        self.current.save(update_fields=["year"])
        self.client.force_login(self.staff)
        self.assertContains(self.client.get(reverse("forums:index")), "No target configured for this year.")
        self.settings.checkout_enabled = False
        self.settings.save(update_fields=["checkout_enabled"])
        self.assertNotContains(self.client.get(reverse("forums:index")), "Donate in sandbox")
        self.assertNotContains(self.client.get(reverse("donations:index")), "sandbox staff preview")
        self.settings.checkout_enabled = True
        self.settings.mode = DonationSettings.LIVE
        self.settings.save(update_fields=["checkout_enabled", "mode"])
        self.assertNotContains(self.client.get(reverse("forums:index")), "Donate in sandbox")
        self.assertNotContains(self.client.get(reverse("donations:index")), "sandbox staff preview")
