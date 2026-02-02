import re
import dns.resolver
from functools import lru_cache
from typing import List

# Configure DNS resolver
resolver = dns.resolver.Resolver()
resolver.nameservers = ['8.8.8.8']
resolver.timeout = 5
resolver.lifetime = 10

@lru_cache(maxsize=1000)
def get_mx_records_cached(domain: str) -> List[str]:
    """Cache MX record lookups"""
    try:
        return [r.exchange.to_text() for r in resolver.resolve(domain, 'MX')]
    except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN):
        return []

def is_valid_format(email: str) -> bool:
    """Validate email format using regex"""
    regex = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,10}$'
    return re.match(regex, email) is not None

def has_mx_record(domain: str) -> bool:
    """Check if domain has valid MX records"""
    return len(get_mx_records_cached(domain)) > 0

def extract_emails_from_text(text: str) -> List[str]:
    """Extract all valid emails from a text cell"""
    if not text:
        return []
    
    text = text.strip('"\'')
    delimiters = [',', ';', '|', ' ', '\t', '\n']
    
    for delim in delimiters:
        text = text.replace(delim, '|')
    
    potential_emails = [e.strip() for e in text.split('|') if e.strip()]
    
    valid_emails = []
    for email in potential_emails:
        if is_valid_format(email):
            valid_emails.append(email.lower())
    
    return valid_emails