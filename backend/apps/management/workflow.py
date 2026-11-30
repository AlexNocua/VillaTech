from datetime import timedelta
from decimal import Decimal, ROUND_CEILING
import logging
from django.conf import settings
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Sum
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils import timezone
from apps.landing.email_branding import branded_mail
from apps.landing.mail_diagnostics import mail_error_summary, safe_error_code
from .models import Entry, OperationalEmail

logger = logging.getLogger(__name__)
ACTIVE_STATUSES = ('pending', 'printing', 'ready')

def active_orders():
    return Entry.objects.filter(kind='order', status__in=ACTIVE_STATUSES)

def estimate_delivery(entry, today=None):
    """One production queue, eight hours/day, plus one day for finishing.

    No printing time: three working days. Weekends excluded; dates remain editable.
    Existing promised dates are respected when placing a new order at queue end.
    """
    today = today or timezone.localdate()
    others = active_orders().exclude(pk=entry.pk)
    hours = others.aggregate(total=Sum('print_hours'))['total'] or Decimal(0)
    total = hours + (entry.print_hours or Decimal(0))
    days = max(1, int((total / Decimal(8)).to_integral_value(rounding=ROUND_CEILING))) + 1
    if not entry.print_hours:
        days = max(3, days)
    proposed = today
    for _ in range(days):
        proposed += timedelta(days=1)
        while proposed.weekday() >= 5:
            proposed += timedelta(days=1)
    last = others.filter(estimated_delivery_date__isnull=False).order_by('-estimated_delivery_date').first()
    if last and last.estimated_delivery_date >= proposed:
        proposed = last.estimated_delivery_date + timedelta(days=1)
        while proposed.weekday() >= 5:
            proposed += timedelta(days=1)
    return proposed

def queue_order_email(entry, event):
    if not entry.customer_email:
        return None
    # A saved revision generates a new snapshot; repeated submissions do not resend it.
    version = entry.updated_at.isoformat() if event != 'approved' else 'first'
    key = f'order:{entry.pk}:{event}:{version}'
    titles = {'approved':'Pedido confirmado', 'updated':'Actualización de tu pedido',
              'printing':'Tu pedido está en elaboración', 'ready':'Tu pedido está terminado', 'delivered':'Pedido entregado', 'paid':'Pago recibido y pedido cerrado', 'cancelled':'Pedido cancelado'}
    context = {'entry':entry, 'heading':titles[event], 'event':event}
    return OperationalEmail.objects.get_or_create(event_key=key, defaults={
        'entry':entry, 'recipient':entry.customer_email,
        'subject':f'VillaTech · {titles[event]} #{entry.pk}',
        'text':render_to_string('management/emails/order.txt',context),
        'html':render_to_string('management/emails/order.html',context)})[0]

def approve_order(entry):
    if entry.kind != 'order' or entry.status not in ACTIVE_STATUSES:
        return None
    first = entry.approved_at is None
    if first:
        entry.approved_at = timezone.now()
    if not entry.estimated_delivery_date:
        entry.estimated_delivery_date = estimate_delivery(entry)
    entry.save(update_fields=['approved_at','estimated_delivery_date','updated_at'])
    if first:
        schedule_dispatch(queue_owner_order(entry))
    return queue_order_email(entry,'approved') if first else None

def schedule_dispatch(message):
    if message:
        transaction.on_commit(lambda pk=message.pk: safely_dispatch(pk))

def dispatch_emails(pk=None):
    pending = OperationalEmail.objects.filter(status__in=['pending','failed'])
    if pk is not None:
        pending = pending.filter(pk=pk)
    sent = 0
    for message_pk in list(pending.order_by('pk').values_list('pk',flat=True)):
        with transaction.atomic():
            # Use the same lock order as staff actions and deletion.
            entry_id = OperationalEmail.objects.filter(pk=message_pk).values_list('entry_id', flat=True).first()
            locked_entry = Entry.objects.select_for_update().filter(pk=entry_id).first() if entry_id else None
            message = OperationalEmail.objects.select_for_update().filter(pk=message_pk).first()
            if message is None:
                continue
            if message.status not in ('pending','failed'):
                continue
            if message.status != 'sent' and (message.event_key.startswith(('digest:','owner-order:','owner-review:','issue:'))):
                message.recipient = settings.CONTACT_NOTIFICATION_EMAIL
            if message.event_key.startswith('quote:'):
                entry=locked_entry
                if not entry or entry.kind!='quote' or entry.status!='sent' or str(entry.approval_nonce)!=message.event_key.rsplit(':',1)[-1] or (entry.quote_expires_at and entry.quote_expires_at<=timezone.now()):
                    message.status='skipped';message.last_error='Cotización vencida, sustituida o aprobada.'
                    message.save(update_fields=['status','last_error'])
                    continue
            message.attempts += 1
            quotation_attempt = None
            if message.event_key.startswith('quote:') and entry.quote_sent_at is None:
                from .quotations import approval_url
                quotation_attempt = timezone.now()
                entry.quote_sent_at = quotation_attempt
                entry.quote_expires_at = quotation_attempt + timedelta(hours=48)
                context = {'entry': entry, 'heading': 'Tu cotización está lista', 'approval_url': approval_url(entry)}
                message.text = render_to_string('management/emails/quotation.txt', context)
                message.html = render_to_string('management/emails/quotation.html', context)
            try:
                validate_email(message.recipient)
                mail = branded_mail(message.subject,message.text,message.recipient,message.html,
                    reply_to=(locked_entry.customer_email if message.event_key.startswith('owner-order:') and locked_entry and locked_entry.customer_email else settings.CONTACT_NOTIFICATION_EMAIL), key='villatech-'+message.event_key)
                if message.attachment:
                    with message.attachment.open('rb') as pdf:
                        mail.attach('VillaTech-cotizacion.pdf',pdf.read(),'application/pdf')
                if mail.send(fail_silently=False) != 1:
                    raise RuntimeError('El proveedor no aceptó el correo')
            except Exception as error:
                message.status = 'failed'
                message.last_error = mail_error_summary(error)[:160]
                logger.warning('Operational email %s failed (%s): %s',message.pk,safe_error_code(error),message.last_error)
            else:
                message.status = 'sent'
                message.sent_at = timezone.now()
                message.last_error = ''
                if quotation_attempt is not None:
                    entry.quote_sent_at = message.sent_at
                    entry.quote_expires_at = message.sent_at + timedelta(hours=48)
                    entry.save(update_fields=['quote_sent_at', 'quote_expires_at', 'updated_at'])
                    from .models import EntryActivity
                    EntryActivity.objects.create(entry=entry, label='Correo de cotización aceptado', note='Enlace vigente durante 48 horas desde el envío aceptado.')
                sent += 1
            message.save(update_fields=['recipient','attempts','status','last_error','sent_at','text','html'])
    return sent

def safely_dispatch(pk):
    try:
        dispatch_emails(pk)
    except Exception:
        logger.exception('Could not dispatch operational email %s',pk)

def queue_daily_digest(today=None):
    today = today or timezone.localdate()
    orders = active_orders().order_by('estimated_delivery_date','created_at')
    # No idle daily emails; the dashboard always displays zero counts.
    if not orders.exists():
        return None
    urgent = orders.filter(estimated_delivery_date__lte=today+timedelta(days=3))
    context = {'heading':'Agenda de pedidos', 'today':today, 'pending':orders.count(),
        'overdue':orders.filter(estimated_delivery_date__lt=today).count(),
        'due_today':orders.filter(estimated_delivery_date=today).count(),
        'upcoming':orders.filter(estimated_delivery_date__gt=today,estimated_delivery_date__lte=today+timedelta(days=3)).count(),
        'undated':orders.filter(estimated_delivery_date__isnull=True).count(),
        'urgent':list(urgent[:100]),'truncated':urgent.count()>100,
        'management_url':settings.PUBLIC_SITE_URL.rstrip('/')+reverse('management:workflow')+'?stage=orders'}
    return OperationalEmail.objects.get_or_create(event_key=f'digest:{today.isoformat()}',defaults={
        'recipient':settings.CONTACT_NOTIFICATION_EMAIL,
        'subject':f'VillaTech · {context["pending"]} pedidos pendientes · {today:%d/%m/%Y}',
        'text':render_to_string('management/emails/digest.txt',context),
        'html':render_to_string('management/emails/digest.html',context)})[0]


def complete_delivery(entry, actor):
    """Explicit delivery closes the balance without manufacturing a Payment row."""
    if entry.kind == 'sale':
        return False
    if entry.kind != 'order' or entry.status == 'cancelled':
        from django.core.exceptions import ValidationError
        raise ValidationError('Solo un pedido activo puede cerrarse como venta entregada.')
    from .models import EntryActivity
    was_deferred=entry.status=='delivered_due'
    settled = entry.outstanding
    entry.delivery_settled_amount += settled
    entry.paid_amount = entry.amount
    entry.kind = 'sale'
    entry.status = 'sold'
    entry.save()
    EntryActivity.objects.create(entry=entry, label='Entregado y cerrado como venta',
        note=f'Saldo liquidado automáticamente al entregar: {settled:.2f} COP. Se conservan los abonos previos.', actor=actor)
    schedule_dispatch(queue_order_email(entry,'paid' if was_deferred else 'delivered'))
    return True


def queue_owner_order(entry):
    context={'entry':entry,'heading':'Nuevo pedido confirmado',
        'management_url':settings.PUBLIC_SITE_URL.rstrip('/')+reverse('management:workflow_detail',args=[entry.pk])}
    return OperationalEmail.objects.get_or_create(event_key=f'owner-order:{entry.pk}:approved',defaults={
        'entry':entry,'recipient':settings.CONTACT_NOTIFICATION_EMAIL,
        'subject':f'VillaTech · Nuevo pedido confirmado #{entry.pk}',
        'text':render_to_string('management/emails/owner_order.txt',context),
        'html':render_to_string('management/emails/owner_order.html',context)})[0]



def queue_owner_review(review):
    context={'heading':'Recibiste una nueva opinión', 'review':review,
        'management_url':settings.PUBLIC_SITE_URL.rstrip('/')+reverse('management:review_edit',args=[review.pk])}
    return OperationalEmail.objects.get_or_create(event_key=f'owner-review:{review.pk}:submitted',defaults={
        'entry_id':review.entry_id,'recipient':settings.CONTACT_NOTIFICATION_EMAIL,
        'subject':'VillaTech · Tienes una nueva opinión',
        'text':render_to_string('management/emails/owner_review.txt',context),
        'html':render_to_string('management/emails/owner_review.html',context)})[0]


def deliver_unpaid(entry,actor):
    """Physical delivery only; existing receipts remain unchanged."""
    from django.core.exceptions import ValidationError
    from .models import EntryActivity
    if entry.kind!='order' or entry.status=='cancelled':raise ValidationError('Solo puedes entregar un pedido activo.')
    if entry.status=='delivered_due':return False
    if not entry.outstanding:return complete_delivery(entry,actor)
    entry.status='delivered_due'
    entry.save(update_fields=['status','updated_at'])
    EntryActivity.objects.create(entry=entry,label='Entregado con saldo pendiente',note=f'Saldo por cobrar: {entry.outstanding:.2f} COP. No se registró un pago.',actor=actor)
    schedule_dispatch(queue_order_email(entry,'delivered'))
    return True
