from django.contrib import messages
from django.contrib.auth import get_user_model
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, Prefetch
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from .forms import PollForm
from .models import Choice, Poll, Vote

User = get_user_model()

PAGE_SIZE = 10
MAX_SEARCH_LENGTH = 100


def _with_choices(queryset):
    return queryset.select_related("author").prefetch_related(
        Prefetch(
            "choices",
            queryset=Choice.objects.annotate(vote_count=Count("votes")).order_by("order", "id"),
        )
    )


def _percent(votes, total):
    return round(votes * 100 / total, 1) if total else 0


def _prepare(polls, user):
    """Attach display data (choices, totals, vote state) to polls.

    Per-choice numbers are only exposed to people who may see results:
    guests and users who already voted. Logged-in users who have not voted
    yet only get the option texts.
    """
    polls = list(polls)
    user_votes = {}
    if user.is_authenticated and polls:
        user_votes = dict(
            Vote.objects.filter(user=user, poll__in=polls).values_list("poll_id", "choice_id")
        )
    for poll in polls:
        choices = list(poll.choices.all())
        total = sum(c.vote_count for c in choices)
        poll.total_votes = total
        poll.avatar_slot = (poll.author_id % 5) + 1
        poll.user_choice_id = user_votes.get(poll.id)
        poll.has_voted = poll.id in user_votes
        poll.can_vote = user.is_authenticated and not poll.has_voted
        poll.show_results = not poll.can_vote
        poll.is_owner = user.is_authenticated and poll.author_id == user.id
        poll.choice_rows = [
            {
                "id": c.id,
                "text": c.text,
                "slot": (i % 5) + 1,
                "votes": c.vote_count if poll.show_results else None,
                "percent": _percent(c.vote_count, total) if poll.show_results else None,
                "chosen": c.id == poll.user_choice_id,
            }
            for i, c in enumerate(choices)
        ]
    return polls


def _paginate(request, queryset):
    page = Paginator(_with_choices(queryset), PAGE_SIZE).get_page(request.GET.get("page"))
    page.object_list = _prepare(page.object_list, request.user)
    return page


def feed(request):
    q = request.GET.get("q", "").strip()[:MAX_SEARCH_LENGTH]
    polls = Poll.objects.filter(question__icontains=q) if q else Poll.objects.all()
    return render(request, "polls/feed.html", {"page": _paginate(request, polls), "q": q})


def user_polls(request, username):
    author = get_object_or_404(User, username__iexact=username, is_active=True)
    if author.username != username:
        return redirect("user_polls", username=author.username)
    page = _paginate(request, Poll.objects.filter(author=author))
    context = {"page": page, "profile_user": author, "avatar_slot": (author.pk % 5) + 1}
    return render(request, "polls/user.html", context)


def poll_detail(request, pk):
    poll = get_object_or_404(_with_choices(Poll.objects.all()), pk=pk)
    poll = _prepare([poll], request.user)[0]
    share_url = request.build_absolute_uri(reverse("poll_detail", args=[poll.pk]))
    return render(request, "polls/detail.html", {"poll": poll, "share_url": share_url})


@login_required
def poll_create(request):
    form = PollForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        poll = form.save(request.user)
        messages.success(request, "Anketin yayında! Şimdi oylar gelsin. 🗳️")
        return redirect("poll_detail", pk=poll.pk)
    return render(request, "polls/create.html", {"form": form})


def _wants_json(request):
    return (
        request.headers.get("x-requested-with") == "XMLHttpRequest"
        or "application/json" in request.headers.get("accept", "")
    )


def _results_payload(poll_id, user_choice_id):
    poll = _with_choices(Poll.objects.filter(pk=poll_id)).get()
    choices = list(poll.choices.all())
    total = sum(c.vote_count for c in choices)
    return {
        "ok": True,
        "total_votes": total,
        "user_choice_id": user_choice_id,
        "choices": [
            {"id": c.id, "text": c.text, "votes": c.vote_count,
             "percent": _percent(c.vote_count, total)}
            for c in choices
        ],
    }


@require_POST
def vote(request, pk):
    wants_json = _wants_json(request)
    detail_url = reverse("poll_detail", args=[pk])

    if not request.user.is_authenticated:
        if wants_json:
            return JsonResponse(
                {"ok": False, "error": "Oy vermek için giriş yapmalısın.",
                 "login_url": f"{reverse('login')}?next={detail_url}"},
                status=401,
            )
        return redirect(f"{reverse('login')}?next={detail_url}")

    poll = get_object_or_404(Poll, pk=pk)

    def fail(message, status):
        if wants_json:
            return JsonResponse({"ok": False, "error": message}, status=status)
        messages.error(request, message)
        return redirect(detail_url)

    try:
        choice_id = int(request.POST.get("choice", ""))
    except ValueError:
        return fail("Geçersiz seçenek.", 400)
    choice = Choice.objects.filter(pk=choice_id, poll=poll).first()
    if choice is None:
        return fail("Geçersiz seçenek.", 400)

    try:
        with transaction.atomic():
            Vote.objects.create(user=request.user, poll=poll, choice=choice)
    except IntegrityError:
        return fail("Bu ankete zaten oy verdin.", 409)

    if wants_json:
        return JsonResponse(_results_payload(poll.pk, choice.pk))
    messages.success(request, "Oyun alındı! ✅")
    return redirect(detail_url)


@require_POST
@login_required
def poll_delete(request, pk):
    poll = get_object_or_404(Poll, pk=pk)
    if poll.author_id != request.user.id:
        return HttpResponseForbidden("Bu anketi silme yetkin yok.")
    poll.delete()
    messages.success(request, "Anket silindi.")
    return redirect("feed")
