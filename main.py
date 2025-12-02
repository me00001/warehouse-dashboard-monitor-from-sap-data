# main.py
import streamlit as st
import pandas as pd
import json
from availability_engine import *
import pdfkit
from streamlit_scroll_navigation import scroll_navbar  # Import the navigation component

# Load configuration
config = json.load(open("default_config.json"))

# Extract section names for navigation
anchor_ids = [section["name"] for section in config["sections"] if section["enabled"]]

# Sidebar checkbox for hiding rules (only one needed for the whole app)
use_hide_db = st.sidebar.checkbox("Enable hiding rules", value=True, key="global_hide_rules")

# Add the scroll navigation to the sidebar
with st.sidebar:
    st.subheader("Navigation")
    
    # Apply CSS to scale the navigation component
    st.markdown("""
    <style>
    iframe[title="streamlit_scroll_navigation.scroll_navbar"] {
        transform: scale(1);

    }
    </style>
    """, unsafe_allow_html=True)
    
    scroll_navbar(
        anchor_ids=anchor_ids,
        key="sidebar_nav",
        orientation="vertical",
        auto_update_anchor=True
    )


# Load raw data (without global exclusions) - This is the base dataset
raw_orders, raw_stock = load_and_validate_data(
    orders_path=config["files"]["orders_file"],
    stock_path=config["files"]["stock_file"],
    order_cols=config["columns"]["order_cols"],
    stock_cols=config["columns"]["stock_cols"],
    excluded_global=[],  # Load all data first
    hide_db_path=config["files"]["hide_db_file"],
    use_hide_db=use_hide_db,  # Use the global checkbox value
    hide_db_cols=config["columns"]["hide_db_cols"],
    **config.get("load_params", {})
)

# Apply global exclusions to create the standard filtered dataset
filtered_orders, filtered_stock = load_and_validate_data(
    orders_path=config["files"]["orders_file"],
    stock_path=config["files"]["stock_file"],
    order_cols=config["columns"]["order_cols"],
    stock_cols=config["columns"]["stock_cols"],
    excluded_global=config["global_exclusions"],  # Apply exclusions here
    hide_db_path=config["files"]["hide_db_file"],
    use_hide_db=use_hide_db,  # Use the global checkbox value
    hide_db_cols=config["columns"]["hide_db_cols"],
    **config.get("load_params", {})
)

if filtered_orders is None or filtered_stock is None:
    st.stop()

# Set page and title
st.set_page_config(page_title="Warehouse Dashboard Monitor", layout="wide")
st.title("Dashboard monitor for sites: 1601, 1509, 1504")

# Function mapping - Use filtered data for standard operations
function_map_filtered = {
    "get_available_orders": lambda params: get_available_orders(filtered_orders, filtered_stock, **params),
    "get_urgent_orders": lambda params: get_urgent_orders(filtered_orders, **params),
    "get_y25_orders": lambda params: get_y25_orders(filtered_orders, **params),
    "get_orders_by_status": lambda params: get_orders_by_status(filtered_orders, **params),
    "get_orders_by_date_range": lambda params: get_orders_by_date_range(filtered_orders, **params),
    "get_orders_by_sales_group": lambda params: get_orders_by_sales_group(filtered_orders, **params),
    "get_y16_non_matching_stodlv": lambda params: get_y16_non_matching_stodlv(filtered_orders, **params),
    "get_so_by_stodlv": lambda params: get_so_by_stodlv(filtered_orders, **params),
}

# Function mapping - Use raw data for reports that need all data
def get_orders_with_stodlv_report_func(params):
    # Create dataset with only canceled orders excluded
    raw_orders_filtered = raw_orders.copy()
    if 'HideReason' in raw_orders.columns:
        raw_orders_filtered = raw_orders_filtered[raw_orders_filtered['HideReason'] != 'Canceled.'].copy()
    return get_orders_with_stodlv_report(raw_orders_filtered, **params)

function_map_raw = {
    "get_orders_with_stodlv_report": get_orders_with_stodlv_report_func,
}

def apply_color_palette(df, so_col="SO/SIC", customer_col="Customer", stodlvst_col="STODlvSt", status_col="Status"):
    """Apply color palette to SO, Customer, STODlvSt, and Status columns in the dataframe."""
    if df.empty:
        return df
    
    # Create a copy to avoid modifying the original dataframe
    df_copy = df.copy()
    
    # Format values based on their data type
    for col in df_copy.columns:
        if pd.api.types.is_datetime64_any_dtype(df_copy[col]):
            # Format datetime columns to MM-DD-YYYY format
            df_copy[col] = df_copy[col].dt.strftime('%m-%d-%Y')
        elif pd.api.types.is_numeric_dtype(df_copy[col]):
            # Format numeric values to avoid unnecessary decimals
            df_copy[col] = df_copy[col].apply(
                lambda x: f"{x:.2f}" if pd.notna(x) and isinstance(x, float) and x % 1 != 0 else 
                         f"{int(x)}" if pd.notna(x) and isinstance(x, (int, float)) and x % 1 == 0 else x
            )
    
    # Define color palette
    color_palette = ["#FF6B6B", "#4ECDC4", "#45B7D1", "#96CEB4", "#FFEAA7", "#DDA0DD",
                     "#98D8C8", "#F7DC6F", "#BB8FCE", "#85C1E9", "#F8C471", "#82E0AA"]
    
    # Apply colors to SO column if it exists
    if so_col in df_copy.columns:
        unique_sos = sorted(df_copy[so_col].unique(), key=lambda x: str(x))
        so_to_color = {str(so): color_palette[i % len(color_palette)] for i, so in enumerate(unique_sos)}
        
        def color_so_cell(val):
            return f'background-color: {so_to_color.get(str(val), "#FFFFFF")};'
    
    # Apply colors to Customer column if it exists
    if customer_col in df_copy.columns:
        unique_customers = sorted(df_copy[customer_col].unique(), key=lambda x: str(x))
        customer_to_color = {str(cust): color_palette[i % len(color_palette)] for i, cust in enumerate(unique_customers)}
        
        def color_customer_cell(val):
            return f'background-color: {customer_to_color.get(str(val), "#FFFFFF")};'
    
    # Apply colors to STODlvSt column if it exists
    if stodlvst_col in df_copy.columns:
        unique_stodlvsts = sorted(df_copy[stodlvst_col].unique(), key=lambda x: str(x))
        stodlvst_to_color = {str(stodlvst): color_palette[i % len(color_palette)] for i, stodlvst in enumerate(unique_stodlvsts)}
        
        def color_stodlvst_cell(val):
            return f'background-color: {stodlvst_to_color.get(str(val), "#FFFFFF")};'
    
    # Apply colors to Status column if it exists
    if status_col in df_copy.columns:
        unique_statuses = sorted(df_copy[status_col].unique(), key=lambda x: str(x))
        status_to_color = {str(status): color_palette[i % len(color_palette)] for i, status in enumerate(unique_statuses)}
        
        def color_status_cell(val):
            return f'background-color: {status_to_color.get(str(val), "#FFFFFF")};'
    
    # Apply styling
    try:
        styled_df = df_copy.style
        if so_col in df_copy.columns:
            styled_df = styled_df.map(color_so_cell, subset=[so_col])
        if customer_col in df_copy.columns:
            styled_df = styled_df.map(color_customer_cell, subset=[customer_col])
        if stodlvst_col in df_copy.columns:
            styled_df = styled_df.map(color_stodlvst_cell, subset=[stodlvst_col])
        if status_col in df_copy.columns:
            styled_df = styled_df.map(color_status_cell, subset=[status_col])
    except AttributeError:
        # Fallback for older pandas versions
        styled_df = df_copy.style
        if so_col in df_copy.columns:
            styled_df = styled_df.applymap(color_so_cell, subset=[so_col])
        if customer_col in df_copy.columns:
            styled_df = styled_df.applymap(color_customer_cell, subset=[customer_col])
        if stodlvst_col in df_copy.columns:
            styled_df = styled_df.applymap(color_stodlvst_cell, subset=[stodlvst_col])
        if status_col in df_copy.columns:
            styled_df = styled_df.applymap(color_status_cell, subset=[status_col])
    
    return styled_df

def show_results(result, section_id, so_col="SO/SIC"):
    if isinstance(result, str) and result.strip().lower().startswith("<html>"):
        st.components.v1.html(result, height=600, scrolling=True)
        
        try:
            pdf_bytes = pdfkit.from_string(result, False) # False means return bytes
            
            st.download_button(
                label="Download Report as PDF",
                data=pdf_bytes,
                file_name="orders_with_stodlv_report.pdf",
                mime="application/pdf",
                key=f"download_pdf_{section_id}"
            )
        except OSError as e:
            st.error(f"Error generating PDF: {e}")
            st.error("Make sure wkhtmltopdf is installed and accessible.")
            # Optionally, still show the HTML
            st.components.v1.html(result, height=600, scrolling=True)

    elif isinstance(result, str):
        st.text(result)
    elif isinstance(result, dict):
        for key, df in result.items():
            if not df.empty:
                st.subheader(f"**{key.title()}**")
                
                # Apply color palette to the dataframe
                styled_df = apply_color_palette(df, so_col=so_col)
                st.dataframe(styled_df, use_container_width=True)
                
                if so_col in df.columns:
                    sos = df[so_col].unique()
                    unique_count = len(sos)
                    if st.button(f"📋 Show SOs ({unique_count})", key=f"show_{section_id}_{key}"):
                        sos_df = pd.DataFrame({so_col: sos})
                        sos_styled = apply_color_palette(sos_df, so_col=so_col)
                        st.dataframe(sos_styled, use_container_width=True)
    else:
        # Apply color palette to the dataframe
        styled_df = apply_color_palette(result, so_col=so_col)
        st.dataframe(styled_df, use_container_width=True)
        
        if so_col in result.columns:
            sos = result[so_col].unique()
            unique_count = len(sos)
            if st.button(f"📋 Show SOs ({unique_count})", key=f"show_{section_id}"):
                sos_df = pd.DataFrame({so_col: sos})
                sos_styled = apply_color_palette(sos_df, so_col=so_col)
                st.dataframe(sos_styled, use_container_width=True)

# Main dashboard loop
for section in config["sections"]:
    if section["enabled"]:
        # Create an anchor point for this section
        st.subheader(f"- {section['name']}", anchor=section['name'])
        
        # --- UI Controls for Specific Sections ---
        if section["function"] == "get_urgent_orders":
            col1, col2 = st.columns([3, 1])
            with col2:
                # Add days_ahead input for urgent orders
                current_days_ahead = section["params"].get("days_ahead", 4)
                new_days_ahead = st.number_input(
                    "Days Ahead",
                    value=current_days_ahead,
                    key=f"days_ahead_{section['id']}"
                )
                # Update the section's days_ahead parameter
                section["params"]["days_ahead"] = new_days_ahead
        
        elif section["function"] == "get_so_by_stodlv":
            col1, col2 = st.columns([3, 1])
            with col2:
                current_stodlv_values = section["params"].get("stodlv_values", [])
                with st.expander("Edit STODlv Values", expanded=True):
                    current_stodlv_str = "\n".join(map(str, current_stodlv_values))
                    new_stodlv_str = st.text_area(
                        "Enter STODlv values (one per line):",
                        value=current_stodlv_str,
                        height=150,
                        key=f"stodlv_{section['id']}"
                    )
                    # Update the section's stodlv_values parameter
                    new_stodlv_values = [val.strip() for val in new_stodlv_str.split("\n") if val.strip()]
                    section["params"]["stodlv_values"] = new_stodlv_values

        elif section["function"] == "get_orders_with_stodlv_report":
            col1, col2 = st.columns([3, 1])
            with col2:
                # Get unique sites from the raw orders data
                available_sites = sorted(raw_orders[section["params"]["site_col"]].unique())
                # Use the sites from config as defaults
                default_sites = section["params"].get("sites", [])
                # Create multiselect widget
                selected_sites = st.multiselect(
                    "Select Sites",
                    options=available_sites,
                    default=default_sites,
                    key=f"sites_{section['id']}"
                )
                # Update the section's sites parameter
                section["params"]["sites"] = selected_sites
                
                # Add date range input
                # Determine default dates from config or use a reasonable default
                default_start = section["params"].get("start_date", pd.Timestamp.today().date() - pd.Timedelta(days=30))
                default_end = section["params"].get("end_date", pd.Timestamp.today().date() + pd.Timedelta(days=30))
                
                # Ensure defaults are date objects
                if isinstance(default_start, str):
                    default_start = pd.to_datetime(default_start).date()
                if isinstance(default_end, str):
                    default_end = pd.to_datetime(default_end).date()
                    
                date_range = st.date_input(
                    "Select Date Range",
                    value=(default_start, default_end),
                    key=f"date_range_{section['id']}",
                    format="MM/DD/YYYY"
                )
                
                # Update the section's date parameters
                if len(date_range) == 2:
                    section["params"]["start_date"] = date_range[0]
                    section["params"]["end_date"] = date_range[1]
                elif len(date_range) == 1:
                    section["params"]["start_date"] = date_range[0]
                    section["params"]["end_date"] = date_range[0]  # Set end to same as start if only one date selected


        # --- Execute Function ---
        # Determine which data source and function map to use
        if section["function"] in function_map_raw:
            func = function_map_raw[section["function"]]
        else:
            func = function_map_filtered[section["function"]]
        
        result = func(section["params"])
        
        if result is not None:
            so_col = section["params"].get("so_col", "SO/SIC")
            show_results(result, section["id"], so_col)
        
        st.divider()

st.caption(f"Config: default_config.json | Updated: {pd.Timestamp.now():%Y-%m-%d %H:%M:%S}")