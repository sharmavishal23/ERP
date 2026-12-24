from datetime import timedelta

from django import forms
from django.utils import timezone

from . import documents
from .models import (
    CashEntry,
    Claim,
    Client,
    Document,
    Endorsement,
    Lead,
    Line,
    Policy,
    Quote,
    Seller,
    Statement,
)

GST_EXEMPT_LINES = {Line.HEALTH, Line.LIFE}


class DateInput(forms.DateInput):
    input_type = "date"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%d", **kwargs)


class DateTimeInput(forms.DateTimeInput):
    input_type = "datetime-local"

    def __init__(self, **kwargs):
        super().__init__(format="%Y-%m-%dT%H:%M", **kwargs)


class ClientForm(forms.ModelForm):
    class Meta:
        model = Client
        fields = ["kind", "name", "phone", "email", "city", "contact_consent"]


class LeadForm(forms.ModelForm):
    class Meta:
        model = Lead
        fields = ["client", "line", "details", "seller", "follow_up_on"]
        widgets = {"follow_up_on": DateInput(), "details": forms.Textarea(attrs={"rows": 3})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["seller"].queryset = Seller.objects.filter(
            active=True, certified_on__isnull=False
        )
        self.fields["seller"].empty_label = "None – our own sale"


class QuoteForm(forms.ModelForm):
    class Meta:
        model = Quote
        fields = ["insurer", "product", "sum_insured", "net_premium", "gst_rate",
                  "valid_until", "notes"]
        widgets = {"valid_until": DateInput()}

    def __init__(self, *args, line=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["gst_rate"].initial = 0 if line in GST_EXEMPT_LINES else 18
        self.fields["valid_until"].initial = timezone.localdate() + timedelta(days=15)


class IssueForm(forms.Form):
    number = forms.CharField(label="Policy number", max_length=60)
    premium_paid_on = forms.DateField(label="Premium paid to insurer on", widget=DateInput())
    start = forms.DateField(label="Cover starts", widget=DateInput())
    end = forms.DateField(label="Cover ends", widget=DateInput())


class EndorsementForm(forms.ModelForm):
    class Meta:
        model = Endorsement
        fields = ["kind", "effective_on", "description", "premium_change"]
        widgets = {"effective_on": DateInput()}


class ClaimForm(forms.ModelForm):
    class Meta:
        model = Claim
        fields = ["loss_date", "reported_at", "mode", "insurer_ref", "description", "estimate",
                  "documents_pending"]
        widgets = {"loss_date": DateInput(), "reported_at": DateTimeInput(),
                   "description": forms.Textarea(attrs={"rows": 3})}


class ClaimUpdateForm(forms.ModelForm):
    class Meta:
        model = Claim
        fields = ["stage", "insurer_ref", "estimate", "documents_pending",
                  "surveyor_appointed_at", "survey_report_on", "documents_submitted_on",
                  "settled_amount", "outcome_reason"]
        widgets = {"surveyor_appointed_at": DateTimeInput(), "survey_report_on": DateInput(),
                   "documents_submitted_on": DateInput()}


class CsvField(forms.FileField):
    def __init__(self, **kwargs):
        super().__init__(**{"label": "CSV file", **kwargs})

    def clean(self, data, initial=None):
        file = super().clean(data, initial)
        if file.size > 2 * 1024 * 1024:
            raise forms.ValidationError("The file is larger than 2 MB.")
        return file


class ManyFilesInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class DocumentFilesField(forms.FileField):
    """Several files -> [(upload, content type)], or an error naming every bad one."""

    widget = ManyFilesInput(attrs={"accept": ",".join(documents.TYPES)})

    def clean(self, data, initial=None):
        if not data:
            raise forms.ValidationError(self.error_messages["required"], code="required")
        if len(data) > documents.MAX_FILES:
            raise forms.ValidationError(f"Choose up to {documents.MAX_FILES} files at a time.")
        good, errors = [], []
        for item in data:
            try:
                upload = super().clean(item, initial)
                good.append((upload, documents.check(upload)))
            except forms.ValidationError as error:
                errors.extend(error.messages)
        if errors:
            raise forms.ValidationError(errors)
        return good


class DocumentsForm(forms.Form):
    kind = forms.ChoiceField(
        label="Type of document", choices=[("", "Choose…"), *Document.Kind.choices]
    )
    files = DocumentFilesField(
        help_text=f"PDF, JPG, PNG, Word or Excel. Up to {documents.MAX_FILES} files, "
                  f"{documents.MAX_MB} MB each.",
    )


class CsvForm(forms.Form):
    file = CsvField()


class ConfirmListForm(forms.Form):
    insurer_ref = forms.CharField(label="Insurer endorsement number", max_length=60)
    premium_change = forms.DecimalField(
        label="Premium charged, without GST", max_digits=14, decimal_places=2,
        help_text="Use a minus sign for a refund. Enter 0 for the opening list, "
                  "because the policy premium already covers it.",
    )
    gst_rate = forms.DecimalField(label="GST (%)", initial=18, min_value=0, max_value=100,
                                  max_digits=5, decimal_places=2)


class CashForm(forms.ModelForm):
    class Meta:
        model = CashEntry
        fields = ["kind", "on", "amount", "reference"]
        widgets = {"on": DateInput()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["kind"].choices = [
            c for c in CashEntry.Kind.choices if c[0] != CashEntry.Kind.PREMIUM
        ]


class AlertForm(forms.ModelForm):
    class Meta:
        model = Policy
        fields = ["cd_alert_below"]


class StatementForm(forms.ModelForm):
    file = CsvField(help_text="Columns: policy_number, amount")

    class Meta:
        model = Statement
        fields = ["insurer", "reference", "received_on"]
        widgets = {"received_on": DateInput()}


class SellerForm(forms.ModelForm):
    class Meta:
        model = Seller
        fields = ["code", "name", "phone", "certified_on", "share", "active"]
        widgets = {"certified_on": DateInput()}
