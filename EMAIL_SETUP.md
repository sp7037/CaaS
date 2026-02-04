# Email / SMTP setup for CaaS (OTP login)

CaaS sends OTP emails via Django. You can reuse the same SMTP settings as your PHP site.

## Quick reference: PHP → Django env vars

| PHP / typical config     | Django env variable     | Example                    |
|--------------------------|-------------------------|----------------------------|
| SMTP host                | `EMAIL_HOST`            | `smtp.gmail.com`           |
| SMTP port                | `EMAIL_PORT`            | `587` (TLS) or `465` (SSL) |
| Use TLS?                 | `EMAIL_USE_TLS`         | `True` or `1`              |
| SMTP username            | `EMAIL_HOST_USER`       | `your@email.com`           |
| SMTP password            | `EMAIL_HOST_PASSWORD`   | `your-app-password`        |
| From address / name      | `DEFAULT_FROM_EMAIL`    | `SR World Solutions <mail@srworlds.in>` |
| Server email (errors)    | `SERVER_EMAIL`          | `mail@srworlds.in`         |

## Behaviour

- **DEBUG=True and `EMAIL_HOST` not set:** OTP emails are printed to the console (no SMTP).
- **`EMAIL_HOST` set:** Django uses SMTP with the env vars above.

## How to set env vars

### Option 1: `.env` file (recommended)

Use [python-dotenv](https://pypi.org/project/python-dotenv/) and load it before Django:

```bash
pip install python-dotenv
```

At the **very top** of `config/settings.py` (before other imports):

```python
from pathlib import Path
from dotenv import load_dotenv
load_dotenv(Path(__file__).resolve().parent.parent / ".env")
```

Then create `.env` in the project root (same folder as `manage.py`):

```
EMAIL_HOST=smtp.example.com
EMAIL_PORT=587
EMAIL_USE_TLS=True
EMAIL_HOST_USER=your@email.com
EMAIL_HOST_PASSWORD=yourpassword
DEFAULT_FROM_EMAIL=SR World Solutions <mail@srworlds.in>
SERVER_EMAIL=mail@srworlds.in
```

### Option 2: System environment / PowerShell

```powershell
$env:EMAIL_HOST = "smtp.example.com"
$env:EMAIL_PORT = "587"
$env:EMAIL_USE_TLS = "True"
$env:EMAIL_HOST_USER = "your@email.com"
$env:EMAIL_HOST_PASSWORD = "yourpassword"
$env:DEFAULT_FROM_EMAIL = "SR World Solutions <mail@srworlds.in>"
$env:SERVER_EMAIL = "mail@srworlds.in"
python manage.py runserver
```

### Option 3: Copy from your PHP config

If your PHP app uses something like:

```php
$host = 'smtp.gmail.com';
$port = 587;
$user = 'you@gmail.com';
$pass = 'app-password';
```

Set:

- `EMAIL_HOST` = `$host`
- `EMAIL_PORT` = `$port`
- `EMAIL_HOST_USER` = `$user`
- `EMAIL_HOST_PASSWORD` = `$pass`

Use the same `DEFAULT_FROM_EMAIL` / `SERVER_EMAIL` you use in PHP.

## Gmail / Outlook etc.

- **Gmail:** Use an [App Password](https://support.google.com/accounts/answer/185833), not your normal password. `EMAIL_HOST=smtp.gmail.com`, `EMAIL_PORT=587`, `EMAIL_USE_TLS=True`.
- **Outlook/Office365:** Often `smtp.office365.com`, port `587`, TLS on.

## Testing

1. Set at least `EMAIL_HOST`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` (and optionally others).
2. Run `python manage.py runserver`.
3. Open `/auth/login/`, enter your email, request OTP.
4. Check your inbox (and spam). If env vars are wrong, the error will appear on the “Send login code” page or in the console.
