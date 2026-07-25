import pandas as pd
import os
import pdfkit
import re
from flask import Flask, render_template, request, send_file
from datetime import datetime, timedelta
import io

app = Flask(__name__)

# --- Configuration ---
DATA_DIR = 'data'
SALES_FILE = os.path.join(DATA_DIR, 'sales_orders.XLSX')
STOCK_FILE = os.path.join(DATA_DIR, 'lx02.XLSX')
DB_FILE = os.path.join(DATA_DIR, 'database.ods')

# Dispatched statuses to exclude from Urgent list
DISPATCHED_STATUSES = {'STOGI', 'STOGR', 'SLSGI', 'SLSPOD'}

def get_hidden_sos():
    """Load hidden SOs from database.ods."""
    hidden_sos = set()
    if os.path.exists(DB_FILE):
        try:
            df_db = pd.read_excel(DB_FILE, engine='odf')
            
            if 'SO' in df_db.columns and 'HideUntil' in df_db.columns:
                # Force SO to string to match sales data
                df_db['SO'] = df_db['SO'].astype(str).str.strip()
                
                df_db['HideUntil'] = pd.to_datetime(df_db['HideUntil'], format='%d.%m.%Y', errors='coerce')
                
                # Filter for dates in the future
                active_hides = df_db[df_db['HideUntil'] > datetime.now()]
                hidden_sos = set(active_hides['SO'].unique())
        except Exception as e:
            pass # Silently fail if file is locked or malformed
        
    return hidden_sos

def load_and_clean():
    """Load data and normalize formats (NO hiding applied here)."""
    if not os.path.exists(SALES_FILE) or not os.path.exists(STOCK_FILE):
        return pd.DataFrame(), pd.DataFrame()

    df_sales = pd.read_excel(SALES_FILE)
    df_stock = pd.read_excel(STOCK_FILE)
    
    # 1. Normalize Status (Trim + Uppercase)
    df_sales['Status'] = df_sales['Status'].astype(str).str.strip().str.upper()
    
    # 2. Parse Dates (Handle Excel Serials and dd.mm.yyyy)
    def parse_date(val):
        if isinstance(val, float): # Excel serial number
            return pd.to_datetime('1899-12-30') + pd.Timedelta(days=val)
        return pd.to_datetime(val, errors='coerce')
    
    df_sales['Req.DlvDt'] = df_sales['Req.DlvDt'].apply(parse_date)
    
    return df_sales, df_stock

def get_order_id_from_special_stock(special_stock_num):
    """Extract Order ID by removing last 6 digits."""
    if pd.isna(special_stock_num) or str(special_stock_num).strip() == '':
        return None
    try:
        s = str(int(float(special_stock_num)))
        if len(s) > 6: return s[:-6]
    except: return None
    return None

def process_available_orders(df_sales, df_stock):
    """Logic for Site 1601 with Ghost Stock and Batch/Unit warnings. Applies Hide List."""
    hidden_sos = get_hidden_sos()
    
    # Filter for Site 1601 AND apply hide list
    df_site = df_sales[
        (df_sales['SlsOffice'] == 1601) & 
        (~df_sales['SO/SIC'].astype(str).isin(hidden_sos))
    ].copy()
    
    stock_summary = df_stock.groupby('Article').agg(
        total_stock=('Available stock', 'sum'),
        assigned_ssns=('Special Stock Number', lambda x: [s for s in x if pd.notna(s)]),
        batches=('Batch', lambda x: set([str(b) for b in x if pd.notna(b) and str(b).strip() != ''])),
        units=('Base Unit of Measure', lambda x: set([str(u) for u in x if pd.notna(u)]))
    ).reset_index()
    
    # Active orders for ghost stock check should also respect the hide list
    active_orders = set(df_sales[~df_sales['SO/SIC'].astype(str).isin(hidden_sos)]['SO/SIC'].unique())
    
    results = []

    for _, order in df_site.iterrows():
        article = order['Article']
        qty_needed = order['OrderQty']
        order_id = order['SO/SIC']
        notes = []
        
        stock_row = stock_summary[stock_summary['Article'] == article]
        
        if stock_row.empty:
            status = "❌ No Stock"
            notes.append("Not in lx02")
        else:
            total_stock = stock_row.iloc[0]['total_stock']
            assigned_ssns = stock_row.iloc[0]['assigned_ssns']
            stock_batches = stock_row.iloc[0]['batches']
            stock_units = stock_row.iloc[0]['units']
            
            # Ghost Stock Check
            ghost_ids = [get_order_id_from_special_stock(s) for s in assigned_ssns 
                         if get_order_id_from_special_stock(s) and get_order_id_from_special_stock(s) not in active_orders]
            
            if total_stock >= qty_needed:
                status = "✅ Available"
            else:
                status = "❌ Shortage"
                if ghost_ids: 
                    unique_ghosts = list(set(ghost_ids))[:3]
                    notes.append(f"⚠️ Ghost Stock: {len(ghost_ids)} units in old orders (e.g., {', '.join(unique_ghosts)}).")
                else:
                    notes.append("❌ Critical Shortage")

            # Batch Warning
            if len(stock_batches) > 0: 
                notes.append(f"⚠️ Batch Check: {', '.join(list(stock_batches)[:2])}")
            
            # Unit Mismatch Warning
            order_unit = str(order['Unit'])
            if order_unit not in stock_units and len(stock_units) > 0: 
                notes.append(f"⚠️ Unit Mismatch: Order '{order_unit}' vs Stock {', '.join(stock_units)}")

        results.append({
            'SO/SIC': order_id, 
            'Article': article, 
            'Req.Qty': qty_needed,
            'Status': status, 
            'Note': " | ".join(notes) if notes else "OK",
            'Req.DlvDt': order['Req.DlvDt'].strftime('%d.%m.%Y') if pd.notna(order['Req.DlvDt']) else ''
        })
    return pd.DataFrame(results)

def process_urgent_orders(df_sales, days_threshold=5):
    """Orders due in <= X days, excluding dispatched statuses. Applies Hide List."""
    hidden_sos = get_hidden_sos()
    
    today = datetime.now()
    df_not_dispatched = df_sales[~df_sales['Status'].isin(DISPATCHED_STATUSES)]
    
    # Apply Hide List here
    df_visible = df_not_dispatched[~df_not_dispatched['SO/SIC'].astype(str).isin(hidden_sos)]
    
    df_urgent = df_visible[
        (df_visible['Req.DlvDt'] <= today + timedelta(days=days_threshold)) &
        (df_visible['Req.DlvDt'] >= today)
    ]
    return df_urgent[['SO/SIC', 'Req.DlvDt', 'Customer', 'Article', 'OrderQty', 'Status']]

def process_y25_orders(df_sales):
    """Y25 orders for Sites 1504 and 1509. NO Hide List."""
    return df_sales[
        (df_sales['SlsGrp'] == 'Y25') & 
        (df_sales['SlsOffice'].isin([1504, 1509]))
    ][['SO/SIC', 'SlsGrp', 'Article', 'OrderQty', 'SlsOffice']]

def process_y16_conflicts(df_sales):
    """Y16 orders with multiple OB numbers. NO Hide List."""
    df_y16 = df_sales[df_sales['SlsGrp'] == 'Y16']
    
    # Ensure STODlv is clean integer string for grouping
    df_y16['STODlv'] = pd.to_numeric(df_y16['STODlv'], errors='coerce').fillna(0).astype(int).astype(str)
    
    ob_counts = df_y16.groupby('SO/SIC')['STODlv'].nunique().reset_index(name='OB_Count')
    conflicts = ob_counts[ob_counts['OB_Count'] > 1]
    result = pd.merge(conflicts, df_y16[['SO/SIC', 'STODlv', 'Article']], on='SO/SIC', how='left')
    return result.drop_duplicates()[['SO/SIC', 'STODlv', 'Article']]

@app.route('/')
def dashboard():
    df_sales, df_stock = load_and_clean()
    if df_sales.empty:
        return "Error: No data found. Please check data/ folder."

    # Get urgent days from query param, default to 5
    urgent_days = request.args.get('urgent_days', 5, type=int)

    avail_df = process_available_orders(df_sales, df_stock)
    
    # Get the urgent dataframe
    urgent_df = process_urgent_orders(df_sales, days_threshold=urgent_days)
    
    # FIX: Format the date column here before sending to template
    if not urgent_df.empty:
        urgent_df['Req.DlvDt'] = urgent_df['Req.DlvDt'].dt.strftime('%d.%m.%Y')
        
    y25_df = process_y25_orders(df_sales)
    y16_df = process_y16_conflicts(df_sales)
    
    return render_template('index.html', 
                           available=avail_df.to_dict('records'),
                           urgent=urgent_df.to_dict('records'),
                           y25=y25_df.to_dict('records'),
                           y16=y16_df.to_dict('records'),
                           urgent_days=urgent_days,
                           timestamp=datetime.now().strftime("%Y-%m-%d %H:%M"))

@app.route('/lookup')
def lookup():
    ob_input = request.args.get('ob')
    df_sales, _ = load_and_clean()
    if df_sales.empty or not ob_input: return []
    
    # Clean OB numbers in the dataframe to remove .0
    df_sales['STODlv'] = pd.to_numeric(df_sales['STODlv'], errors='coerce').fillna(0).astype(int).astype(str)
    
    # Split input by newline OR comma, then strip whitespace and remove empty strings
    search_list = [str(x).strip() for x in re.split(r'[\n,]+', ob_input) if str(x).strip()]
    
    if not search_list: return []

    # Filter dataframe where STODlv is in the search list (NO Hide List)
    result = df_sales[df_sales['STODlv'].isin(search_list)]
    
    return result[['SO/SIC', 'STODlv', 'Article', 'OrderQty']].to_dict('records')

@app.route('/get_urgent')
def get_urgent_data():
    days = request.args.get('days', 5, type=int)
    df_sales, _ = load_and_clean()
    if df_sales.empty: return []
    
    # Use the same logic as process_urgent_orders (with Hide List)
    hidden_sos = get_hidden_sos()
    today = datetime.now()
    df_not_dispatched = df_sales[~df_sales['Status'].isin(DISPATCHED_STATUSES)]
    df_visible = df_not_dispatched[~df_not_dispatched['SO/SIC'].astype(str).isin(hidden_sos)]
    
    df_urgent = df_visible[
        (df_visible['Req.DlvDt'] <= today + timedelta(days=days)) &
        (df_visible['Req.DlvDt'] >= today)
    ]
    
    df_urgent['Req.DlvDt'] = df_urgent['Req.DlvDt'].dt.strftime('%d.%m.%Y')
    
    return df_urgent[['SO/SIC', 'Req.DlvDt', 'Customer', 'Article', 'OrderQty', 'Status']].to_dict('records')

@app.route('/pdf')
def generate_pdf():
    start = request.args.get('start')
    end = request.args.get('end')
    site = request.args.get('site')
    
    # Load only sales data (NO Hide List)
    if not os.path.exists(SALES_FILE):
        return "Error: sales_orders.XLSX not found."
        
    df_sales = pd.read_excel(SALES_FILE)
    
    # 1. Simplified Logic: Normalize Status and Exclude SLSPOD
    df_sales['Status'] = df_sales['Status'].astype(str).str.strip().str.upper()
    df_sales = df_sales[df_sales['Status'] != 'SLSPOD']
    
    # Parse Dates
    def parse_date(val):
        if isinstance(val, float): 
            return pd.to_datetime('1899-12-30') + pd.Timedelta(days=val)
        return pd.to_datetime(val, errors='coerce')
    df_sales['Req.DlvDt'] = df_sales['Req.DlvDt'].apply(parse_date)

    # Apply Filters
    if start and end:
        mask = (df_sales['Req.DlvDt'] >= pd.to_datetime(start)) & (df_sales['Req.DlvDt'] <= pd.to_datetime(end))
        df_sales = df_sales[mask]
        
    if site and site != 'all':
        try:
            df_sales = df_sales[df_sales['SlsOffice'] == int(site)]
        except ValueError:
            pass

    # --- NEW: Mixed OBs Note for Y16 Only ---
    df_y16 = df_sales[df_sales['SlsGrp'] == 'Y16'].copy()
    if not df_y16.empty:
        ob_counts = df_y16.groupby('SO/SIC')['STODlv'].nunique().reset_index(name='OB_Count')
        multi_ob_sos = set(ob_counts[ob_counts['OB_Count'] > 1]['SO/SIC'].astype(str).unique())
        
        def add_mixed_ob_note(row):
            if str(row['SO/SIC']) in multi_ob_sos:
                return "Mixed OBs"
            return row.get('Note', '')
            
        df_sales['Note'] = df_sales.apply(add_mixed_ob_note, axis=1)
    else:
        if 'Note' not in df_sales.columns:
            df_sales['Note'] = ''

    # Select Columns
    cols = ['Req.DlvDt', 'SO/SIC', 'SlsGrp', 'ArticleDesc', 'Article', 'OrderQty', 'Unit', 'Customer', 'Note']
    
    df_report = df_sales[cols].copy()
    
    # --- Sorting Logic (Customer -> SO/SIC) ---
    df_report['SO_Sort'] = pd.to_numeric(df_report['SO/SIC'], errors='coerce').fillna(0).astype(int)
    df_report.sort_values(by=['Customer', 'SO_Sort'], ascending=[True, True], inplace=True)
    df_report.drop(columns=['SO_Sort'], inplace=True)

    # Format Date
    df_report['Req.DlvDt'] = df_report['Req.DlvDt'].dt.strftime('%d.%m.%Y')
    
    # 2. Quantities: Hide .00, keep .XX if exists
    def format_qty(val):
        if pd.isna(val): return ""
        if val == int(val):
            return str(int(val))
        else:
            return f"{val:.2f}"
            
    df_report['OrderQty'] = df_report['OrderQty'].apply(format_qty)

    # 3. Coloring: Global Mapping
    PALETTE = [
        "#FF6B6B", "#4ECDC4", "#45B7D1", "#96CEB4", "#FFEAA7", "#DDA0DD",
        "#98D8C8", "#F7DC6F", "#BB8FCE", "#85C1E9", "#F8C471", "#82E0AA"
    ]

    unique_sos = sorted(df_report['SO/SIC'].unique())
    so_map = {v: PALETTE[i % len(PALETTE)] for i, v in enumerate(unique_sos)}
    
    unique_custs = sorted(df_report['Customer'].unique())
    cust_map = {v: PALETTE[i % len(PALETTE)] for i, v in enumerate(unique_custs)}
    
    unique_grps = sorted(df_report['SlsGrp'].unique())
    grp_map = {v: PALETTE[i % len(PALETTE)] for i, v in enumerate(unique_grps)}

    def apply_global_colors(df):
        styles = pd.DataFrame('', index=df.index, columns=df.columns)
        
        for i in range(len(df)):
            base_color = '#ffffff' if i % 2 == 0 else '#f9f9f9'
            styles.iloc[i] = f'background-color: {base_color};'

        if 'SO/SIC' in df.columns:
            styles['SO/SIC'] = df['SO/SIC'].map(so_map).apply(lambda c: f'background-color: {c} !important;')
        if 'Customer' in df.columns:
            styles['Customer'] = df['Customer'].map(cust_map).apply(lambda c: f'background-color: {c} !important;')
        if 'SlsGrp' in df.columns:
            styles['SlsGrp'] = df['SlsGrp'].map(grp_map).apply(lambda c: f'background-color: {c} !important;')
            
        return styles

    styled_df = df_report.style.apply(apply_global_colors, axis=None)
    
    html_table = styled_df.to_html(
        index=False, 
        classes='pdf-table', 
        na_rep='',
        table_attributes='border="1" cellpadding="4" cellspacing="0" style="border-collapse:collapse; width:100%; font-family: Helvetica, Arial, sans-serif;"'
    )
    
    import re
    html_table = re.sub(r'<td', '<td border="1" style="border:1px solid #444; padding:6px;"', html_table)
    html_table = re.sub(r'<th', '<th border="1" style="border:1px solid #444; padding:6px; background-color:#333; color:white; font-weight:bold;"', html_table)
    
    html_content = f"""
    <html><head><style>
        body {{ font-family: Helvetica, Arial, sans-serif; margin: 20px; }}
        .pdf-table {{ width: 100%; border-collapse: collapse; font-size: 11px; }}
    </style></head><body>
        <h2 style="font-family: Helvetica, Arial, sans-serif;">Warehouse Pick List Report</h2>
        <p style="font-family: Helvetica, Arial, sans-serif;">Date: {start} to {end} | Site: {site}</p>
        {html_table}
    </body></html>
    """
    try:
        pdf = pdfkit.from_string(html_content, False)
        return send_file(io.BytesIO(pdf), mimetype='application/pdf', download_name='pick_list.pdf')
    except Exception as e:
        return f"PDF Generation Error: {e}"

if __name__ == '__main__':
    app.run(debug=True)