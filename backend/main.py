import csv
import os
import json
import asyncio
import smtplib
import socket
import logging
import random
import time
import re
import socks
from concurrent.futures import ThreadPoolExecutor
from typing import List, Dict, Any, Set, Optional, Tuple
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from functools import lru_cache
from enum import Enum
import threading

# Import DNS-related modules
import dns.resolver
import dns.asyncresolver

ORIGINAL_SOCKET = socket.socket

# Thread-local storage for validation_type and smtp_parallel_count
thread_local = threading.local()

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

app = FastAPI(title="Email Validator API", version="5.1.2")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

progress_status = {"total": 0, "processed": 0, "valid": 0}
PROGRESS_LOCK = asyncio.Lock()

DOMAIN_CONNECTION_POOLS = {}
POOL_LOCK = asyncio.Lock()
MX_CACHE = {}
SMTP_SEMAPHORES = {}
PROXY_SETTINGS = {}
DOMAIN_RATE_LIMITERS = {}
RATE_LIMIT_LOCK = asyncio.Lock()

class SMTPResponseType(str, Enum):
    EXISTS = "exists"
    NOT_EXIST = "not_exist"
    BLOCKED = "blocked"
    CATCH_ALL = "catch_all"
    TEMPORARY_ERROR = "temporary_error"
    CONNECTION_ERROR = "connection_error"
    INVALID = "invalid"
    UNKNOWN = "unknown"
    NO_MX = "no_mx"
    TIMEOUT = "timeout"
    GREYLISTED = "greylisted"
    NETWORK_BLOCKED = "network_blocked"

def setup_proxy(proxy_settings: Dict[str, str]):
    global ORIGINAL_SOCKET
    socket.socket = ORIGINAL_SOCKET
    
    if not proxy_settings or not proxy_settings.get("host"):
        logger.info("No proxy configured, using direct connection")
        return
    
    proxy_type_map = {
        "http": socks.PROXY_TYPE_HTTP,
        "socks4": socks.PROXY_TYPE_SOCKS4,
        "socks5": socks.PROXY_TYPE_SOCKS5,
    }
    
    proxy_type = proxy_settings.get("type", "socks5")
    host = proxy_settings["host"]
    port = int(proxy_settings["port"])
    username = proxy_settings.get("user", "")
    password = proxy_settings.get("pass", "")
    
    try:
        socks.set_default_proxy(
            proxy_type_map.get(proxy_type, socks.PROXY_TYPE_SOCKS5),
            host,
            port,
            rdns=True,
            username=username if username else None,
            password=password if password else None
        )
        socket.socket = socks.socksocket
        logger.info(f"Proxy configured: {host}:{port} ({proxy_type})")
    except Exception as e:
        logger.error(f"Failed to set up proxy: {str(e)}")
        raise HTTPException(status_code=500, detail=f"Proxy setup failed: {str(e)}")

def reset_caches():
    global MX_CACHE, DOMAIN_CONNECTION_POOLS, DOMAIN_RATE_LIMITERS
    MX_CACHE.clear()
    DOMAIN_CONNECTION_POOLS.clear()
    DOMAIN_RATE_LIMITERS.clear()
    logger.info("Cleared DNS and connection caches")

@lru_cache(maxsize=10000)
def get_mx_records_cached(domain: str) -> List[str]:
    """Cache MX record lookups with retries and reliable DNS"""
    try:
        resolver = dns.resolver.Resolver()
        resolver.nameservers = ['8.8.8.8', '1.1.1.1', '9.9.9.9', '8.8.4.4', '208.67.222.222']
        resolver.timeout = 5
        resolver.lifetime = 10
        answers = resolver.resolve(domain, 'MX')
        return [str(r.exchange).rstrip('.') for r in answers]
    except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN, dns.resolver.NoNameservers):
        logger.warning(f"No MX records found for {domain}")
        return []
    except dns.resolver.Timeout:
        try:
            return [str(r.exchange).rstrip('.') for r in dns.resolver.resolve(domain, 'MX')]
        except Exception as e:
            logger.warning(f"Timeout and retry failed for {domain}: {str(e)}")
            return []
    except Exception as e:
        logger.error(f"DNS resolution failed for {domain}: {str(e)}")
        return []

async def get_mx_records_async(domain: str) -> List[str]:
    """Async MX record lookup with caching and reliable DNS (only for smtpCheck)"""
    if domain in MX_CACHE:
        return MX_CACHE[domain]
    
    try:
        resolver = dns.asyncresolver.Resolver()
        resolver.nameservers = ['8.8.8.8', '1.1.1.1', '9.9.9.9', '8.8.4.4', '208.67.222.222']
        resolver.timeout = 5
        resolver.lifetime = 10
        answers = await resolver.resolve(domain, 'MX')
        mx_records = [str(r.exchange).rstrip('.') for r in answers]
        MX_CACHE[domain] = mx_records
        return mx_records
    except (dns.resolver.NoAnswer, dns.resolver.NXDOMAIN, dns.resolver.NoNameservers):
        logger.warning(f"No MX records found for {domain}")
        return []
    except dns.resolver.Timeout:
        logger.warning(f"MX lookup timed out for {domain}")
        return []
    except Exception as e:
        logger.error(f"MX lookup error for {domain}: {str(e)}")
        return []

def is_valid_format(email: str) -> bool:
    """Validate email format using regex"""
    regex = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,20}$'
    return re.match(regex, email) is not None

async def has_mx_record_async(domain: str) -> bool:
    """Async check if domain has valid MX records (only for smtpCheck)"""
    return len(await get_mx_records_async(domain)) > 0

def extract_emails_from_text(text: str, validation_type: str = None) -> List[str]:
    """Extract all emails from a text cell, including invalid syntax for all validation types"""
    if not text:
        return []
    
    text = text.strip('"\'')
    delimiters = [',', ';', '|', ' ', '\t', '\n']
    
    for delim in delimiters:
        text = text.replace(delim, '|')
    
    potential_emails = [e.strip() for e in text.split('|') if e.strip()]
    return [email.lower() for email in potential_emails]

def interpret_smtp_response(code: int, message: str) -> SMTPResponseType:
    """Interpret SMTP server response codes with more accuracy"""
    message_str = message.decode() if isinstance(message, bytes) else str(message).lower()
    
    if code in (250, 251):
        return SMTPResponseType.EXISTS
    elif code == 550:
        if 'not exist' in message_str or 'unknown' in message_str or 'no such user' in message_str:
            return SMTPResponseType.NOT_EXIST
        elif 'block' in message_str or 'reject' in message_str or 'spam' in message_str:
            return SMTPResponseType.BLOCKED
        return SMTPResponseType.INVALID
    elif code in (421, 450, 451, 452):
        return SMTPResponseType.TEMPORARY_ERROR
    elif code == 552:
        return SMTPResponseType.BLOCKED
    elif code == 553:
        return SMTPResponseType.INVALID
    elif "greylist" in message_str or "try again" in message_str:
        return SMTPResponseType.GREYLISTED
    else:
        return SMTPResponseType.UNKNOWN

def resolve_mx(domain: str) -> Optional[str]:
    """Resolve MX record synchronously with multiple attempts"""
    mx_records = get_mx_records_cached(domain)
    if not mx_records:
        logger.error(f"No MX records found for {domain}")
        return None
    for mx in mx_records:
        try:
            socket.create_connection((mx.rstrip('.'), 25), timeout=5)
            logger.info(f"Resolved MX for {domain}: {mx}")
            return mx.rstrip('.')
        except (socket.timeout, ConnectionRefusedError):
            logger.warning(f"MX {mx} for {domain} unreachable, trying next")
            continue
    logger.error(f"All MX records for {domain} failed")
    return None

def get_smtp_connection(domain: str) -> Optional[smtplib.SMTP]:
    """Get or create SMTP connection with proxy support using smtplib"""
    validation_type = getattr(thread_local, 'validation_type', None)
    mx_record = None
    if validation_type == "smtpCheck":
        mx_record = resolve_mx(domain)
        if not mx_record:
            logger.error(f"No MX record found for {domain}")
            return None
    elif validation_type == "syntaxAndSmtpNoDns":
        mx_record = 'mail.' + domain  # Fallback for no DNS

    for attempt in range(3):  # Retry 3 times
        try:
            logger.info(f"Attempting connection to {mx_record}:25 for {domain} (Attempt {attempt + 1})")
            if PROXY_SETTINGS.get("host"):  # Only set proxy if configured
                socks.setdefaultproxy(socks.PROXY_TYPE_SOCKS5, PROXY_SETTINGS["host"], 
                                    int(PROXY_SETTINGS["port"]), True, 
                                    PROXY_SETTINGS.get("user"), 
                                    PROXY_SETTINGS.get("pass"))
                socket.socket = socks.socksocket
            server = smtplib.SMTP(timeout=10)
            server.set_debuglevel(1)
            server.connect(mx_record, 25)
            logger.info(f"Connected to {mx_record}:25 for {domain}")
            return server
        except (smtplib.SMTPConnectError, socket.timeout, ConnectionRefusedError) as e:
            logger.warning(f"Connection failed to {mx_record}:25: {type(e).__name__} - {str(e)}")
            if attempt < 2:
                time.sleep(2 ** attempt)  # Exponential backoff
            continue
    logger.error(f"All connection attempts failed for {domain}")
    return None

async def return_smtp_connection(domain: str, conn: smtplib.SMTP):
    """Return connection to pool (noop for smtplib, but kept for compatibility)"""
    async with POOL_LOCK:
        if conn and hasattr(conn, 'sock') and conn.sock:
            try:
                conn.quit()
            except:
                pass
        if domain in DOMAIN_CONNECTION_POOLS:
            DOMAIN_CONNECTION_POOLS[domain].clear()

async def rate_limit_domain(domain: str):
    """Domain-based rate limiting with dynamic delays"""
    async with RATE_LIMIT_LOCK:
        if domain not in DOMAIN_RATE_LIMITERS:
            DOMAIN_RATE_LIMITERS[domain] = {
                'last_request': 0,
                'count': 0,
                'failures': 0
            }
        
        limiter = DOMAIN_RATE_LIMITERS[domain]
        now = time.time()
        elapsed = now - limiter['last_request']
        
        if elapsed > 60:
            limiter['count'] = 0
            limiter['failures'] = 0
        
        base_delay = 0.002 if limiter['failures'] < 3 else min(0.05, 0.005 + (limiter['count'] * 0.002))
        await asyncio.sleep(base_delay)
        
        limiter['count'] += 1
        limiter['last_request'] = now

async def async_enhanced_smtp_check(email: str, disable_catch_all: bool = True) -> Dict[str, Any]:
    """Async SMTP validation with smtplib and proxy support"""
    domain = email.split('@')[1] if '@' in email else ''
    conn = None
    
    if not domain:
        return {'success': False, 'error': 'invalid_domain'}
    
    await rate_limit_domain(domain)
    
    try:
        smtp_parallel_count = getattr(thread_local, 'smtp_parallel_count', 50)
        async with SMTP_SEMAPHORES.get(domain, asyncio.Semaphore(min(smtp_parallel_count, 500))):
            loop = asyncio.get_event_loop()
            conn = await loop.run_in_executor(None, get_smtp_connection, domain)
            if not conn:
                return {'success': False, 'error': 'no_connection'}
            
            conn.ehlo("example.com")
            sender = f"noreply@{domain}" if "example" not in domain else "verify@email-checker.org"
            
            try:
                conn.mail(sender)
            except smtplib.SMTPResponseException as e:
                try:
                    conn.mail('verify@email-checker.org')
                except:
                    return {'success': False, 'error': f'sender_rejected: {e.smtp_code}'}
            
            try:
                code, message = conn.rcpt(email)
                response_type = interpret_smtp_response(code, message)
            except smtplib.SMTPResponseException as e:
                response_type = interpret_smtp_response(e.smtp_code, e.smtp_error.decode())
                DOMAIN_RATE_LIMITERS[domain]['failures'] += 1
            except Exception as e:
                DOMAIN_RATE_LIMITERS[domain]['failures'] += 1
                return {'success': False, 'error': f'recipient_error: {str(e)}'}
            
            is_catch_all = False
            if response_type == SMTPResponseType.EXISTS and not disable_catch_all:
                test_email = f"invalid-{random.randint(100000,999999)}@{domain}"
                try:
                    code, message = conn.rcpt(test_email)
                    if code == 250:
                        is_catch_all = True
                except:
                    pass
            
            if is_catch_all:
                return {
                    'success': True,
                    'response_type': SMTPResponseType.CATCH_ALL,
                    'message': 'Catch-all server detected'
                }
            
            return {
                'success': True,
                'response_type': response_type,
                'message': message
            }
            
    except (smtplib.SMTPServerDisconnected, smtplib.SMTPConnectError,
            socket.timeout) as e:
        DOMAIN_RATE_LIMITERS[domain]['failures'] += 1
        return {'success': False, 'error': f'connection_error: {type(e).__name__}'}
    except Exception as e:
        DOMAIN_RATE_LIMITERS[domain]['failures'] += 1
        return {'success': False, 'error': f'unexpected_error: {type(e).__name__} {str(e)}'}
    finally:
        if conn:
            await return_smtp_connection(domain, conn)

async def async_validate_smtp_email(email: str, max_retries: int = 1, disable_catch_all: bool = True) -> Dict[str, Any]:
    """Async SMTP validation with retries (for smtpCheck)"""
    format_valid = is_valid_format(email)
    domain = email.split('@')[1] if '@' in email else ''
    
    if not format_valid:
        return {
            'email': email,
            'valid_syntax': False,
            'mx_valid': False,
            'mx_valide': "false",  # Add mx_valide column
            'smtp_valid': False,
            'smtp_response': SMTPResponseType.INVALID.value
        }
    
    try:
        mx_records = await asyncio.wait_for(get_mx_records_async(domain), timeout=5)
    except asyncio.TimeoutError:
        mx_records = []
    
    mx_valid = bool(mx_records)
    
    if not mx_records:
        return {
            'email': email,
            'valid_syntax': True,
            'mx_valid': False,
            'mx_valide': "false",  # Add mx_valide column
            'smtp_valid': False,
            'smtp_response': SMTPResponseType.NO_MX.value
        }

    last_error = None
    for attempt in range(max_retries):
        try:
            result = await asyncio.wait_for(async_enhanced_smtp_check(email, disable_catch_all), timeout=10)
            if result['success']:
                response_type = result['response_type']
                return {
                    'email': email,
                    'valid_syntax': True,
                    'mx_valid': True,
                    'mx_valide': "true",  # Add mx_valide column
                    'smtp_valid': response_type == SMTPResponseType.EXISTS,
                    'smtp_response': response_type.value
                }
            last_error = result.get('error', 'unknown_error')
            logger.info(f"Attempt {attempt+1} failed for {email}: {last_error}")
            delay = (2 ** attempt) + random.uniform(0, 0.02)
            await asyncio.sleep(delay)
        except asyncio.TimeoutError:
            last_error = "timeout"
            logger.info(f"Attempt {attempt+1} timed out for {email}")
            await asyncio.sleep(0.02)
        except Exception as e:
            last_error = str(e)
            logger.error(f"Validation error: {str(e)}")
            await asyncio.sleep(0.02)
    
    return {
        'email': email,
        'valid_syntax': True,
        'mx_valid': True,
        'mx_valide': "true",  # Add mx_valide column
        'smtp_valid': False,
        'smtp_response': SMTPResponseType.CONNECTION_ERROR.value
    }

def validate_email_by_type(email: str, validation_type: str) -> Dict[str, Any]:
    """Route validation based on requested type"""
    format_valid = is_valid_format(email)
    domain = email.split('@')[1] if '@' in email else ''
    
    if validation_type == "syntaxOnly":
        return {
            'email': email,
            'valid_syntax': format_valid,
        }
    elif validation_type == "syntaxAndMx":
        mx_valid = bool(get_mx_records_cached(domain)) if format_valid else False
        return {
            'email': email,
            'valid_syntax': format_valid,
            'mx_valid': mx_valid,
        }
    else:
        raise ValueError(f"Unknown validation type: {validation_type}")

async def async_validate_email_by_type(email: str, validation_type: str, disable_catch_all: bool = True) -> Dict[str, Any]:
    """Async version for SMTP validation"""
    thread_local.validation_type = validation_type
    thread_local.smtp_parallel_count = getattr(thread_local, 'smtp_parallel_count', 200)
    try:
        if validation_type == "smtpCheck":
            return await async_validate_smtp_email(email, disable_catch_all=disable_catch_all)
        elif validation_type == "syntaxAndSmtpNoDns":
            format_valid = is_valid_format(email)
            if not format_valid:
                return {
                    'email': email,
                    'valid_syntax': False,
                    'smtp_valid': False,
                    'smtp_response': SMTPResponseType.INVALID.value
                }
            result = await async_enhanced_smtp_check(email, disable_catch_all)
            if result['success']:
                response_type = result['response_type']
                return {
                    'email': email,
                    'valid_syntax': True,
                    'smtp_valid': response_type == SMTPResponseType.EXISTS,
                    'smtp_response': response_type.value
                }
            return {
                'email': email,
                'valid_syntax': True,
                'smtp_valid': False,
                'smtp_response': SMTPResponseType.CONNECTION_ERROR.value
            }
    finally:
        if hasattr(thread_local, 'validation_type'):
            del thread_local.validation_type
        if hasattr(thread_local, 'smtp_parallel_count'):
            del thread_local.smtp_parallel_count
    return validate_email_by_type(email, validation_type)

def get_output_columns(export_columns: Set[str], validation_type: str, original_headers: List[str]) -> List[str]:
    """Determine output columns based on validation type"""
    output_columns = [col for col in export_columns if col in original_headers]
    
    if 'email' not in output_columns:
        output_columns.append('email')
    
    if validation_type == "syntaxOnly":
        output_columns.append('valid_syntax')
    elif validation_type == "syntaxAndMx":
        output_columns.extend(['valid_syntax', 'mx_valid'])
    elif validation_type in ["smtpCheck", "syntaxAndSmtpNoDns"]:
        output_columns.extend(['valid_syntax', 'smtp_valid', 'smtp_response', 'mx_valide'])  # Add mx_valide
    
    return output_columns

def prepare_output_row(row: Dict[str, str], result: Dict[str, Any], 
                      export_columns: Set[str], validation_type: str) -> Dict[str, Any]:
    """Prepare output row with relevant columns"""
    output_row = {}
    
    for col in export_columns:
        if col in row:
            output_row[col] = row[col]
    
    output_row['email'] = result['email']
    
    if validation_type == "syntaxOnly":
        output_row['valid_syntax'] = result['valid_syntax']
    elif validation_type == "syntaxAndMx":
        output_row['valid_syntax'] = result['valid_syntax']
        output_row['mx_valid'] = result['mx_valid']
    elif validation_type in ["smtpCheck", "syntaxAndSmtpNoDns"]:
        output_row['valid_syntax'] = result['valid_syntax']
        output_row['smtp_valid'] = result['smtp_valid']
        output_row['smtp_response'] = result['smtp_response']
        output_row['mx_valide'] = result.get('mx_valide', "false")  # Add mx_valide
    
    return output_row

async def process_csv_row(row: Dict[str, str], email_column: str, 
                         validation_type: str, export_columns: Set[str], 
                         disable_catch_all: bool = True, smtp_parallel_count: int = 200) -> Tuple[List[Dict[str, Any]], int]:
    """Process a single CSV row and return valid count"""
    cell_content = row.get(email_column, '')
    emails = extract_emails_from_text(cell_content, validation_type)
    
    if not emails:
        return [], 0
    
    results = []
    if validation_type in ["smtpCheck", "syntaxAndSmtpNoDns"]:
        thread_local.smtp_parallel_count = smtp_parallel_count
        logger.info(f"Processing {len(emails)} emails for {validation_type} with parallel limit {smtp_parallel_count}")
        smtp_semaphore = asyncio.Semaphore(smtp_parallel_count)
        async def validate_with_semaphore(email):
            async with smtp_semaphore:
                start_time = time.time()
                result = await async_validate_email_by_type(email, validation_type, disable_catch_all)
                logger.debug(f"Validated {email} in {time.time() - start_time:.2f}s")
                return result
        
        tasks = [validate_with_semaphore(email) for email in emails]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        logger.info(f"Completed validation for {len(emails)} emails")
    else:
        loop = asyncio.get_event_loop()
        with ThreadPoolExecutor(max_workers=smtp_parallel_count) as executor:
            tasks = [
                loop.run_in_executor(executor, validate_email_by_type, email, validation_type)
                for email in emails
            ]
            results = await asyncio.gather(*tasks, return_exceptions=True)
    
    valid_results = [res for res in results if not isinstance(res, Exception) and res is not None]
    
    output_rows = []
    valid_count = 0
    
    for result in valid_results:
        output_row = prepare_output_row(row, result, export_columns, validation_type)
        output_rows.append(output_row)
        if validation_type == "syntaxOnly" and result.get('valid_syntax', False):
            valid_count += 1
        elif validation_type == "syntaxAndMx" and result.get('mx_valid', False):
            valid_count += 1
        elif validation_type in ["smtpCheck", "syntaxAndSmtpNoDns"] and result.get('smtp_valid', False):
            valid_count += 1
    
    return output_rows, valid_count

def write_filtered_csv(output_path: str, data: List[Dict], headers: List[str], validation_type: str, filter_type: str = 'all'):
    """Write filtered CSV file based on validation results"""
    seen_emails = set()
    unique_rows = []
    
    for row in data:
        if row['email'] not in seen_emails:
            seen_emails.add(row['email'])
            
            include_row = False
            if filter_type == 'all':
                include_row = True
            elif filter_type == 'valid':
                if validation_type in ["smtpCheck", "syntaxAndSmtpNoDns"] and 'smtp_valid' in row and row['smtp_valid']:
                    include_row = True
                elif validation_type == "syntaxAndMx" and 'mx_valid' in row and row['mx_valid']:
                    include_row = True
                elif validation_type == "syntaxOnly" and 'valid_syntax' in row and row['valid_syntax']:
                    include_row = True
            elif filter_type == 'invalid':
                if validation_type in ["smtpCheck", "syntaxAndSmtpNoDns"] and 'smtp_valid' in row and not row['smtp_valid']:
                    include_row = True
                elif validation_type == "syntaxAndMx" and 'mx_valid' in row and not row['mx_valid']:
                    include_row = True
                elif validation_type == "syntaxOnly" and 'valid_syntax' in row and not row['valid_syntax']:
                    include_row = True
            
            if include_row:
                unique_rows.append(row)
    
    with open(output_path, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=headers)
        writer.writeheader()
        writer.writerows(unique_rows)

@app.get("/")
async def root():
    return {"message": "Enhanced Email Validator", "version": "5.1.2"}

@app.get("/progress/")
async def get_progress():
    total = max(1, progress_status["total"])
    processed = progress_status["processed"]
    percent = min(100, int((processed / total) * 100))
    return {
        "progress": percent,
        "processed": processed,
        "total": total,
        "valid": progress_status["valid"]
    }

@app.post("/upload/")
async def upload_file(
    file: UploadFile = File(...),
    validation_type: str = Form(...),
    email_column: str = Form(...),
    export_columns: str = Form(...),
    smtp_prefix: str = Form(""),
    smtp_parallel_count: str = Form("200"),
    proxy_host: str = Form(None),
    proxy_port: str = Form(None),
    proxy_user: str = Form(None),
    proxy_pass: str = Form(None),
):
    try:
        async with PROGRESS_LOCK:
            progress_status.update({"total": 0, "processed": 0, "valid": 0})
        
        reset_caches()
        
        proxy_settings = {}
        if proxy_host and proxy_port:  # Only create proxy_settings if both host and port are provided
            proxy_settings = {
                "type": "socks5",
                "host": proxy_host,
                "port": int(proxy_port),
                "user": proxy_user,
                "pass": proxy_pass
            }
        global PROXY_SETTINGS
        PROXY_SETTINGS = proxy_settings
        setup_proxy(proxy_settings)
        
        try:
            parallel_count = int(smtp_parallel_count)
            if parallel_count < 1:
                parallel_count = 1
            elif parallel_count > 500:
                parallel_count = 500
            if not smtp_parallel_count or parallel_count == 200:
                parallel_count = 500 if validation_type == "syntaxAndSmtpNoDns" else 200
        except ValueError:
            parallel_count = 500 if validation_type == "syntaxAndSmtpNoDns" else 200
        
        os.makedirs("temp", exist_ok=True)
        os.makedirs("output", exist_ok=True)
        temp_path = f"temp/{file.filename}"
        
        try:
            with open(temp_path, "wb") as buffer:
                content = await file.read()
                buffer.write(content)
            
            all_results = []
            with open(temp_path, newline="", encoding="utf-8") as f:
                reader = csv.DictReader(f)
                original_headers = reader.fieldnames or []
                
                if not original_headers or email_column not in original_headers:
                    raise HTTPException(status_code=400, detail=f"Email column '{email_column}' not found in CSV")
                
                try:
                    export_columns_set = set(json.loads(export_columns))
                except (json.JSONDecodeError, ValueError) as e:
                    raise HTTPException(status_code=400, detail=f"Invalid export_columns: {str(e)}")
                
                output_columns = get_output_columns(export_columns_set, validation_type, original_headers)
                
                rows = list(reader)
                total_rows = len(rows)
                
                if validation_type == "smtpCheck":
                    domains = set()
                    for row in rows:
                        cell_content = row.get(email_column, '')
                        emails = extract_emails_from_text(cell_content)
                        domains.update(email.split('@')[1] for email in emails if '@' in email)
                    batch_size = 100
                    for i in range(0, len(domains), batch_size):
                        await asyncio.gather(*[get_mx_records_async(domain) for domain in list(domains)[i:i+batch_size]], return_exceptions=True)
                
                async with PROGRESS_LOCK:
                    progress_status["total"] = total_rows
                    progress_status["processed"] = 0
                    progress_status["valid"] = 0
                
                batch_size = 1000
                row_semaphore = asyncio.Semaphore(parallel_count)
                async def process_row_with_semaphore(row):
                    async with row_semaphore:
                        disable_catch_all = not bool(smtp_prefix)
                        output_rows, valid_count = await process_csv_row(
                            row, email_column, validation_type, export_columns_set, disable_catch_all, parallel_count
                        )
                        async with PROGRESS_LOCK:
                            progress_status["processed"] += 1
                            progress_status["valid"] += valid_count
                        return output_rows
                
                for i in range(0, total_rows, batch_size):
                    batch = rows[i:i + batch_size]
                    batch_results = await asyncio.gather(
                        *[process_row_with_semaphore(row) for row in batch],
                        return_exceptions=True
                    )
                    for result in batch_results:
                        if not isinstance(result, Exception):
                            all_results.extend(result)
                    
                    logger.info(f"Processed {min(i + batch_size, total_rows)}/{total_rows} rows")
                    
                    if validation_type in ["smtpCheck", "syntaxAndSmtpNoDns"]:
                        await asyncio.sleep(0.001)
                
                base_filename = os.path.splitext(file.filename)[0]
                output_filename = f"{base_filename}_validated_{validation_type}.csv"
                output_path = os.path.join("output", output_filename)
                
                write_filtered_csv(output_path, all_results, output_columns, validation_type, 'all')
                valid_filename = f"{base_filename}_validated_{validation_type}_valid.csv"
                valid_path = os.path.join("output", valid_filename)
                write_filtered_csv(valid_path, all_results, output_columns, validation_type, 'valid')
                invalid_filename = f"{base_filename}_validated_{validation_type}_invalid.csv"
                invalid_path = os.path.join("output", invalid_filename)
                write_filtered_csv(invalid_path, all_results, output_columns, validation_type, 'invalid')
                
                return {
                    "files": [output_filename, valid_filename, invalid_filename],
                    "stats": {
                        "total_processed": progress_status["processed"],
                        "valid_emails": progress_status["valid"],
                        "validation_type": validation_type
                    }
                }
            
        except Exception as e:
            logger.error(f"Processing error: {str(e)}", exc_info=True)
            raise HTTPException(status_code=500, detail=f"Processing error: {str(e)}")
        finally:
            for domain, pool in list(DOMAIN_CONNECTION_POOLS.items()):
                for conn in pool:
                    try:
                        await conn.quit()
                    except:
                        pass
                DOMAIN_CONNECTION_POOLS[domain] = []
            
            socks.set_default_proxy()
            socket.socket = ORIGINAL_SOCKET
            
            if os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except Exception as e:
                    logger.warning(f"Failed to delete temp file: {str(e)}")
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Unexpected error: {str(e)}", exc_info=True)
        raise HTTPException(status_code=500, detail=f"Unexpected error: {str(e)}")

@app.get("/download/{filename}")
async def download_file(filename: str):
    if '..' in filename or '/' in filename or '\\' in filename:
        raise HTTPException(status_code=400, detail="Invalid filename")
    
    filepath = os.path.join("output", filename)
    if not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail="File not found")
    
    return FileResponse(
        filepath,
        media_type="text/csv",
        filename=filename,
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )

@app.get("/download/{filter_type}/{filename}")
async def download_filtered_file(filter_type: str, filename: str):
    if filter_type not in ['valid', 'invalid']:
        raise HTTPException(status_code=400, detail="Invalid filter type")
    
    if '..' in filename or '/' in filename or '\\' in filename:
        raise HTTPException(status_code=400, detail="Invalid filename")
    
    base_name = filename.replace('_valid', '').replace('_invalid', '')
    base_name = os.path.splitext(base_name)[0]
    filtered_filename = f"{base_name}_{filter_type}.csv"
    filepath = os.path.join("output", filtered_filename)
    
    if not os.path.exists(filepath):
        raise HTTPException(status_code=404, detail="File not found")
    
    return FileResponse(
        filepath,
        media_type="text/csv",
        filename=filtered_filename,
        headers={"Content-Disposition": f"attachment; filename={filtered_filename}"}
    )

@app.get("/health")
async def health_check():
    return {
        "status": "healthy",
        "service": "enhanced-email-validator",
        "version": "5.1.2"
    }

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)