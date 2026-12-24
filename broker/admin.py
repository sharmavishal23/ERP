from django.contrib import admin

from .models import ApprovalLimit, CommissionRule, Insurer

admin.site.site_header = "Broker settings"
# Only set-up data is editable here. Policies, claims, money and history go through
# the app so its checks and audit trail cannot be bypassed.
admin.site.register(Insurer)


@admin.register(CommissionRule)
class CommissionRuleAdmin(admin.ModelAdmin):
    list_display = ["insurer", "line", "rate", "effective_from"]
    list_filter = ["insurer", "line"]


@admin.register(ApprovalLimit)
class ApprovalLimitAdmin(admin.ModelAdmin):
    list_display = ["role", "max_payout"]
