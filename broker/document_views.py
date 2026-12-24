from django.contrib import messages
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, redirect
from django.views.decorators.http import require_POST

from . import documents, forms, services
from .models import Claim, Client, Document, Lead, Policy
from .views import form_page

OWNER_MODELS = {"client": Client, "lead": Lead, "policy": Policy, "claim": Claim}


def add(request, owner_type, pk):
    if owner_type not in OWNER_MODELS:
        raise Http404
    owner = get_object_or_404(OWNER_MODELS[owner_type], pk=pk)
    form = forms.DocumentsForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        files = form.cleaned_data["files"]
        documents.save(owner_type, owner, form.cleaned_data["kind"], files, request.user)
        messages.success(request, f"{len(files)} document{'s' if len(files) != 1 else ''} added.")
        return redirect(owner_type, pk)
    return form_page(request, form, "Add documents", f"/{'policies' if owner_type == 'policy' else owner_type + 's'}/{pk}/",
                     intro=f"For {owner_type} {owner}.")


def open_document(request, pk):
    document = get_object_or_404(Document, pk=pk)
    try:
        file = document.file.open("rb")
    except FileNotFoundError:
        raise Http404("The file is missing from storage.")
    services.audit(request.user, "Document opened", document)
    response = FileResponse(file, filename=document.name, content_type=document.content_type,
                            as_attachment=document.content_type not in documents.VIEWABLE)
    response["Cache-Control"] = "private, no-store"
    response["X-Content-Type-Options"] = "nosniff"
    return response


@require_POST
def delete(request, pk):
    if not services.is_manager(request.user):
        raise PermissionDenied
    document = get_object_or_404(Document, pk=pk)
    owner_type, owner_id = document.owner_type, document.owner.pk
    documents.delete(document, request.user)
    messages.success(request, "Document deleted.")
    return redirect(owner_type, owner_id)
