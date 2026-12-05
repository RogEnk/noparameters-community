from decimal import Decimal
import uuid

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Exists, F, OuterRef, Q, Subquery, Sum, Value
from django.db.models.functions import Coalesce

from .constraints import SingletonPkConstraint


class DonationAdministrator(models.Model):
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="donation_admin")
    enabled = models.BooleanField(default=True)
    version = models.PositiveIntegerField(default=1)
    enrollment_hash = models.CharField(max_length=255, blank=True)
    enrollment_expires_at = models.DateTimeField(null=True, blank=True)


class DonationPasskey(models.Model):
    administrator = models.ForeignKey(DonationAdministrator, on_delete=models.CASCADE, related_name="passkeys")
    credential_id = models.BinaryField(unique=True)
    public_key = models.BinaryField()
    sign_count = models.PositiveBigIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)


class PasskeyChallenge(models.Model):
    administrator = models.ForeignKey(DonationAdministrator, on_delete=models.CASCADE)
    session_key = models.CharField(max_length=40)
    kind = models.CharField(max_length=20)
    challenge = models.BinaryField()
    expires_at = models.DateTimeField()
    consumed_at = models.DateTimeField(null=True, blank=True)


class DonationSettings(models.Model):
    SANDBOX = "sandbox"
    LIVE = "live"
    MODES = [(SANDBOX, "Sandbox"), (LIVE, "Live")]

    mode = models.CharField(max_length=10, choices=MODES, default=SANDBOX)
    client_id = models.CharField(max_length=255, blank=True)
    encrypted_secret = models.BinaryField(null=True, blank=True, editable=False)
    webhook_id = models.CharField(max_length=255, blank=True)
    fee_coverage_enabled = models.BooleanField(default=False)
    fee_rate = models.DecimalField(max_digits=7, decimal_places=6, null=True, blank=True)
    fee_fixed_usd = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    checkout_enabled = models.BooleanField(default=False, verbose_name="Donations checkout enabled")
    monthly_plan_id = models.CharField(max_length=100, blank=True)
    monthly_presets = models.CharField(max_length=100, default="5.00, 10.00, 25.00", blank=True)
    financial_review_required = models.BooleanField(default=False, editable=False)

    class Meta:
        constraints = [
            SingletonPkConstraint(condition=Q(pk=1), name="donation_settings_singleton"),
        ]


class Campaign(models.Model):
    year = models.PositiveSmallIntegerField(unique=True)
    target_usd = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])

    class Meta:
        ordering = ["-year"]
        constraints = [
            models.CheckConstraint(condition=Q(target_usd__gt=0), name="donation_target_positive"),
        ]

    def __str__(self):
        return str(self.year)

    @property
    def net_usd(self):
        return self._net_usd()

    @property
    def sandbox_net_usd(self):
        return self._net_usd(environment=DonationSettings.SANDBOX)

    @property
    def live_net_usd(self):
        return self._net_usd(environment=DonationSettings.LIVE)

    @property
    def mode_net_usd(self):
        """Progress in the environment the donations page is using now.

        Sandbox test money never counts towards live progress.
        """
        config = DonationSettings.objects.filter(pk=1).first()
        return self._net_usd(environment=config.mode if config else DonationSettings.SANDBOX)

    def _net_usd(self, environment=None):
        if DonationSettings.objects.filter(financial_review_required=True).exists():
            return None
        adjustments = PaymentAdjustment.objects.filter(payment_id=OuterRef("pk"))
        totals = adjustments.values("payment_id").annotate(total=Sum("amount_usd")).values("total")
        payments = self.payments.filter(status=Payment.COMPLETED, net_usd__isnull=False)
        if environment is not None:
            payments = payments.filter(environment=environment)
        payments = payments.filter(
            ~Exists(adjustments.filter(amount_usd__isnull=True))
        ).annotate(
            adjusted_net=F("net_usd") + Coalesce(
                Subquery(totals), Value(Decimal("0.00"), output_field=models.DecimalField(max_digits=12, decimal_places=2)),
            )
        )
        total = payments.aggregate(amount=Sum("adjusted_net"))["amount"] or Decimal("0.00")
        return total.quantize(Decimal("0.01"))


class Subscription(models.Model):
    PENDING = "pending"
    ACTIVE = "active"
    SUSPENDED = "suspended"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    STATUSES = [
        (PENDING, "Pending"), (ACTIVE, "Active"), (SUSPENDED, "Suspended"),
        (CANCELLED, "Cancelled"), (EXPIRED, "Expired"),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="donation_subscriptions",
    )
    paypal_id = models.CharField(max_length=100, unique=True)
    plan_id = models.CharField(max_length=100)
    amount_usd = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    status = models.CharField(max_length=12, choices=STATUSES, default=PENDING)
    created_at = models.DateTimeField(auto_now_add=True)


class Payment(models.Model):
    PENDING = "pending"
    COMPLETED = "completed"
    FAILED = "failed"
    REVERSED = "reversed"
    STATUSES = [
        (PENDING, "Pending"), (COMPLETED, "Completed"),
        (FAILED, "Failed"), (REVERSED, "Reversed"),
    ]

    campaign = models.ForeignKey(Campaign, on_delete=models.PROTECT, related_name="payments", null=True, blank=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name="donation_payments",
    )
    subscription = models.ForeignKey(
        Subscription, on_delete=models.PROTECT, null=True, blank=True, related_name="payments",
    )
    CHECKOUT = "checkout"
    IPB = "ipb"
    PAYPAL_HISTORY = "paypal_history"
    SOURCES = [
        (CHECKOUT, "Donations page"), (IPB, "Imported from IPB"),
        (PAYPAL_HISTORY, "Imported from PayPal history"),
    ]

    paypal_id = models.CharField(max_length=100, unique=True)
    environment = models.CharField(max_length=10, choices=DonationSettings.MODES, default=DonationSettings.SANDBOX)
    source = models.CharField(max_length=20, choices=SOURCES, default=CHECKOUT)
    # For imported payments: the PayPal subscription (profile) ID they belong
    # to, when they came from a subscription this forum didn't create.
    paypal_subscription_id = models.CharField(max_length=100, blank=True)
    gross_usd = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))])
    fee_usd = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    net_usd = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    status = models.CharField(max_length=12, choices=STATUSES, default=PENDING)
    paid_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(gross_usd__gt=0), name="donation_gross_positive"),
            models.CheckConstraint(condition=Q(fee_usd__gte=0) | Q(fee_usd__isnull=True), name="donation_fee_nonnegative"),
            models.CheckConstraint(condition=Q(net_usd__gte=0) | Q(net_usd__isnull=True), name="donation_net_nonnegative"),
        ]


class PaymentAdjustment(models.Model):
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="adjustments")
    paypal_id = models.CharField(max_length=100, unique=True)
    amount_usd = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    occurred_at = models.DateTimeField()

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=Q(amount_usd__lte=0) | Q(amount_usd__isnull=True),
                name="donation_adjustment_nonpositive",
            ),
        ]


class DonationOrder(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    session_hash = models.CharField(max_length=64)
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True)
    amount_usd = models.DecimalField(max_digits=12, decimal_places=2)
    paypal_order_id = models.CharField(max_length=100, unique=True, null=True, blank=True)
    approval_url = models.URLField(max_length=2048, blank=True)
    payment = models.OneToOneField(Payment, on_delete=models.PROTECT, null=True, blank=True)
    client_id = models.CharField(max_length=255)
    environment = models.CharField(max_length=10, choices=DonationSettings.MODES, default=DonationSettings.SANDBOX)
    monthly = models.BooleanField(default=False)
    plan_id = models.CharField(max_length=100, blank=True)
    subscription = models.OneToOneField(Subscription, on_delete=models.PROTECT, null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=Q(amount_usd__gt=0), name="donation_order_positive"),
        ]


class WebhookIssue(models.Model):
    event_id = models.CharField(max_length=100, unique=True)
    event_type = models.CharField(max_length=100)
    first_seen_at = models.DateTimeField(auto_now_add=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
