# Enhanced Email Validator API

This project provides a robust, high-performance email validation API built with FastAPI. The main entry point is `main.py`, which exposes endpoints for validating emails in bulk via CSV upload, checking progress, and downloading results. It supports advanced validation types, including syntax, MX, and SMTP checks, with features like connection pooling, proxy support, and rate limiting for large-scale validation tasks.

## Features
- **Bulk Email Validation**: Upload a CSV file and validate emails in parallel.
- **Validation Types**:
  - `syntaxOnly`: Checks if the email format is valid.
  - `syntaxAndMx`: Checks format and MX records.
  - `smtpCheck`: Full SMTP validation (syntax, MX, and SMTP server check).
  - `syntaxAndSmtpNoDns`: SMTP check without DNS lookup (for special cases).
- **Proxy Support**: Optional HTTP/SOCKS proxy for SMTP connections.
- **Rate Limiting & Connection Pooling**: Efficiently handles large lists and avoids server bans.
- **Progress Tracking**: Query progress of ongoing validation jobs.
- **Download Results**: Download all, valid, or invalid results as CSV.
- **Health Check Endpoint**: For monitoring and orchestration.

## API Endpoints

### `POST /upload/`
Upload a CSV file for validation.
- **Parameters (form-data):**
  - `file`: CSV file to upload
  - `validation_type`: One of `syntaxOnly`, `syntaxAndMx`, `smtpCheck`, `syntaxAndSmtpNoDns`
  - `email_column`: Name of the column containing emails
  - `export_columns`: JSON list of columns to include in output
  - `smtp_prefix` (optional): Used to enable catch-all detection
  - `smtp_parallel_count` (optional): Max parallel SMTP checks (default: 200 or 500)
  - `proxy_host`, `proxy_port`, `proxy_user`, `proxy_pass` (optional): Proxy settings
- **Returns:** Filenames for all, valid, and invalid results, plus stats.

### `GET /download/{filename}`
Download a processed CSV file by filename.

### `GET /download/{filter_type}/{filename}`
Download only valid or invalid results. `filter_type` is `valid` or `invalid`.

### `GET /progress/`
Get progress of the current validation job.

### `GET /health`
Health check endpoint.

### `GET /`
Root endpoint. Returns API info.

## How It Works
- **Upload**: The `/upload/` endpoint processes the CSV, validates emails according to the selected type, and writes results to the `output/` directory.
- **Validation**: Uses regex for syntax, DNS for MX, and async SMTP for server checks. SMTP checks are parallelized and support proxies.
- **Download**: Results are split into all, valid, and invalid CSVs for easy download.

## Running the API

1. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```
2. **Start the server**:
   ```bash
   python main.py
   ```
   Or with Uvicorn:
   ```bash
   uvicorn main:app --host 0.0.0.0 --port 8000
   ```

## Example CSV Format
| name | email              |
|------|--------------------|
| John | john@example.com   |
| Jane | jane@domain.com    |

## Notes
- Output files are saved in the `output/` directory.
- Temporary files are stored in `temp/` and cleaned up after processing.
- Supports large files and high concurrency.
- For best SMTP results, use proxies and adjust `smtp_parallel_count` as needed.

## License
MIT
