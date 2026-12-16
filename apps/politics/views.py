from django.db.models import Q
from django.views.generic import DetailView, ListView

from .models import PoliticalParty, Politician

PUBLIC = {"verification_status": "verified"}


class PartyListView(ListView):
    template_name = "politics/party_list.html"
    context_object_name = "parties"
    paginate_by = 50

    def get_queryset(self):
        qs = PoliticalParty.objects.filter(**PUBLIC)
        q = self.request.GET.get("q", "").strip()
        return qs.filter(Q(name__icontains=q) | Q(abbreviation__icontains=q)) if q else qs


class PoliticianListView(ListView):
    template_name = "politics/politician_list.html"
    context_object_name = "politicians"
    paginate_by = 50

    def get_queryset(self):
        qs = Politician.objects.filter(**PUBLIC)
        q = self.request.GET.get("q", "").strip()
        return qs.filter(full_name__icontains=q) if q else qs


class PoliticianDetailView(DetailView):
    template_name = "politics/politician_detail.html"
    context_object_name = "politician"

    def get_queryset(self):
        return Politician.objects.filter(**PUBLIC).prefetch_related(
            "party_memberships__party", "parliamentary_memberships__electorate", "parliamentary_memberships__term")
