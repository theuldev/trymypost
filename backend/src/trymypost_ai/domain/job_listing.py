"""Source validation shared by diagnostics and discovered job matching."""
import re
from urllib.parse import urlsplit, urlunsplit


def source_evidence(source: str, quote: str) -> dict:
    if not isinstance(quote, str) or not quote.strip() or len(quote) > 2000:
        raise ValueError('resume_analysis_invalid')
    start = source.find(quote)
    if start < 0:
        raise ValueError('resume_analysis_invalid')
    return {'start': start, 'end': start + len(quote), 'text': quote}


def has_negated_context(source: str, quote: str) -> bool:
    evidence = source_evidence(source, quote)
    boundaries = list(re.finditer(r'\n|[.;!?](?=\s|$)|\b(?:but|mas|porém|however)\b', source, re.I))
    start = max((m.end() for m in boundaries if m.end() <= evidence['start']), default=0)
    end = min((m.start() for m in boundaries if m.start() >= evidence['end']), default=len(source))
    if re.search(r'[.;!?]$', quote.rstrip()):
        end = evidence['end']
    context = source[start:end]
    # These additive constructions are positive, unlike a denial of experience.
    context = re.sub(r'\b(?:not\s+only|não\s+(?:apenas|só|somente))\b', '', context, flags=re.I)
    return bool(re.search(r'\b(no|not|never|without|não|nunca|sem)\b', context, re.I))


def normalize_job_url(value: str) -> str | None:
    try:
        url = urlsplit(value)
        host = (url.hostname or '').lower()
        if url.scheme != 'https' or url.username or url.password or url.port not in (None, 443):
            return None
        path = url.path.rstrip('/')
        patterns = (
            (host in ('linkedin.com', 'www.linkedin.com'), r'/jobs/view/(?:[\w-]+-)?\d+'),
            (host.endswith('.gupy.io'), r'/jobs/\d+'),
            (host in ('boards.greenhouse.io', 'job-boards.greenhouse.io'), r'/[^/]+/jobs/\d+'),
            (host in ('jobs.lever.co', 'jobs.eu.lever.co'), r'/[^/]+/[\w-]+'),
            (host == 'apply.workable.com', r'/[^/]+/j/[\w-]+'),
            (host == 'jobs.ashbyhq.com', r'/[^/]+/[\w-]+'),
        )
        if not any(allowed and re.fullmatch(pattern, path) for allowed, pattern in patterns):
            return None
        return urlunsplit(('https', host, path, '', ''))
    except (ValueError, TypeError):
        return None
