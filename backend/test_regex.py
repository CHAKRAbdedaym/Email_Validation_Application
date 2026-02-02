import dns.resolver

def test_mx_lookup():
    """Test MX record lookup"""
    resolver = dns.resolver.Resolver()
    resolver.nameservers = ['8.8.8.8']  
    resolver.timeout = 5
    resolver.lifetime = 10

    test_domains = ["hotmail.com", "gmail.com", "yahoo.com", "nonexistentdomain12345.com"]
    
    for domain in test_domains:
        try:
            answers = resolver.resolve(domain, "MX")
            mx_records = [r.exchange.to_text() for r in answers]
            print(f"{domain}: MX records found: {mx_records}")
        except Exception as e:
            print(f"{domain}: Error: {e}")

if __name__ == "__main__":
    test_mx_lookup()