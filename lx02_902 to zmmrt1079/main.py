import pandas as pd

def generate_zmmrt1079_from_lx02(lx02_file_path, output_file_path):
    """
    Generates ZMMRT1079-like movement records from an LX02 file.
    In this version, both Source BIN and Destination BIN are taken from the LX02's Storage Bin column.
    Source Type is taken from the LX02's Storage Type column.
    Destination type is fixed to 'QXD' (based on zmmrt1079 example).
    Movement Type is fixed to 998 (based on zmmrt1079 example).
    The first data row (after headers, if any exist) is duplicated once at the end.
    Rows where 'Article' is missing (like summary/totals rows) are filtered out.
    No column totals are added by pandas itself.

    Args:
        lx02_file_path (str): Path to the LX02.XLSX file.
        output_file_path (str): Path for the output file.
    """
    print(f"Reading LX02 data from: {lx02_file_path}")

    try:
        # Read all sheets from the LX02 file
        xl_file = pd.ExcelFile(lx02_file_path)
        all_sheets_data = []
        
        for sheet_name in xl_file.sheet_names:
            print(f"Processing sheet: {sheet_name}")
            df_sheet = pd.read_excel(lx02_file_path, sheet_name=sheet_name)
            
            # Check for necessary columns
            required_columns = [
                'Article', 'Site', 'Storage Location', 'Storage Bin', 'Storage Type',
                'Available stock', 'Base Unit of Measure', 'Special Stock Number'
            ]
            missing_cols = [col for col in required_columns if col not in df_sheet.columns]
            if missing_cols:
                 raise ValueError(f"Missing columns in sheet '{sheet_name}': {missing_cols}")

            # Filter out rows where 'Article' is empty/NaN before proceeding
            initial_count = len(df_sheet)
            df_sheet = df_sheet.dropna(subset=['Article'])
            filtered_count = len(df_sheet)
            print(f"  Filtered out {initial_count - filtered_count} rows with empty 'Article' (likely summaries).")
            
            # Add source sheet info (optional, for traceability)
            df_sheet['Source_Sheet'] = sheet_name
            
            all_sheets_data.append(df_sheet)
        
        # Combine data from all sheets
        df_lx02_combined = pd.concat(all_sheets_data, ignore_index=True)
        print(f"Total valid records after filtering: {len(df_lx02_combined)}")

        print("Analyzing data and building movement table...")
        movements_data = []

        for index, row in df_lx02_combined.iterrows():
            # Process only records with available stock AND non-empty Article (redundant check now due to filter above)
            available_stock = row['Available stock']
            article = row['Article']
            
            # The primary filter is already applied via dropna, but we can double-check if needed
            if pd.isna(article) or article == '' or pd.isna(available_stock) or available_stock <= 0:
                continue

            movement_record = {
                'Warehouse NO': 'W36', # Value example, adjust as needed
                'Movement Type': 998,   # Value example, adjust as needed
                'Site': row['Site'],
                'Storage Location': row['Storage Location'],
                'Article': row['Article'],
                'Quantity': available_stock,
                'Bun': row['Base Unit of Measure'],
                'Stock Category': '', # Value example, could be from LX02 if available
                'Special Stock indicator': 'E', # Value example, adjust if dynamic
                'Special Stock No': row['Special Stock Number'],
                'Requirement No Type': '', # Value example
                'Requirement No': '', # Value example
                'Batch Number': '', # Value example, could be from LX02 if available
                'Source Type': row['Storage Type'], # Take from LX02
                'Source BIN': row['Storage Bin'],  # Take from LX02
                'Destination type': 'QXD', # Value example based on zmmrt1079
                'Destination BIN': row['Storage Bin'] # Take from LX02
            }
            movements_data.append(movement_record)

        df_movements = pd.DataFrame(movements_data)
        print(f"Generated {len(df_movements)} movement records.")

        if not df_movements.empty:
            # Duplicate the first data row (index 0) once
            first_row = df_movements.iloc[[0]].copy()
            print("First data row duplicated.")
            
            # Concatenate the original dataframe with the duplicated first row
            df_final = pd.concat([df_movements, first_row], ignore_index=True)
            print(f"Final dataframe has {len(df_final)} rows (original + 1 duplicate).")
        else:
            df_final = df_movements
            print("No movement records generated after filtering.")


        print(f"Writing output to: {output_file_path}")
        # Write the FINAL DataFrame (df_final) to Excel without adding totals by pandas
        df_final.to_excel(output_file_path, index=False, engine='openpyxl')
        print("Successfully generated the output file. Summary/totals rows from LX02 have been filtered out.")

    except FileNotFoundError:
        print(f"Error: File '{lx02_file_path}' not found.")
    except ValueError as ve:
        print(f"Value Error: {ve}")
    except Exception as e:
        print(f"An unexpected error occurred: {e}")

# --- Usage ---
if __name__ == "__main__":
    input_file = 'lx02-902.XLSX'       # Your LX02 file name
    output_file = 'generated_zmmrt1079_v6.xlsx' # New output file name

    generate_zmmrt1079_from_lx02(input_file, output_file)
