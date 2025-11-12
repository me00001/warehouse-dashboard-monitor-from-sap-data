# Warehouse Dashboard Monitor

A Streamlit-based application designed to automate daily warehouse management tasks by streamlining order processing, inventory allocation, and status reporting. It eliminates manual data analysis and report generation, reducing human error while providing real-time visibility into warehouse operations. The tool enables warehouse staff to quickly identify available orders, urgent deliveries, and inventory shortages with configurable sections and data filtering capabilities.

## Prerequisites

- Python 3.8+
- [uv](https://github.com/astral-sh/uv) package manager
- [wkhtmltopdf](https://wkhtmltopdf.org/) for PDF generation

## Installation

```sh
# Install wkhtmltopdf
scoop install main/wkhtmltopdf #Windows

# Create virtual environment and run
uv venv
uv run streamlit run main.py
```

## Project Structure

```
├── main.py                     # Streamlit UI application
├── availability_engine.py      # Core logic (pure Python, no UI)
├── test_availability_engine.py # Tests for the core logic
├── sales_orders.XLSX           # Export from SAP $ZSDRT1258 
├── lx02.XLSX                   # Export from SAP $lx02
├── database.XLSX               # (optional) Hiding rules database
└── default_config.json         # Configuration file
```

## Configuration

The application uses `default_config.json` for all settings:

- **File paths**: Define input Excel files
- **Column mappings**: Map to your data structure
- **Global exclusions**: Status values to exclude from processing
- **Sections**: Define dashboard sections with parameters
- **Load parameters**: Column names for various operations

## Usage

1. Place your SAP exports in the root directory as `sales_orders.XLSX` and `lx02.XLSX`
2. Adjust column mappings in `default_config.json` if needed
3. Run the application with the installation commands
4. Use the sidebar checkbox to enable/disable hiding rules
5. Configure section-specific parameters directly in the UI
6. Download reports as PDF when available

## Customization

Modify `default_config.json` to:
- Add/remove dashboard sections
- Change column mappings
- Adjust default parameters
- Update excluded status values
- Modify site configurations

## Dependencies

- pandas
- numpy
- streamlit
- openpyxl
- pdfkit