import streamlit as st
import google.generativeai as genai
import pandas as pd
from pdf2image import convert_from_bytes
from rapidfuzz import process, fuzz
import json
import io

# --- Configuration ---
st.set_page_config(page_title="AI Barcode Reconciler", layout="wide")

st.title("📄 AI Document & Barcode Reconciler")
st.markdown("""
This tool uses **Gemini Pro** to extract names from PDFs/Images and matches them against your Barcode List.
""")

# --- Sidebar: Setup ---
with st.sidebar:
    st.header("1. Configuration")
    # We check if the key is in secrets (for Cloud) or ask user to paste it (for local)
    if 'GEMINI_API_KEY' in st.secrets:
        api_key = st.secrets['GEMINI_API_KEY']
        st.success("API Key loaded from System Secrets! 🔒")
    else:
        api_key = st.text_input("Enter Google Gemini API Key", type="password")
    
    st.header("2. Upload Reference List")
    st.info("Format: Col A = Barcode, Col B = Name")
    input_method = st.radio("Input Method", ["Upload Excel/CSV", "Paste Text"])
    
    ref_df = pd.DataFrame()
    
    if input_method == "Upload Excel/CSV":
        uploaded_list = st.file_uploader("Upload List", type=['xlsx', 'csv'])
        if uploaded_list:
            try:
                if uploaded_list.name.endswith('.csv'):
                    ref_df = pd.read_csv(uploaded_list, header=None)
                else:
                    ref_df = pd.read_excel(uploaded_list, header=None)
            except Exception as e:
                st.error(f"Error reading file: {e}")
    else:
        pasted_text = st.text_area("Paste Data (Tab or Comma separated)")
        if pasted_text:
            try:
                from io import StringIO
                ref_df = pd.read_csv(StringIO(pasted_text), sep=None, engine='python', header=None)
            except:
                st.error("Could not parse text.")

    if not ref_df.empty:
        # Standardize Reference Data
        ref_df = ref_df.iloc[:, 0:2] # Keep first 2 cols
        ref_df.columns = ['Barcode', 'Ref_Name']
        ref_df['Barcode'] = ref_df['Barcode'].astype(str).str.strip()
        ref_df['Ref_Name'] = ref_df['Ref_Name'].astype(str).str.strip()
        st.success(f"Loaded {len(ref_df)} reference names.")
        st.dataframe(ref_df.head(3), hide_index=True)

# --- Main Processing Logic ---

def get_gemini_response(image, prompt):
    """Sends image to Gemini 1.5 Pro for extraction"""
    model = genai.GenerativeModel('gemini-1.5-pro')
    response = model.generate_content([prompt, image])
    return response.text

def clean_json_string(json_str):
    """Cleans markdown formatting from JSON response"""
    json_str = json_str.replace('```json', '').replace('```', '')
    return json_str.strip()

st.header("3. Upload Documents (PDF/Images)")
uploaded_file = st.file_uploader("Upload PDF containing names", type=['pdf', 'jpg', 'png'])

if st.button("🚀 Process with Gemini", type="primary"):
    if not api_key:
        st.error("Please enter your API Key.")
    elif ref_df.empty:
        st.error("Please provide a Reference List first.")
    elif not uploaded_file:
        st.error("Please upload a PDF.")
    else:
        genai.configure(api_key=api_key)
        
        # 1. Convert PDF to Images
        images = []
        with st.spinner("Converting PDF pages to images..."):
            if uploaded_file.type == "application/pdf":
                images = convert_from_bytes(uploaded_file.read())
            else:
                # Handle single image upload
                from PIL import Image
                images = [Image.open(uploaded_file)]
        
        st.info(f"Processing {len(images)} pages/sections...")
        
        # 2. Define AI Prompt
        prompt = """
        Analyze this document image. 
        1. Identify the University Name or the Main Header (Letter Subject).
        2. Extract every single person's name listed in the document body.
        3. Return ONLY a JSON object.
        
        Structure:
        {
            "university": "Name of University or Header",
            "names": ["Name 1", "Name 2", "Name 3"]
        }
        """

        all_results = []
        progress_bar = st.progress(0)

        # 3. Loop through pages
        for i, img in enumerate(images):
            try:
                # Call AI
                response_text = get_gemini_response(img, prompt)
                clean_json = clean_json_string(response_text)
                data = json.loads(clean_json)
                
                pdf_uni = data.get('university', 'Unknown')
                pdf_names = data.get('names', [])
                
                # 4. Matching Logic (Fuzzy Match)
                for p_name in pdf_names:
                    match = process.extractOne(p_name, ref_df['Ref_Name'], scorer=fuzz.token_sort_ratio)
                    
                    matched_ref_name = "No Match"
                    matched_barcodes = []
                    
                    if match and match[1] > 85: # Threshold score
                        matched_ref_name = match[0]
                        matched_rows = ref_df[ref_df['Ref_Name'] == matched_ref_name]
                        matched_barcodes = matched_rows['Barcode'].tolist()
                    
                    if matched_barcodes:
                        for bc in matched_barcodes:
                            all_results.append({
                                "Barcode": bc,
                                "Name (From PDF)": p_name,
                                "Name (From List)": matched_ref_name,
                                "University / Header": pdf_uni
                            })
                    else:
                        all_results.append({
                            "Barcode": "NOT FOUND",
                            "Name (From PDF)": p_name,
                            "Name (From List)": "---",
                            "University / Header": pdf_uni
                        })

            except Exception as e:
                st.error(f"Error on page {i+1}: {e}")
            
            progress_bar.progress((i + 1) / len(images))

        # 6. Final Output
        if all_results:
            final_df = pd.DataFrame(all_results)
            
            st.success("Processing Complete!")
            st.subheader("Final Consolidated List")
            st.dataframe(final_df, use_container_width=True)
            
            # Download Logic
            csv = final_df.to_csv(index=False).encode('utf-8')
            st.download_button(
                "📥 Download Result (CSV)",
                csv,
                "reconciled_data.csv",
                "text/csv",
                key='download-csv'
            )
        else:
            st.warning("No names extracted or matched.")
