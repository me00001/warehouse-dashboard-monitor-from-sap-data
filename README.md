# Warehouse Dashboard

A lightweight, offline-first warehouse management dashboard built with Python and Flask. It processes SAP exports locally to provide real-time stock intelligence, order tracking, and professional reporting without relying on external CDNs or cloud services.

## Tech Stack
- **Backend:** Python 3, Flask, Pandas
- **PDF Generation:** pdfkit (wkhtmltopdf)
- **Package Management:** uv
- **Frontend:** Vanilla HTML/CSS/JS (No frameworks, no CDNs)

## Prerequisites
- Python 3.10+
- [uv](https://github.com/astral-sh/uv) package manager
- [wkhtmltopdf](https://wkhtmltopdf.org/) installed and added to system PATH

## Usage
1. Place your Excel/ODS files in the `data/` folder.
2. Start the server:
   ```bash
   uv run app.py
   ```
3. Open `http://127.0.0.1:5000` in your browser.

## Project Structure

```text
warehouse-dashboard/
├── app.py              # Flask server, data processing, PDF generation
├── protocol.txt        # Development protocols and logic rules
├── data/               # Source files (git-ignored)
│   ├── sales_orders.XLSX
│   ├── lx02.XLSX
│   └── database.ods
├── templates/
│   └── index.html      # Dashboard UI with embedded JS
├── static/
│   └── style.css       # Styling and grid selection CSS
├── pyproject.toml      # uv project configuration
└── README.md
```

## License
Version 3 of the GNU General Public License.