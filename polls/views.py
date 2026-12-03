import math
import uuid
from datetime import timedelta
from urllib.parse import quote, urlencode

from django.contrib import messages
from django.contrib.auth import get_user_model
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.db.models import Count, OuterRef, Prefetch, Q, Subquery
from django.db.models.functions import Coalesce
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from accounts import throttle
from accounts.forms import BioForm
from accounts.models import AVATAR_GROUPS

from .forms import CommentForm, PollForm
from .models import Choice, Comment, Notification, Poll, Report, Vote

User = get_user_model()

PAGE_SIZE = 10
MAX_SEARCH_LENGTH = 100

TAB_LABELS = {
    "yeni": "Yeni",
    "populer": "Popüler",
    "kapananlar": "Kapananlar",
    "oy-vermediklerim": "Oy vermediklerim",
}
DEFAULT_TAB = "yeni"

# Guests vote too. They are recognised by a random token in a signed cookie.
VOTER_COOKIE = "voter"
VOTER_SALT = "polls.voter"
VOTER_COOKIE_MAX_AGE = 60 * 60 * 24 * 365


def _voter_token(request):
    """The guest token from the signed cookie, or None if absent or tampered with."""
    return request.get_signed_cookie(
        VOTER_COOKIE, default=None, salt=VOTER_SALT, max_age=VOTER_COOKIE_MAX_AGE
    )


# The account last used in this browser (signed cookie, set at login and on
# each logged-in vote). After logging out, its votes still count as this
# browser's, so logging out does not open a second, guest vote on a poll.
ACCOUNT_COOKIE = "voted_as"
ACCOUNT_SALT = "polls.voted-as"


def remember_account(response, user):
    response.set_signed_cookie(
        ACCOUNT_COOKIE, str(user.pk), salt=ACCOUNT_SALT, max_age=VOTER_COOKIE_MAX_AGE,
        httponly=True, samesite="Lax", secure=not settings.DEBUG,
    )
    return response


def _logged_out_account_id(request):
    """For a logged-out visitor: the account last used in this browser, or None.

    A logged-in visitor votes with their own account, so it is ignored then.
    """
    if request.user.is_authenticated:
        return None
    value = request.get_signed_cookie(
        ACCOUNT_COOKIE, default=None, salt=ACCOUNT_SALT, max_age=VOTER_COOKIE_MAX_AGE
    )
    return int(value) if value and value.isdigit() else None


def _own_votes_q(request):
    """Q matching every vote this visitor cast (as user and/or as guest), or None."""
    q = Q()
    if request.user.is_authenticated:
        q |= Q(user=request.user)
    token = _voter_token(request)
    if token:
        q |= Q(voter_token=token)
    account_id = _logged_out_account_id(request)
    if account_id:
        q |= Q(user_id=account_id)
    return q or None


def _remember_guest(response, token):
    response.set_signed_cookie(
        VOTER_COOKIE, token, salt=VOTER_SALT, max_age=VOTER_COOKIE_MAX_AGE,
        httponly=True, samesite="Lax", secure=not settings.DEBUG,
    )
    return response


def _with_choices(queryset):
    """Polls with author, per-choice vote counts and the comment count.

    Three queries per page whatever its size (polls, choices, plus the
    visitor's own votes in _prepare). The comment count is a subquery rather
    than a Count() join, which would multiply the "populer" vote totals.
    """
    comment_count = (
        Comment.objects.filter(poll=OuterRef("pk")).order_by()
        .values("poll").annotate(n=Count("id")).values("n")
    )
    return queryset.select_related("author").annotate(
        comment_count=Coalesce(Subquery(comment_count), 0)
    ).prefetch_related(
        Prefetch(
            "choices",
            queryset=Choice.objects.annotate(vote_count=Count("votes")).order_by("order", "id"),
        )
    )


def _percent(votes, total):
    return round(votes * 100 / total, 1) if total else 0


def _verdict(percents, total):
    """Short Turkish label describing how close the race is.

    Derived from the vote distribution, so it must only be shown to people
    who are allowed to see results.
    """
    if not total:
        return "Henüz oy yok"
    ranked = sorted(percents, reverse=True)
    margin = ranked[0] - (ranked[1] if len(ranked) > 1 else 0)
    if margin >= 30:
        return "Karar net"
    if margin >= 10:
        return "Az farkla önde"
    return "Kalabalık da kararsız"


def _prepare(polls, request):
    """Attach display data (choices, totals, vote state) to polls.

    Per-choice numbers are only exposed to people who may see results: those
    who already voted (as user or guest), and everyone once a poll is closed.
    Anyone who can still vote only gets the option texts.
    """
    user = request.user
    polls = list(polls)
    user_votes = {}
    own_votes = _own_votes_q(request)
    if own_votes is not None and polls:
        # A vote made by the account last used in this browser (now logged
        # out) counts as voted, but which option it chose stays private: the
        # next person at a shared computer must not see it.
        hidden_account = _logged_out_account_id(request)
        rows = Vote.objects.filter(own_votes, poll__in=polls).values_list(
            "poll_id", "choice_id", "user_id")
        for poll_id, choice_id, voter_id in rows:
            if hidden_account and voter_id == hidden_account:
                user_votes.setdefault(poll_id, None)
            else:
                user_votes[poll_id] = choice_id
    for poll in polls:
        choices = list(poll.choices.all())
        total = sum(c.vote_count for c in choices)
        poll.total_votes = total
        poll.avatar_slot = (poll.author_id % 5) + 1
        poll.user_choice_id = user_votes.get(poll.id)
        poll.has_voted = poll.id in user_votes
        poll.closed = poll.is_closed
        # Once a poll is closed nobody can vote, so results are no longer
        # withheld from people who skipped it.
        poll.can_vote = not poll.has_voted and not poll.closed
        poll.is_owner = user.is_authenticated and poll.author_id == user.id
        # The author sees the percentages of their own poll even before voting
        # (user's decision); everyone else who may still vote sees none.
        poll.show_results = not poll.can_vote or poll.is_owner
        # Comments could give the result away ("Sinema çok önde"), so they
        # follow the same rule as the numbers. Writing also needs an account
        # and a vote (or being the author); verification is checked separately.
        poll.show_comments = poll.show_results
        poll.can_comment = user.is_authenticated and (poll.has_voted or poll.is_owner)
        poll.can_report = user.is_authenticated and not poll.is_owner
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
        if poll.show_results:
            percents = [row["percent"] for row in poll.choice_rows]
            poll.verdict = _verdict(percents, total)
            poll.stack_label = ", ".join(
                f"{row['text']} %{round(row['percent'])}" for row in poll.choice_rows
            )
        else:
            poll.verdict = None
            poll.stack_label = None
    return polls


def _paginate(request, queryset):
    page = Paginator(_with_choices(queryset), PAGE_SIZE).get_page(request.GET.get("page"))
    page.object_list = _prepare(page.object_list, request)
    return page


def _feed_url(tab, q):
    """Query string for a feed tab; defaults are left out to keep URLs short."""
    params = {}
    if tab != DEFAULT_TAB:
        params["sekme"] = tab
    if q:
        params["q"] = q
    return urlencode(params, quote_via=quote)


def feed(request):
    # NUL can't be sent to PostgreSQL (DataError -> 500), and never matches anyway.
    q = request.GET.get("q", "").replace("\x00", "").strip()[:MAX_SEARCH_LENGTH]
    tab = request.GET.get("sekme", DEFAULT_TAB)
    if tab not in TAB_LABELS:
        tab = DEFAULT_TAB

    polls = Poll.objects.all()
    if q:
        polls = polls.filter(question__icontains=q)
    now = timezone.now()
    if tab == "kapananlar":
        polls = polls.filter(ends_at__lte=now).order_by("-ends_at")
    else:
        # Closed polls only appear under "Kapananlar" (user's decision).
        polls = polls.filter(Q(ends_at__isnull=True) | Q(ends_at__gt=now))
    if tab == "populer":
        polls = polls.annotate(total=Count("votes")).order_by("-total", "-created_at")
    elif tab == "oy-vermediklerim":
        own_votes = _own_votes_q(request)
        if own_votes is not None:
            polls = polls.exclude(pk__in=Vote.objects.filter(own_votes).values("poll_id"))

    tabs = [
        {"key": key, "label": label, "active": key == tab,
         "url": "?" + _feed_url(key, q) if _feed_url(key, q) else "?"}
        for key, label in TAB_LABELS.items()
    ]
    context = {
        "page": _paginate(request, polls),
        "q": q,
        "tab": tab,
        "tabs": tabs,
        "extra_query": _feed_url(tab, q),
        "clear_search_url": "?" + _feed_url(tab, ""),
        "default_tab": DEFAULT_TAB,
    }
    return render(request, "polls/feed.html", context)


def user_polls(request, username):
    if "\x00" in username:  # would be a DataError (500) on PostgreSQL
        raise Http404
    author = get_object_or_404(User, username__iexact=username, is_active=True)
    if author.username != username:
        return redirect("user_polls", username=author.username)
    page = _paginate(request, Poll.objects.filter(author=author))
    context = {"page": page, "profile_user": author}
    if request.user.is_authenticated and request.user.pk == author.pk:
        # The owner edits the profile text in place (posts to accounts.bio_update).
        context["bio_form"] = BioForm(initial={"bio": author.bio})
        context["avatar_groups"] = AVATAR_GROUPS  # the avatar picker (posts to accounts.avatar_update)
        # Open the category tab that holds the current avatar (first tab otherwise).
        context["avatar_tab"] = next(
            (i for i, (_, choices) in enumerate(AVATAR_GROUPS, start=1)
             if author.avatar in dict(choices)), 1)
    return render(request, "polls/user.html", context)


def _get_prepared_poll(request, pk):
    poll = get_object_or_404(_with_choices(Poll.objects.all()), pk=pk)
    return _prepare([poll], request)[0]


def _render_detail(request, poll, comment_form=None, status=200):
    comments = []
    if poll.show_comments:
        comments = list(poll.comments.select_related("author"))
    # What this visitor already reported here (one query), so the box reads
    # "Bildirildi" and offers to withdraw instead of reporting again.
    reported = set()
    if request.user.is_authenticated and (poll.can_report or comments):
        reported = set(
            Report.objects.filter(reporter=request.user)
            .filter(Q(poll=poll) | Q(comment__poll=poll))
            .values_list("poll_id", "comment_id")
        )
    poll.my_report = (poll.pk, None) in reported
    for c in comments:
        c.can_delete = request.user.is_authenticated and request.user.id in (
            c.author_id, poll.author_id)
        c.can_report = request.user.is_authenticated and request.user.id != c.author_id
        c.my_report = (None, c.pk) in reported
    # can_comment implies a logged-in user, so needs_email_verification exists.
    must_verify = poll.can_comment and request.user.needs_email_verification
    if comment_form is None and poll.can_comment and not must_verify:
        comment_form = CommentForm()
    context = {
        "must_verify_to_comment": must_verify,
        "poll": poll,
        "share_url": request.build_absolute_uri(reverse("poll_detail", args=[poll.pk])),
        "comments": comments,
        "comment_form": comment_form,
        "report_reasons": Report.REASONS,
    }
    return render(request, "polls/detail.html", context, status=status)


def poll_detail(request, pk):
    return _render_detail(request, _get_prepared_poll(request, pk))


@require_POST
@login_required
def comment_create(request, pk):
    poll = _get_prepared_poll(request, pk)
    # The page never offers the form in these cases, so a plain 403 is enough.
    if not poll.can_comment or request.user.needs_email_verification:
        raise PermissionDenied
    form = CommentForm(request.POST)
    if not form.is_valid():
        return _render_detail(request, poll, form, status=400)
    count, seconds = settings.COMMENT_RATE_LIMIT
    recent = Comment.objects.filter(
        author=request.user, created_at__gt=timezone.now() - timedelta(seconds=seconds)
    ).count()
    if recent >= count:
        # Keep what was typed so nothing is lost.
        form.add_error(None, "Çok hızlı yorum yazıyorsun. Biraz bekleyip tekrar dene.")
        return _render_detail(request, poll, form, status=429)
    with transaction.atomic():
        comment = Comment.objects.create(poll_id=poll.pk, author=request.user,
                                         text=form.cleaned_data["text"])
        # Tell the poll's author, unless they wrote it themselves.
        if poll.author_id != request.user.id:
            Notification.objects.create(recipient_id=poll.author_id, comment=comment)
    messages.success(request, "Yorumun eklendi. 💬")
    return redirect(reverse("poll_detail", args=[poll.pk]) + f"#yorum-{comment.pk}")


@require_POST
@login_required
def comment_delete(request, pk):
    """The comment's author or the poll's author may delete it."""
    comment = get_object_or_404(Comment.objects.select_related("poll"), pk=pk)
    if request.user.id not in (comment.author_id, comment.poll.author_id):
        raise PermissionDenied
    poll_id = comment.poll_id
    comment.delete()
    messages.success(request, "Yorum silindi.")
    return redirect(reverse("poll_detail", args=[poll_id]) + "#yorumlar")


def _file_report(request, poll, **target):
    reason = request.POST.get("reason", "")
    if reason not in dict(Report.REASONS):
        messages.error(request, "Bir bildirim sebebi seç.")
    else:
        try:
            with transaction.atomic():
                Report.objects.create(reporter=request.user, reason=reason, **target)
        except IntegrityError:
            messages.info(request, "Bunu zaten bildirdin. Teşekkürler!")
        else:
            messages.success(request, "Bildirimin alındı. Teşekkürler, inceleyeceğiz.")
    return redirect("poll_detail", pk=poll.pk)


@require_POST
@login_required
def report_poll(request, pk):
    poll = _get_prepared_poll(request, pk)
    if not poll.can_report:  # one's own poll
        raise PermissionDenied
    return _file_report(request, poll, poll_id=poll.pk)


@require_POST
@login_required
def report_comment(request, pk):
    comment = get_object_or_404(Comment, pk=pk)
    poll = _get_prepared_poll(request, comment.poll_id)
    # Only comments this visitor can actually see, and never their own.
    if not poll.show_comments or comment.author_id == request.user.id:
        raise PermissionDenied
    return _file_report(request, poll, comment=comment)


def _withdraw_report(request, poll_id, **target):
    """Delete the visitor's own report on `target`, if there is one.

    Only ever touches rows with reporter=request.user, so nobody can withdraw
    someone else's report; no visibility check is needed for that reason.
    """
    deleted, _ = Report.objects.filter(reporter=request.user, **target).delete()
    if deleted:
        messages.success(request, "Bildirimini geri çektin.")
    else:
        messages.info(request, "Bunun için bir bildirimin yok.")
    return redirect("poll_detail", pk=poll_id)


@require_POST
@login_required
def withdraw_poll_report(request, pk):
    poll = get_object_or_404(Poll, pk=pk)
    return _withdraw_report(request, poll.pk, poll=poll)


@require_POST
@login_required
def withdraw_comment_report(request, pk):
    comment = get_object_or_404(Comment, pk=pk)
    return _withdraw_report(request, comment.poll_id, comment=comment)


def _cooldown_minutes_left(user):
    """Whole minutes (rounded up) until `user` may open another poll, or None.

    Measured from the user's newest existing poll, so deleting that poll
    ends the wait early (kept simple on purpose, no extra column needed).
    """
    last = (Poll.objects.filter(author=user).order_by("-created_at")
            .values_list("created_at", flat=True).first())
    if last is None:
        return None
    left = (last + timedelta(seconds=settings.POLL_COOLDOWN_SECONDS) - timezone.now()).total_seconds()
    return math.ceil(left / 60) if left > 0 else None


VERIFY_FIRST = "Anket açmak için önce e-posta adresini doğrula. Sana gönderdiğimiz maildeki linke tıkla."


@login_required
def poll_create(request):
    if request.user.needs_email_verification:
        messages.error(request, VERIFY_FIRST)
        return redirect("feed")
    form = PollForm(request.POST if request.method == "POST" else None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            # Lock this user's row so two simultaneous submissions (double click,
            # two tabs) can't both pass the check below.
            User.objects.select_for_update().get(pk=request.user.pk)
            minutes = _cooldown_minutes_left(request.user)
            if minutes is None:
                poll = form.save(request.user)
        if minutes is None:
            messages.success(request, "Anketin yayında! Şimdi oylar gelsin. 🗳️")
            return redirect("poll_detail", pk=poll.pk)
        # Too soon: show the form again with what was typed, so nothing is lost.
        form.add_error(None, f"Çok sık anket açıyorsun. Yeni anketi {minutes} dakika sonra açabilirsin.")
        return render(request, "polls/create.html", {"form": form}, status=429)
    context = {"form": form}
    if request.method == "GET":
        context["cooldown_minutes"] = _cooldown_minutes_left(request.user)
    return render(request, "polls/create.html", context)


def _wants_json(request):
    return (
        request.headers.get("x-requested-with") == "XMLHttpRequest"
        or "application/json" in request.headers.get("accept", "")
    )


def _results_payload(poll_id, user_choice_id):
    poll = _with_choices(Poll.objects.filter(pk=poll_id)).get()
    choices = list(poll.choices.all())
    total = sum(c.vote_count for c in choices)
    rows = [
        {"id": c.id, "text": c.text, "votes": c.vote_count,
         "percent": _percent(c.vote_count, total)}
        for c in choices
    ]
    return {
        "ok": True,
        "total_votes": total,
        "user_choice_id": user_choice_id,
        "verdict": _verdict([r["percent"] for r in rows], total),
        "choices": rows,
    }


@require_POST
def vote(request, pk):
    wants_json = _wants_json(request)
    detail_url = reverse("poll_detail", args=[pk])

    poll = get_object_or_404(Poll, pk=pk)

    def fail(message, status, **extra):
        if wants_json:
            return JsonResponse({"ok": False, "error": message, **extra}, status=status)
        messages.error(request, message)
        return redirect(detail_url)

    if poll.is_closed:
        return fail("Bu anketin süresi doldu.", 403, closed=True)

    try:
        choice_id = int(request.POST.get("choice", ""))
    except ValueError:
        return fail("Geçersiz seçenek.", 400)
    choice = Choice.objects.filter(pk=choice_id, poll=poll).first()
    if choice is None:
        return fail("Geçersiz seçenek.", 400)

    # Per-IP limit, so clearing cookies to vote again only works a few times.
    ip_key = throttle.client_key(request)
    if throttle.over_limit("vote", ip_key, settings.VOTE_RATE_LIMIT):
        return fail("Çok hızlı oy veriyorsun. Biraz bekleyip tekrar dene.", 429)

    # Who is voting: a logged-in user, or a guest identified by a signed-cookie token.
    token = _voter_token(request)
    new_guest_token = None
    if request.user.is_authenticated:
        # Same browser already voted here as a guest: don't let login reset that.
        if token and Vote.objects.filter(poll=poll, voter_token=token).exists():
            return fail("Bu ankete zaten oy verdin.", 409)
        voter = {"user": request.user}
    else:
        # Logged out after voting with an account in this browser: no second vote.
        account_id = _logged_out_account_id(request)
        if account_id and Vote.objects.filter(poll=poll, user_id=account_id).exists():
            return fail("Bu ankete bu tarayıcıdan zaten oy verildi.", 409)
        if not token:
            token = new_guest_token = uuid.uuid4().hex
        voter = {"voter_token": token}

    try:
        with transaction.atomic():
            Vote.objects.create(poll=poll, choice=choice, **voter)
    except IntegrityError:
        return fail("Bu ankete zaten oy verdin.", 409)
    throttle.record("vote", ip_key)

    if wants_json:
        response = JsonResponse(_results_payload(poll.pk, choice.pk))
    else:
        messages.success(request, "Oyun alındı! ✅")
        response = redirect(detail_url)
    if new_guest_token:
        _remember_guest(response, new_guest_token)
    if request.user.is_authenticated:
        remember_account(response, request.user)
    return response


@require_POST
@login_required
def poll_close(request, pk):
    """Let the author end voting now (sets the end time to the present)."""
    poll = get_object_or_404(Poll, pk=pk)
    if poll.author_id != request.user.id:
        raise PermissionDenied
    if poll.is_closed:
        messages.info(request, "Bu anket zaten kapalı.")
    else:
        poll.ends_at = timezone.now()
        poll.save(update_fields=["ends_at"])
        messages.success(request, "Anket kapatıldı. Sonuçlar artık herkese açık.")
    return redirect("poll_detail", pk=poll.pk)


@require_POST
@login_required
def poll_delete(request, pk):
    poll = get_object_or_404(Poll, pk=pk)
    if poll.author_id != request.user.id:
        raise PermissionDenied
    poll.delete()
    messages.success(request, "Anket silindi.")
    return redirect("feed")


NOTIFICATIONS_SHOWN = 50


@login_required
def notifications(request):
    """The visitor's latest notifications; opening the page marks them all read."""
    items = list(
        Notification.objects.filter(recipient=request.user)
        .select_related("comment__author", "comment__poll")[:NOTIFICATIONS_SHOWN]
    )
    if any(n.read_at is None for n in items):
        # Mark every unread one, including any older than the shown list, so
        # the badge never sticks on a count the page cannot show.
        Notification.objects.filter(recipient=request.user, read_at__isnull=True).update(
            read_at=timezone.now()
        )
    return render(request, "polls/notifications.html", {"notifications": items})
