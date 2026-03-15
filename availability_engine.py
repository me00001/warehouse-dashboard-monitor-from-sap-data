# availability_engine.py
import pandas as pd
import numpy as np
from datetime import datetime, date, timedelta
from typing import Tuple, Optional, Dict, Any, List, Union
from collections import defaultdict

def parse_delivery_date(series: pd.Series, date_col: str) -> pd.Series:
    """Parse delivery date from dd.mm.yyyy or Excel serial number."""
    temp = series.astype(str).str.strip()
    numeric_mask = pd.to_numeric(temp, errors="coerce").notna()
    result = pd.Series([pd.NaT] * len(series), index=series.index, dtype="datetime64[ns]")
    if numeric_mask.any():
        excel_nums = pd.to_numeric(series[numeric_mask], errors="coerce")
        result.loc[numeric_mask] = pd.to_datetime(excel_nums, unit='D', origin='1899-12-30', errors='coerce')
    str_mask = ~numeric_mask
    if str_mask.any():
        result.loc[str_mask] = pd.to_datetime(series[str_mask], format="%d.%m.%Y", errors="coerce")
    return result


def trim_stock_number(raw: str) -> str:
    """Trim last 6 digits after removing leading zeros."""
    try:
        numeric_val = str(int(float(raw)))
    except (ValueError, TypeError):
        numeric_val = str(raw)
    without_leading = numeric_val.lstrip('0')
    return without_leading[:-6] if len(without_leading) > 6 else ''


def load_and_validate_data(
    orders_path: str,
    stock_path: str,
    order_cols: List[str],
    stock_cols: List[str],
    excluded_global: List[str],
    hide_db_path: Optional[str],
    use_hide_db: bool,
    hide_db_cols: List[str],
    order_sosic_col: str,
    order_status_col: str,
    order_date_col: str,
    hide_db_so_col: str = "SO",
    hide_db_hide_until_col: str = "HideUntil"
) -> Tuple[pd.DataFrame, pd.DataFrame]:
    # Load
    df_orders = pd.read_excel(orders_path, engine="openpyxl")
    df_stock = pd.read_excel(stock_path, engine="openpyxl")

    # Validate columns
    if not set(order_cols).issubset(df_orders.columns):
        raise ValueError(f"Missing columns in sales_orders.XLSX: {set(order_cols) - set(df_orders.columns)}")
    if not set(stock_cols).issubset(df_stock.columns):
        raise ValueError(f"Missing columns in lx02.XLSX: {set(stock_cols) - set(df_stock.columns)}")

    orders = df_orders[order_cols].copy()
    stock = df_stock[stock_cols].copy()

    # Global exclusion
    orders["Status_clean"] = orders[order_status_col].astype(str).str.strip().str.upper()
    excluded_global_set = {s.upper() for s in excluded_global}
    orders = orders[~orders["Status_clean"].isin(excluded_global_set)].copy()

    # Parse dates
    orders[order_date_col] = parse_delivery_date(orders[order_date_col], order_date_col)
    orders = orders.dropna(subset=[order_date_col]).copy()

    # Hide DB (optional)
    if use_hide_db and hide_db_path and pd.io.common.file_exists(hide_db_path):
        try:
            hide_db = pd.read_excel(hide_db_path, engine="openpyxl")
            if set(hide_db_cols).issubset(hide_db.columns):
                hide_db[hide_db_hide_until_col] = parse_delivery_date(hide_db[hide_db_hide_until_col], hide_db_hide_until_col)
                hide_db = hide_db.dropna(subset=[hide_db_hide_until_col])
                if not hide_db.empty:
                    today = pd.Timestamp.today().normalize()
                    hidden_sos = hide_db[hide_db[hide_db_hide_until_col] >= today][hide_db_so_col].astype(str).unique()
                    orders = orders[~orders[order_sosic_col].astype(str).isin(hidden_sos)]
        except Exception:
            pass

    return orders, stock


def get_available_orders(
    orders: pd.DataFrame,
    stock: pd.DataFrame,
    site: int,
    start_date: Optional[date],
    end_date: Optional[date],
    stock_article_col: str,
    stock_number_col: str,
    stock_available_col: str,
    stock_category_col: str,
    stock_category_exclude: str,
    order_article_col: str,
    order_qty_col: str,
    order_date_col: str,
    order_site_col: str,
    order_sosic_col: str
) -> Dict[str, pd.DataFrame]:
    """
    - Filters to site AFTER global exclusions
    - Date filtering uses .dt.date (date objects)
    - Allocation uses row-by-row consumption (not cumsum)
    """
    # Filter to site
    orders_site = orders[orders[order_site_col] == site].copy()
    if orders_site.empty:
        return {"ready": pd.DataFrame(), "partial": pd.DataFrame(), "unavailable": pd.DataFrame()}

    # Date filter: compare .dt.date with date objects
    if start_date is not None and end_date is not None:
        mask = (
            (orders_site[order_date_col].dt.date >= start_date) &
            (orders_site[order_date_col].dt.date <= end_date)
        )
        orders_filtered = orders_site[mask].copy()
    else:
        orders_filtered = orders_site.copy()

    if orders_filtered.empty:
        return {"ready": pd.DataFrame(), "partial": pd.DataFrame(), "unavailable": pd.DataFrame()}

    # Process stock 
    stock = stock.copy()
    stock[stock_number_col] = stock[stock_number_col].astype(str).apply(trim_stock_number)
    stock[stock_category_col] = stock[stock_category_col].fillna("").astype(str)
    usable_stock = stock[stock[stock_category_col] != stock_category_exclude].copy()
    usable_stock[stock_available_col] = pd.to_numeric(usable_stock[stock_available_col], errors="coerce")
    usable_stock = usable_stock[usable_stock[stock_available_col] > 0]
    stock_agg = usable_stock.groupby(stock_article_col, as_index=False)[stock_available_col].sum()
    stock_agg.rename(columns={stock_available_col: "Total Available Stock"}, inplace=True)

    # Normalize both join columns to consistent string format
    def normalize_key(val):
        if pd.isna(val):
            return ""
        # Convert to numeric first to handle both string and numeric representations
        try:
            num_val = pd.to_numeric(val)
            # If it's an integer-like float, convert to int then string
            if pd.notna(num_val) and num_val == int(num_val):
                return str(int(num_val))
            else:
                return str(num_val)
        except (ValueError, TypeError):
            # If conversion fails, clean the string
            return str(val).strip()

    orders_filtered[order_article_col] = orders_filtered[order_article_col].apply(normalize_key)
    stock_agg[stock_article_col] = stock_agg[stock_article_col].apply(normalize_key)

    # Merge
    orders_with_stock = orders_filtered.merge(stock_agg, left_on=order_article_col, right_on=stock_article_col, how="left")
    orders_with_stock["Total Available Stock"] = orders_with_stock["Total Available Stock"].fillna(0)

    # Rest of function remains unchanged...
    def allocate_with_consumption(group):
        group = group.sort_values(order_date_col, kind="stable").copy()
        total_avail = group["Total Available Stock"].iloc[0]
        remaining = total_avail
        avail_status, shortages = [], []
        for _, row in group.iterrows():
            qty = row[order_qty_col]
            if qty <= remaining:
                avail_status.append("✅ Available")
                shortages.append(0)
                remaining -= qty
            else:
                avail_status.append("❌ Unavailable")
                shortages.append(qty)
        group["Availability"] = avail_status
        group["Shortage"] = shortages
        return group

    result = orders_with_stock.groupby(order_article_col, group_keys=False).apply(allocate_with_consumption).reset_index(drop=True)

    so_readiness = result.groupby(order_sosic_col)["Availability"].apply(
        lambda x: "✅ Ready" if (x == "✅ Available").all()
        else "❌ Unavailable" if (x == "❌ Unavailable").all()
        else "⚠️ Partially Available"
    ).reset_index(name="SO Readiness")

    result = result.merge(so_readiness, on=order_sosic_col, how="left")

    df_ready = result[result["SO Readiness"] == "✅ Ready"]
    df_partial = result[result["SO Readiness"] == "⚠️ Partially Available"]
    df_unavailable = result[result["SO Readiness"] == "❌ Unavailable"]

    return {
        "ready": df_ready,
        "partial": df_partial,
        "unavailable": df_unavailable
    }


def get_urgent_orders(
    orders: pd.DataFrame,
    days_ahead: int,
    excluded_statuses: List[str],
    order_date_col: str,
    order_status_col: str,
    order_office_col: str,
    picked_status_col: str,
    picked_value: str
) -> pd.DataFrame:
    """urgent logic."""
    today = datetime.today().date()
    end_date = today + timedelta(days=days_ahead)
    status_clean = orders[order_status_col].astype(str).str.strip().str.upper()
    excluded_set = {s.upper() for s in excluded_statuses}
    mask = (
        (orders[order_date_col].dt.date >= today) &
        (orders[order_date_col].dt.date <= end_date) &
        (~status_clean.isin(excluded_set))
    )

    if picked_status_col in orders.columns:
        picked_clean = orders[picked_status_col].astype(str).str.strip().str.upper()
        mask = mask & (picked_clean != picked_value.upper())

    return orders[mask].copy()


def get_y25_orders(
    orders: pd.DataFrame,
    sites: List[int],
    sales_group: str,
    order_group_col: str,
    order_office_col: str
) -> pd.DataFrame:
    """Exact match."""
    mask = (orders[order_group_col] == sales_group) & (orders[order_office_col].isin(sites))
    return orders[mask].copy()


def get_orders_by_status(
    orders: pd.DataFrame,
    status_list: List[str],
    sites: Optional[List[int]],
    order_status_col: str,
    order_office_col: str
) -> pd.DataFrame:
    """Generic function to get orders by status."""
    status_clean = orders[order_status_col].astype(str).str.strip().str.upper()
    mask = status_clean.isin([s.upper() for s in status_list])
    
    if sites is not None:
        mask = mask & orders[order_office_col].isin(sites)
    
    return orders[mask].copy()


def get_orders_by_date_range(
    orders: pd.DataFrame,
    start_date: date,
    end_date: date,
    sites: Optional[List[int]],
    order_date_col: str,
    order_office_col: str
) -> pd.DataFrame:
    """Generic function to get orders by date range."""
    mask = (
        (orders[order_date_col].dt.date >= start_date) &
        (orders[order_date_col].dt.date <= end_date)
    )
    
    if sites is not None:
        mask = mask & orders[order_office_col].isin(sites)
    
    return orders[mask].copy()


def get_orders_by_sales_group(
    orders: pd.DataFrame,
    sales_group: str,
    sites: Optional[List[int]],
    order_group_col: str,
    order_office_col: str
) -> pd.DataFrame:
    """Generic function to get orders by sales group."""
    mask = orders[order_group_col] == sales_group
    
    if sites is not None:
        mask = mask & orders[order_office_col].isin(sites)
    
    return orders[mask].copy()

def get_y16_non_matching_stodlv(
    orders: pd.DataFrame,
    sales_group: str,
    order_group_col: str,
    so_col: str,
    stodlv_col: str
) -> pd.DataFrame:
    """
    Returns orders where SlsGrp = 'Y16' and the SO appears with more than one distinct STODlv value.
    Only rows belonging to SOs that have *non-identical* STODlv values are kept.
    """
    # Filter to Y16 group
    y16_orders = orders[orders[order_group_col] == sales_group].copy()
    
    if y16_orders.empty:
        return y16_orders

    # Group by SO and count unique STODlv values
    so_stodlv_counts = (
        y16_orders.groupby(so_col)[stodlv_col]
        .nunique()
        .reset_index(name="UniqueSTODlvCount")
    )
    
    # Keep only SOs with more than 1 distinct STODlv
    non_matching_sos = so_stodlv_counts[so_stodlv_counts["UniqueSTODlvCount"] > 1][so_col]
    
    # Filter original orders to those SOs
    result = y16_orders[y16_orders[so_col].isin(non_matching_sos)]
    
    return result

def get_so_by_stodlv(
    orders: pd.DataFrame,
    stodlv_values: List[str],
    stodlv_col: str = "STODlv",
    so_col: str = "SO/SIC"
) -> pd.DataFrame:
    """Returns SO numbers related to specified STODlv values."""
    # Convert STODlv column to string and remove trailing .0
    stodlv_clean = orders[stodlv_col].astype(str).str.replace(r'\.0+$', '', regex=True)
    # Clean search values too
    search_clean = [str(val).replace('.0', '') for val in stodlv_values]
    # Filter and return unique SOs
    mask = stodlv_clean.isin(search_clean)
    unique_sos = orders[mask][so_col].unique()
    return pd.DataFrame({so_col: unique_sos})

def get_orders_with_stodlv_report(
    orders: pd.DataFrame,
    sites: Optional[List[int]] = None,
    so_col: str = "SO/SIC",
    stodlv_col: str = "STODlv",
    req_date_col: str = "Req.DlvDt",
    article_col: str = "Article",
    qty_col: str = "OrderQty",
    unit_col: str = "Unit",
    customer_col: str = "Customer",
    article_desc_col: str = "ArticleDesc",
    site_col: str = "SlsOffice",
    sales_group_col: str = "SlsGrp",  # Add this new parameter
    output_format: str = "html",
    start_date: Optional[date] = None,
    end_date: Optional[date] = None
) -> Union[pd.DataFrame, str]:
    """
    Returns a DataFrame or HTML string with order details and a note column for SOs with multiple STODlv values.
    Filters by specified sites if provided.
    Expects raw, unfiltered orders data as input.
    Formats dates to MM-DD, Qty to 2 decimal places, applies colors to SO and Customer cells.
    """
    required_cols = [so_col, stodlv_col, req_date_col, article_col, qty_col, unit_col, customer_col, article_desc_col, site_col, sales_group_col]
    missing_cols = [col for col in required_cols if col not in orders.columns]
    if missing_cols:
        raise ValueError(f"Missing required columns: {missing_cols}")
    
    df = orders.copy()
    
    # Apply site filter if provided
    if sites is not None:
        df = df[df[site_col].isin(sites)]
    
    # Apply date range filter if provided
    if start_date is not None or end_date is not None:
        # Ensure the date column is datetime
        if not pd.api.types.is_datetime64_any_dtype(df[req_date_col]):
            df[req_date_col] = parse_delivery_date(df[req_date_col], req_date_col)
        
        # Create date filter mask
        date_mask = pd.Series([True] * len(df), index=df.index)
        if start_date is not None:
            date_mask &= (df[req_date_col].dt.date >= start_date)
        if end_date is not None:
            date_mask &= (df[req_date_col].dt.date <= end_date)
        
        df = df[date_mask].copy()
    
    # Identify SOs with multiple STODlv values
    if not df.empty:
        so_stodlv_counts = df.groupby(so_col)[stodlv_col].nunique().reset_index(name="UniqueSTODlvCount")
        so_has_multiple = so_stodlv_counts.set_index(so_col)["UniqueSTODlvCount"] > 1
        df["HasMultipleSTODlv"] = df[so_col].map(so_has_multiple).fillna(False)
    else:
        # If df is empty after filtering, return an empty result
        result_df = pd.DataFrame(columns=["Req.DlvDt", "SO/SIC", "SlsGrp", "ArticleDesc", "Article", "Qty", "Unit", "Customer", "Note"])
        if output_format == "html":
            return result_df.to_html(index=False)
        return result_df

    # Create result DataFrame
    result_df = df[[req_date_col, so_col, sales_group_col, article_desc_col, article_col, qty_col, unit_col, customer_col]].copy()
    result_df["Note"] = df["HasMultipleSTODlv"].apply(lambda x: "Multiple OBs" if x else "")
    result_df.columns = ["Req.DlvDt", "SO/SIC", "SlsGrp", "ArticleDesc", "Article", "Qty", "Unit", "Customer", "Note"]

    # Format date and quantity
    if pd.api.types.is_datetime64_any_dtype(result_df["Req.DlvDt"]):
        result_df["Req.DlvDt"] = result_df["Req.DlvDt"].dt.strftime("%m-%d")
    else:
        result_df["Req.DlvDt"] = result_df["Req.DlvDt"].apply(
            lambda x: x[-5:] if isinstance(x, str) and len(x) >= 5 and x[4] == '-' else x
        )
    result_df["Qty"] = result_df["Qty"].apply(lambda x: f"{x:.2f}" if pd.notna(x) else x)

    # Sort by SO/SIC (numerically, descending), then by SlsGrp, and then by Article
    # Add SlsGrp to sorting if desired, otherwise keep the original sort
    # For example, sort by SO/SIC descending, then SlsGrp ascending, then Article ascending
    result_df["SO/SIC Numeric"] = pd.to_numeric(result_df["SO/SIC"], errors='coerce')
    result_df.sort_values(["SO/SIC Numeric", "SlsGrp", "Article"], ascending=[False, True, True], inplace=True)
    result_df.drop(columns=["SO/SIC Numeric"], inplace=True)

    if output_format == "html":
        # Define color palette
        color_palette = ["#FF6B6B", "#4ECDC4", "#45B7D1", "#96CEB4", "#FFEAA7", "#DDA0DD",
                         "#98D8C8", "#F7DC6F", "#BB8FCE", "#85C1E9", "#F8C471", "#82E0AA"]
        
        # Create color mappings
        unique_sos_sorted = sorted(result_df["SO/SIC"].unique(), key=lambda x: int(x) if str(x).isdigit() else 0, reverse=True)
        so_to_color = {str(so): color_palette[i % len(color_palette)] for i, so in enumerate(unique_sos_sorted)}
        
        unique_customers_sorted = sorted(result_df["Customer"].unique(), key=lambda x: int(x) if str(x).isdigit() else 0, reverse=True)
        customer_to_color = {str(cust): color_palette[i % len(color_palette)] for i, cust in enumerate(unique_customers_sorted)}

        # NEW: Create color mapping for Sales Group
        unique_slsgrp_sorted = sorted(result_df["SlsGrp"].unique(), key=lambda x: str(x)) # Sort alphabetically or numerically as needed
        slsgrp_to_color = {str(grp): color_palette[i % len(color_palette)] for i, grp in enumerate(unique_slsgrp_sorted)}

        # Apply styling functions
        def color_so_cell(val):
            return f'background-color: {so_to_color.get(str(val), "#FFFFFF")};'
        
        def color_customer_cell(val):
            return f'background-color: {customer_to_color.get(str(val), "#FFFFFF")};'

        # NEW: Define styling function for Sales Group
        def color_slsgrp_cell(val):
            return f'background-color: {slsgrp_to_color.get(str(val), "#FFFFFF")};'

        try:
            # Apply styles to the appropriate columns
            styled_df = result_df.style.map(color_so_cell, subset=['SO/SIC']).map(color_customer_cell, subset=['Customer']).map(color_slsgrp_cell, subset=["SlsGrp"])
        except AttributeError:
            # Fallback for older pandas versions
            styled_df = result_df.style.applymap(color_so_cell, subset=['SO/SIC']).applymap(color_customer_cell, subset=['Customer']).applymap(color_slsgrp_cell, subset=["SlsGrp"])

        html_string = styled_df.to_html(escape=False, index=False)
        return f"""
<html>
<head>
    <style>
       body {{ font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif; }}
       table {{
           border-collapse: collapse;
           width: 100%;
           font-size: 14px;
           font-family: 'Segoe UI', Tahoma, Geneva, Verdana, sans-serif;
       }}
       th, td {{
           border: 1px solid #ddd;
           padding: 10px;
           text-align: left;
           font-family: inherit;
       }}
       th {{
           background-color: #f2f2f2;
           font-weight: bold;
           font-size: 15px;
       }}
       tr:nth-child(even) {{ background-color: #f9f9f9; }}
    </style>
</head>
<body>
   {html_string}
</body>
</html>
"""

    return result_df