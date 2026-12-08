""" Validators used by forms and models. """
import re
from functools import lru_cache
from urllib.parse import urlparse
from elasticsearch import ApiError, Elasticsearch, TransportError
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from django.conf import settings
from django.db import DatabaseError

@lru_cache(maxsize=1)
def get_elasticsearch_client():
    """ Connection to the Elasticsearch index """
    return Elasticsearch(
        hosts=[settings.ELASTICSEARCH_SERVER],
        basic_auth=(settings.ELASTICSEARCH_USERNAME, settings.ELASTICSEARCH_PASSWORD),
        ca_certs=settings.ELASTICSEARCH_CA_CERTS,
        verify_certs=settings.VERIFY_CERT,
        ssl_show_warn=settings.VERIFY_CERT,
        request_timeout=settings.ELASTICSEARCH_TIMEOUT
    )

def extract_domain_from_url(url):
    """ Removes protocol, subdomain and url path """
    if not isinstance(url, str) or re.search(r'[\x00-\x20\x7f\\]', url):
        return None
    try:
        parsed = urlparse(url)
        if (parsed.scheme not in ('http', 'https') or not parsed.hostname
                or parsed.username is not None or parsed.password is not None):
            return None
        _port = parsed.port  # Validate the optional port.
        domain = parsed.hostname.lower().rstrip('.')
        if not domain or any(not label for label in domain.split('.')):
            return None
        return '.'.join(domain.split('.')[-2:])
    except (ValueError, UnicodeError):
        return None

def allowed_url(url):
    """Checks if the URL is allowed based on its domain."""
    domain = extract_domain_from_url(url)
    if is_valid_onion(domain) or domain in settings.HELP_DOMAINS:
        return True
    return False

def validate_status(value):
    """Test if an onion domain is not banned."""
    from .models import BannedWebsite
    validate_onion_url(value)
    domain = extract_domain_from_url(value.strip())
    try:
        if BannedWebsite.objects.filter(onion=domain).exists():
            raise ValidationError(_("This onion domain is banned and cannot be added to this index."))
        response = get_elasticsearch_client().search(
            index=settings.ELASTICSEARCH_INDEX,
            body={
                "size": 1,
                "_source": False,
                "track_total_hits": False,
                "terminate_after": 1,
                "query": {"bool": {"filter": [
                    {"term": {"domain": domain}},
                    {"term": {"is_banned": True}}
                ]}}
            },
            allow_partial_search_results=False
        )
        if response['timed_out'] or response['_shards']['failed']:
            raise ValidationError(_("Unable to verify this domain. Please try again later."))
        if response['hits']['hits']:
            raise ValidationError(_("This onion domain is banned and cannot be added to this index."))
    except (ApiError, TransportError, DatabaseError, KeyError, TypeError) as exc:
        raise ValidationError(_("Unable to verify this domain. Please try again later.")) from exc

def validate_onion_url(url):
    """Test if a URL is a valid onion URL."""
    if not url:
        raise ValidationError(_('NoneType is not a valid url'))
    url = url.strip()
    if not url.startswith('http://') and not url.startswith('https://'):
        raise ValidationError(_(f"{url} url is not a valid onion url"))
    validate_onion(extract_domain_from_url(url))

def validate_onion(onion):
    """Test if a url is a valid hiddenservice domain"""
    if not isinstance(onion, str) or not onion.endswith('.onion'):
        raise ValidationError(_(f"{onion} is not a valid onion address"))
    main_onion_domain_part = onion.split('.')[-2]
    if not re.fullmatch(r'[a-z2-7]{56}', main_onion_domain_part):
        raise ValidationError(_(f"{onion} is not a valid onion address"))

def is_valid_onion_url(url):
    """Checks if the given URL is a valid onion URL."""
    try:
        validate_onion_url(url)
        return True
    except ValidationError:
        return False

def is_valid_onion(onion):
    """Return whether the onion domain passes validation."""
    try:
        validate_onion(onion)
    except ValidationError:
        return False
    return True
